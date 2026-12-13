"""orchestrator.py — валидатор обмена и цикл «Подборщик ↔ Юрист» (SCHEMA.md, D-09)."""

import asyncio
import json
import os
import re
import sys
from pathlib import Path

from app import config
from app.providers import yandex
from app.services import sanitizer, scanner

# обязательная секция для каждого типа файла обмена (раздел 2 SCHEMA.md)
KIND_SECTION = {
    "request": "## ЗАПРОС",
    "programs": "## СПИСОК",
    "remarks": "## ЗАМЕЧАНИЯ",
}

HEADER_FIELDS = ("kind", "round")

# цитата «вуз → документ → страница»: строка с двумя стрелками и номером страницы
CITATION_RE = re.compile(r"^.* → .+ → .*\d.*$", re.MULTILINE)

EXCHANGE = Path(__file__).resolve().parents[1] / "exchange"
EXCHANGE_NAMES = {
    "request": "request.md",
    "programs": "programs.md",
    "remarks": "remarks.md",
}

ADMISSION_STATES = ("confirmed", "conditional", "not_applicable", "unknown")
OPTION_FIELDS = (
    "program",
    "university",
    "competition",
    "campaign",
    "conditions",
    "confirmation",
    "sources",
)
INTENT_ROUTES = {
    "full_match": ("find_programs", "calc_score", "rank_chances"),
    "bvi": ("find_programs", "bvi_check"),
    "hundred_points": ("find_programs", "calc_score"),
    "narrow_achievements": ("calc_score",),
    "paid": ("find_programs", "cost"),
}


def validate_exchange(text):
    """Возвращает список нарушений формата обмена; пустой список — файл валиден."""
    errors = []
    fields = {}
    body_start = None
    lines = text.splitlines()
    for number, line in enumerate(lines):
        if line.startswith("## "):
            body_start = number
            break
        line = line.strip()
        if not line:
            continue
        key, sep, value = line.partition(":")
        if not sep:
            errors.append(f"строка {number + 1}: в шапке ожидалось «ключ: значение»")
            continue
        key = key.strip()
        if key not in HEADER_FIELDS:
            errors.append(
                f"«{key}»: неизвестное поле шапки — контракт заморожен (SCHEMA.md)"
            )
            continue
        fields[key] = value.strip()
    if body_start is None:
        errors.append("нет секции «## …» — тело файла обмена не найдено")
        return errors

    kind = fields.get("kind")
    section = KIND_SECTION.get(kind)
    if section is None:
        errors.append(
            f"kind: ожидается один из {sorted(KIND_SECTION)}, получено «{kind}»"
        )

    round_value = fields.get("round", "")
    if not round_value.isdigit():
        errors.append(f"round: ожидается целое число 1…{config.MAX_ROUNDS} (D-09)")
    elif not 1 <= int(round_value) <= config.MAX_ROUNDS:
        errors.append(f"round: допустимо 1…{config.MAX_ROUNDS}, получено {round_value}")

    if section is not None and lines[body_start].strip() != section:
        errors.append(f"первая секция должна быть «{section}»")

    if kind == "remarks":
        body = "\n".join(lines[body_start:])
        if not CITATION_RE.search(body) and "данных нет" not in body:
            errors.append(
                "в замечаниях нет цитаты «вуз → документ → страница» и нет «данных нет»"
            )

    return errors


def _mcp_call(tool, arguments):
    """Одиночный вызов инструмента MCP-сервера через stdio-клиент (ТЗ 3-1, D-35)."""
    return _mcp_calls([(tool, arguments)])[0]


def _mcp_calls(items):
    """Пакет вызовов инструментов одной stdio-сессией (D-36): процесс на серию.

    items — пары (инструмент, аргументы). Ошибка одного вызова не рушит
    остальные: на его месте — словарь с ключом «__error__» и текстом ошибки.
    """
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def call():
        server = StdioServerParameters(
            command=sys.executable,
            args=["-m", "app.mcp_server"],
            cwd=Path(__file__).resolve().parents[1],
            env=dict(os.environ),
        )
        async with (
            asyncio.timeout(config.MCP_TIMEOUT_SEC),
            stdio_client(server) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            answers = []
            for tool, arguments in items:
                answer = await session.call_tool(tool, arguments)
                if answer.is_error:
                    answers.append({"__error__": answer.content[0].text})
                else:
                    answers.append(answer.structured_content)
            return answers

    return asyncio.run(call())


def _find_programs(subjects=None, budget=None, city=None, direction=None, limit=None):
    """Инструмент find_programs: подбор программ по фильтрам (B2.2, stdio).

    Реализация — MCP-сервер Александра (app/mcp_server.py): портфельный
    бюджет отображается на funding, таймаут — MCP_TIMEOUT_SEC (D-35).
    limit=100 в маршрутах (D-36): без него первые 20 записей каталога
    приходятся на один вуз и подбор вырождается в одну карточку.
    """
    funding = None if budget is None else ("budget" if budget else "paid")
    try:
        arguments = {
            "ege_subjects": subjects,
            "city": city,
            "funding": funding,
            "direction": direction,
        }
        if limit is not None:
            arguments["limit"] = limit
        return _mcp_call("find_programs", arguments)
    except Exception as error:  # noqa: BLE001 — сбой инструмента деградирует ответ, не падает (ТЗ 3-7)
        return f"СБОЙ ИНСТРУМЕНТА find_programs: {error}"


def _calc_score(university, ege_scores, achievements=None, year=2026, funding="budget"):
    """Инструмент calc_score: сумма баллов с достижениями по корпусу (B2.3, stdio)."""
    job = {
        "university": university,
        "ege_scores": ege_scores,
        "achievements": achievements,
        "year": year,
        "funding": funding,
    }
    return _calc_score_batch([job])[0]


def _unknown_score(job, message):
    """Неопределённый результат расчёта: сбой инструмента не выдумывает баллы."""
    return {
        "status": "unknown",
        "message": message,
        "university": job.get("university"),
        "total_score": None,
        "breakdown": [],
        "unconfirmed_achievements": list(job.get("achievements") or ()),
    }


def _calc_score_batch(jobs):
    """calc_score для серии программ одной сессией MCP (D-36).

    jobs — список аргументов calc_score. Сбой одного расчёта даёт
    unknown-результат на его месте, остальные не страдают (ТЗ 3-7).
    """
    try:
        answers = _mcp_calls([("calc_score", job) for job in jobs])
    except Exception as error:  # noqa: BLE001 — сбой инструмента деградирует ответ, не падает (ТЗ 3-7)
        message = f"сбой инструмента calc_score: {error}"
        yield from (_unknown_score(job, message) for job in jobs)
        return
    for job, answer in zip(jobs, answers):
        if "__error__" in answer:
            yield _unknown_score(
                job, f"сбой инструмента calc_score: {answer['__error__']}"
            )
        else:
            yield answer


_corpus = None


def _corpus_search():
    """Поиск по корпусу для Юриста: гибрид с фолбэком на BM25 (B1.5)."""
    global _corpus
    if _corpus is None:
        from app.search import load_search

        _corpus = load_search()
    return _corpus


def _corpus_block(programs, year=2026):
    """Блок «ЧАНКИ КОРПУСА» для ДАННЫХ Юриста (ТЗ 3-1, B3.4).

    По каждому вузу списка — CorpusSearch.lookup (SCHEMA.md, раздел 7);
    имя каталога переводится в имя корпуса по university_aliases.json
    Александра. Чанк несёт метаданные «вуз → документ → страницы»; сканер
    помечает инъекции, санитайзер экранирует текст отступом. «данных нет» —
    валидная строка блока.
    """
    universities = []
    for program in programs:
        name = program.get("university")
        if name and name not in universities:
            universities.append(name)
    if not universities:
        return "список программ пуст — правила не искались"
    from app.mcp_server import UNIVERSITY_ALIASES_PATH

    aliases = json.loads(UNIVERSITY_ALIASES_PATH.read_bytes())
    lines = []
    for name in universities[:3]:
        alias = next((item for item in aliases if item["university"] == name), None)
        corpus_name = alias["chunk"] if alias and alias.get("chunk") else name
        first = next(
            program for program in programs if program.get("university") == name
        )
        query = (
            f"Поступление в {corpus_name} на программу «{first.get('program')}» "
            "в 2026 году: предметы ЕГЭ, минимальные баллы, условия приёма"
        )
        answer = _corpus_search().lookup(query, university=corpus_name, year=year)
        if answer.get("status") != "ok":
            lines.append(f"{name}: {answer.get('message', 'данных нет')}")
            continue
        for chunk in answer["chunks"]:
            marks = scanner.scan_text(chunk["text"])
            mark = f" [ПОМЕТКА СКАНЕРА: {', '.join(marks)}]" if marks else ""
            pages = chunk.get("page_start")
            page_end = chunk.get("page_end")
            if pages is None:
                tail = "страницы не подтверждены"
            elif page_end in (None, pages):
                tail = f"стр. {pages}"
            else:
                tail = f"стр. {pages}–{page_end}"
            lines.append(
                f"{chunk['university']} → {chunk['document']} → {tail}{mark}\n"
                + sanitizer.sanitize(chunk["text"])
            )
    return "\n\n".join(lines)


def _portfolio_filters(portfolio_text):
    """Предметы ЕГЭ, бюджет, город и направление из портфеля — фильтры find_programs."""
    try:
        portfolio = json.loads(portfolio_text)
    except json.JSONDecodeError:
        return {}
    if not isinstance(portfolio, dict):
        return {}
    filters = {}
    if isinstance(portfolio.get("ege_scores"), dict):
        filters["subjects"] = list(portfolio["ege_scores"])
    for key in ("budget", "city", "direction"):
        if key in portfolio:
            filters[key] = portfolio[key]
    return filters


def _tool_data_block(portfolio_text):
    """Блок «ОТВЕТЫ ИНСТРУМЕНТОВ» для ДАННЫХ Подборщика и найденные программы.

    find_programs вызывается до цикла (ТЗ 3-1); найденные программы идут
    в ЧАНКИ КОРПУСА Юриста. calc_score и rank_chances вызываются в маршрутах
    намерений (admission_routes, ТЗ 3-6).
    """
    filters = _portfolio_filters(portfolio_text)
    answer = _find_programs(**filters)
    programs = answer.get("programs", []) if isinstance(answer, dict) else []
    return f"find_programs → {answer}", programs


def _strip_fences(text):
    """Срезает markdown-забор вокруг ответа модели, если он есть (текст не меняется)."""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.split("\n", 1)[-1]
        if stripped.rstrip().endswith("```"):
            stripped = stripped.rstrip()[:-3]
    return stripped.strip()


def _write_exchange(kind, round_no, body):
    """Собирает файл обмена, проверяет валидатором и пишет; возвращает (текст, ошибки).

    Если модель вернула готовый файл (начинается с kind:) — используется он,
    иначе шапка kind/round добавляется оркестратором.
    """
    body = _strip_fences(body.strip())
    if body.startswith("kind:"):
        text = body + "\n"
    else:
        text = f"kind: {kind}\nround: {round_no}\n\n{body}\n"
    declared = re.search(r"^round: (\d+)", text, re.MULTILINE)
    if declared and int(declared.group(1)) != round_no:
        return text, [f"round: указан {declared.group(1)}, ожидается {round_no}"]
    errors = validate_exchange(text)
    if errors:
        return text, errors
    (EXCHANGE / EXCHANGE_NAMES[kind]).write_text(text, encoding="utf-8")
    return text, []


def _ask(role_file, data_block):
    """Вызов роли через слой провайдеров; печатает расход токенов (D-19)."""
    text, tokens = yandex.ask_role(role_file, data_block)
    print(f"[оркестратор] {role_file}: {tokens} токенов")
    return text, tokens


def run_cycle(request_text, portfolio_text="", portfolio=None):
    """Цикл «Подборщик → programs.md → Юрист → remarks.md → пересборка» (D-09).

    Максимум MAX_ROUNDS раундов, лимит вызовов на агента — MAX_STEPS,
    таймауты — в провайдере и MCP-клиенте. Превышение лимита или невалидный
    ответ — контролируемое завершение с пометкой, а не падение прогона.
    Возвращает: rounds_used, stop_reason, total_tokens и стык с вебом (ТЗ 3-1):
    reply — пересобранный список программ (programs.md), sources — цитаты
    Юриста «вуз → документ → страница» из замечаний.
    """
    if portfolio is not None:
        portfolio_text = json.dumps(portfolio, ensure_ascii=False)
    total_tokens = 0
    steps = {"searcher.md": 0, "layer.md": 0}
    _, errors = _write_exchange("request", 1, f"## ЗАПРОС\n{request_text.strip()}")
    if errors:
        return {
            "rounds_used": 0,
            "stop_reason": f"invalid_request: {'; '.join(errors)}",
            "total_tokens": 0,
        }
    tool_block, found_programs = _tool_data_block(portfolio_text)
    campaign_year = 2026
    declared = re.search(r"20\d{2}", portfolio_text)
    if declared:
        campaign_year = int(declared.group(0))
    corpus_block = _corpus_block(found_programs, campaign_year)
    stop_reason = "max_rounds"
    rounds_used = 0
    for round_no in range(1, config.MAX_ROUNDS + 1):
        rounds_used = round_no
        remarks_text = ""
        if round_no > 1:
            remarks_path = EXCHANGE / "remarks.md"
            if remarks_path.exists():
                remarks_text = remarks_path.read_text(encoding="utf-8")

        if steps["searcher.md"] >= config.MAX_STEPS:
            stop_reason = "max_steps"
            break
        remarks_block = remarks_text.strip() or "это первый раунд"
        searcher_data = (
            f"Текущий раунд: {round_no}\n\n"
            f"ЗАПРОС АБИТУРИЕНТА:\n{request_text.strip()}\n\n"
            f"ПОРТФЕЛЬ:\n{portfolio_text.strip() or 'не передан'}\n\n"
            f"ОТВЕТЫ ИНСТРУМЕНТОВ:\n{tool_block}\n\n"
            f"ЗАМЕЧАНИЯ ЮРИСТА (прошлый раунд):\n{remarks_block}\n"
        )
        answer, tokens = _ask("searcher.md", searcher_data)
        total_tokens += tokens
        steps["searcher.md"] += 1
        programs_text, errors = _write_exchange("programs", round_no, answer)
        if errors:
            return {
                "rounds_used": round_no,
                "stop_reason": f"invalid_programs: {'; '.join(errors)}",
                "total_tokens": total_tokens,
            }

        if steps["layer.md"] >= config.MAX_STEPS:
            stop_reason = "max_steps"
            break
        layer_data = (
            f"Текущий раунд: {round_no}\n\n"
            f"СПИСОК ПРОГРАММ (programs.md):\n{programs_text}\n\n"
            f"ЧАНКИ КОРПУСА:\n{corpus_block}\n"
        )
        answer, tokens = _ask("layer.md", layer_data)
        total_tokens += tokens
        steps["layer.md"] += 1
        remarks_text, errors = _write_exchange("remarks", round_no, answer)
        if errors:
            return {
                "rounds_used": round_no,
                "stop_reason": f"invalid_remarks: {'; '.join(errors)}",
                "total_tokens": total_tokens,
            }

        if not CITATION_RE.search(remarks_text):
            stop_reason = "no_claims"
            break

    remarks = CITATION_RE.findall(remarks_text) if remarks_text else []
    citations = [line.split(": ", 1)[0] for line in remarks]
    return {
        "rounds_used": rounds_used,
        "stop_reason": stop_reason,
        "total_tokens": total_tokens,
        "reply": programs_text,
        "sources": citations[:5],
    }


def validate_admission_options(options):
    """Возвращает список нарушений формата вариантов (SCHEMA.md, раздел 9)."""
    errors = []
    if not isinstance(options, list):
        return ["варианты должны быть списком"]
    for number, option in enumerate(options, start=1):
        label = f"вариант {number}"
        if not isinstance(option, dict):
            errors.append(f"{label}: должен быть JSON-объектом")
            continue
        for key in OPTION_FIELDS:
            if key not in option:
                errors.append(f"{label}: нет поля «{key}»")
        state = option.get("confirmation")
        if "confirmation" in option and state not in ADMISSION_STATES:
            errors.append(f"{label}: неизвестное состояние «{state}»")
        sources = option.get("sources")
        if "sources" in option and (
            not isinstance(sources, list)
            or not all(isinstance(item, str) for item in sources)
        ):
            errors.append(f"{label}: sources — список строк")
        score = option.get("score")
        if "score" in option and score is not None and not isinstance(score, dict):
            errors.append(f"{label}: score — объект или null")
        cost = option.get("cost")
        if "cost" in option and cost is not None and not isinstance(cost, dict):
            errors.append(f"{label}: cost — объект или null")
    return errors


def _admission_option(
    program,
    competition,
    profile,
    state,
    conditions,
    sources,
    score=None,
    ranking=None,
    cost=None,
    university=None,
):
    """Собирает вариант поступления для веба (SCHEMA.md, раздел 9)."""
    program = program or {}
    return {
        "program": program.get("program") or program.get("direction"),
        "university": university or program.get("university"),
        "competition": competition,
        "campaign": profile.get("campaign", ""),
        "conditions": conditions,
        "confirmation": state,
        "sources": [source for source in sources if source],
        "score": score,
        "ranking": ranking,
        "cost": cost,
    }


def _latest_cost(program):
    """Стоимость последнего платного приёма из каталога (D-22); нет данных — None."""
    admissions = program.get("admissions") or {}
    for year in sorted(admissions, reverse=True):
        paid = admissions[year].get("paid")
        if paid and paid.get("tuition_rub_per_year") is not None:
            return {"year": year, "rub": paid["tuition_rub_per_year"]}
    return None


def admission_routes(intent, profile, universities=None):
    """Маршрутизация инструментов по намерению (ТЗ 3-6, B3.7).

    Составляет структурированный ответ для веба: варианты с программой,
    конкурсом, кампанией, условиями, состоянием подтверждения, источниками
    и применимыми расчётом/стоимостью. Маршруты не вызывают LLM — только
    инструменты MCP. Неизвестное намерение — ValueError.
    """
    if intent not in INTENT_ROUTES:
        raise ValueError(
            f"неизвестное намерение «{intent}»; доступно: {sorted(INTENT_ROUTES)}"
        )
    calls = []
    notices = []
    ege_scores = dict(profile.get("ege_scores") or {})
    achievements = list(profile.get("individual_achievements") or [])
    grounds = [str(ground).lower() for ground in profile.get("declared_grounds") or ()]
    olympiads = [
        item for item in profile.get("olympiads") or () if isinstance(item, dict)
    ]
    options = []

    def candidates(funding=None, with_subjects=True):
        """find_programs по городам/направлениям; дубли — конфликт источников (ТЗ 3-7).

        Ключ повтора — вуз + направление + программа: у укрупнённых групп
        program=None, и без направления разные направления вуза схлопываются
        в одну карточку.
        """
        calls.append("find_programs")
        subjects = (list(ege_scores) or None) if with_subjects else None
        cities = profile.get("cities") or [profile.get("city")]
        directions = profile.get("directions") or [profile.get("direction")]
        programs = []
        budget_by_funding = {"budget": True, "paid": False}
        for city in cities:
            for direction in directions:
                answer = _find_programs(
                    subjects=subjects,
                    budget=budget_by_funding.get(funding),
                    city=city,
                    direction=direction,
                    limit=100,
                )
                if isinstance(answer, dict):
                    programs.extend(answer.get("programs", []))
                else:
                    notices.append(f"find_programs: {answer}")
        kept = []
        conflicts = set()
        seen = {}
        for program in programs:
            key = (
                program.get("university"),
                program.get("program"),
                program.get("direction"),
            )
            source = program.get("source")
            if key in seen:
                if source and seen[key].get("source") != source:
                    conflicts.add(key)
                    merged = seen[key].get("sources") or [seen[key].get("source")]
                    seen[key]["sources"] = list(merged) + [source]
                    notices.append(
                        f"конфликт источников для «{program.get('program')}» "
                        f"({program.get('university')}) — обе ссылки сохранены"
                    )
                continue
            seen[key] = program
            kept.append(program)
        for program in kept:
            if not program.get("source") and not program.get("sources"):
                notices.append(
                    f"«{program.get('program')}» ({program.get('university')}): "
                    "источник отсутствует — вариант пропущен (пробел покрытия)"
                )
        kept = [
            program
            for program in kept
            if program.get("source") or program.get("sources")
        ]
        return kept, conflicts

    if intent == "bvi":
        kept, conflicts = candidates(with_subjects=False)
        for program in kept:
            key = (
                program.get("university"),
                program.get("program"),
                program.get("direction"),
            )
            sources = program.get("sources") or [program.get("source")]
            state = "unknown" if key in conflicts else "conditional"
            conditions = (
                "БВИ по диплому без вступительных испытаний; право требует "
                "подтверждения документами"
            )
            if key in conflicts:
                conditions = "конфликт источников — обе ссылки сохранены; " + conditions
            grounds_note = "; ".join(
                f"{item.get('name')} ({item.get('result')}), "
                f"испытание: {item['exam_to_confirm']}"
                for item in olympiads
                if item.get("exam_to_confirm")
            )
            if grounds_note:
                conditions += f". Основание: {grounds_note}"
            options.append(
                _admission_option(
                    program,
                    "БВИ",
                    profile,
                    state,
                    conditions,
                    sources,
                )
            )

    if intent == "full_match":
        notices.append(
            "rank_chances ещё не реализован — ранжирование подключается позже"
        )
        preferences = [
            item.lower() for item in profile.get("funding_preferences") or ()
        ]
        pay_online = "paid" in preferences
        if not pay_online:
            notices.append(
                "платные варианты пропущены — платное вне funding_preferences"
            )
        kept, conflicts = candidates(funding=None)
        jobs = [
            {
                "university": program.get("university"),
                "ege_scores": ege_scores,
                "achievements": achievements,
                "funding": "budget",
            }
            for program in kept
        ]
        scores = list(_calc_score_batch(jobs))
        calls.extend(["calc_score"] * len(kept))
        for program, score in zip(kept, scores):
            key = (
                program.get("university"),
                program.get("program"),
                program.get("direction"),
            )
            conflicted = key in conflicts
            sources = program.get("sources") or [program.get("source")]
            prefix = ""
            state = "conditional"
            if conflicted:
                state = "unknown"
                prefix = "конфликт источников — обе ссылки сохранены; "
            elif score.get("status") == "coefficient_unconfirmed":
                state = "unknown"
                prefix = "коэффициент не подтверждён; "
            elif score.get("status") == "ok":
                state = "confirmed"
            if score.get("status") != "ok":
                notices.append(
                    f"calc_score ({program.get('university')}): {score.get('message')}"
                )
            citations = [
                item["citation"]["source"]
                for item in score.get("breakdown") or []
                if isinstance(item.get("citation"), dict)
            ]
            options.append(
                _admission_option(
                    program,
                    "общий",
                    profile,
                    state,
                    prefix + "расчёт по баллам ЕГЭ и ИД; условия проверит Юрист",
                    sources + citations,
                    score={
                        "total": score.get("total_score"),
                        "breakdown": score.get("breakdown"),
                    },
                )
            )
            quota_conditions = (
                prefix + "особая квота: основание требует подтверждения документами"
            )
            target_conditions = (
                prefix + "целевое обучение: основание требует подтверждения договором"
            )
            if pay_online:
                options.append(
                    _admission_option(
                        program,
                        "платное",
                        profile,
                        "unknown" if conflicted else "conditional",
                        prefix + "платное обучение; стоимость из каталога",
                        sources,
                        cost=_latest_cost(program),
                    )
                )
            for ground in grounds:
                if "квота" in ground:
                    options.append(
                        _admission_option(
                            program,
                            "квота",
                            profile,
                            "unknown" if conflicted else "conditional",
                            quota_conditions,
                            sources,
                        )
                    )
                if "цел" in ground:
                    options.append(
                        _admission_option(
                            program,
                            "целевой",
                            profile,
                            "unknown" if conflicted else "conditional",
                            target_conditions,
                            sources,
                        )
                    )

    if intent == "hundred_points":
        exams = sorted(
            {
                item["exam_to_confirm"]
                for item in olympiads
                if item.get("exam_to_confirm")
            }
        )
        kept, conflicts = candidates(funding="budget")
        if not exams:
            for program in kept:
                options.append(
                    _admission_option(
                        program,
                        "общий (право на 100 баллов)",
                        profile,
                        "not_applicable",
                        "нет олимпиады с испытанием — право на 100 баллов не применимо",
                        [program.get("source")],
                    )
                )
        jobs = []
        pairs = []
        for program in kept:
            for exam in exams:
                pairs.append((program, exam))
                jobs.append(
                    {
                        "university": program.get("university"),
                        "ege_scores": {**ege_scores, exam: 100},
                        "achievements": achievements,
                        "funding": "budget",
                    }
                )
        scores = list(_calc_score_batch(jobs))
        calls.extend(["calc_score"] * len(jobs))
        for (program, exam), score in zip(pairs, scores):
            key = (
                program.get("university"),
                program.get("program"),
                program.get("direction"),
            )
            conflicted = key in conflicts
            sources = program.get("sources") or [program.get("source")]
            state = "unknown" if conflicted else "conditional"
            conditions = f"право на 100 баллов по испытанию «{exam}»"
            if conflicted:
                conditions = "конфликт источников — обе ссылки сохранены; " + conditions
            options.append(
                _admission_option(
                    program,
                    f"право на 100 баллов ({exam})",
                    profile,
                    state,
                    conditions + "; требует подтверждения дипломом",
                    sources,
                    score={
                        "total": score.get("total_score"),
                        "breakdown": score.get("breakdown"),
                    },
                )
            )

    if intent == "narrow_achievements":
        jobs = [
            {
                "university": university,
                "ege_scores": ege_scores,
                "achievements": achievements,
            }
            for university in universities or ()
        ]
        scores = list(_calc_score_batch(jobs))
        calls.extend(["calc_score"] * len(jobs))
        for university, score in zip(universities or (), scores):
            state = "confirmed" if score.get("status") == "ok" else "unknown"
            if score.get("status") != "ok":
                notices.append(f"calc_score ({university}): {score.get('message')}")
            citations = [
                item["citation"]["source"]
                for item in score.get("breakdown") or []
                if isinstance(item.get("citation"), dict)
            ]
            options.append(
                _admission_option(
                    None,
                    "расчёт ИД",
                    profile,
                    state,
                    "расчёт индивидуальных достижений по коэффициентам корпуса",
                    citations,
                    score={
                        "total": score.get("total_score"),
                        "breakdown": score.get("breakdown"),
                    },
                    university=university,
                )
            )
        if not universities:
            notices.append("укажите вузы для расчёта ИД (universities)")

    if intent == "paid":
        preferences = [
            item.lower() for item in profile.get("funding_preferences") or ()
        ]
        if "paid" not in preferences:
            notices.append(
                "платные варианты пропущены — платное вне funding_preferences"
            )
        kept, conflicts = candidates(funding="paid")
        for program in kept:
            calls.append("cost")
            key = (
                program.get("university"),
                program.get("program"),
                program.get("direction"),
            )
            sources = program.get("sources") or [program.get("source")]
            state = "unknown" if key in conflicts else "conditional"
            options.append(
                _admission_option(
                    program,
                    "платное",
                    profile,
                    state,
                    "платное обучение; стоимость из каталога",
                    sources,
                    cost=_latest_cost(program),
                )
            )

    notices.extend(validate_admission_options(options))
    return {
        "intent": intent,
        "route": INTENT_ROUTES[intent],
        "calls": calls,
        "options": options,
        "notice": notices,
    }
