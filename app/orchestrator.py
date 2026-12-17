"""orchestrator.py — валидатор обмена и цикл «Подборщик ↔ Юрист» (SCHEMA.md, D-09)."""

import asyncio
import json
import os
import queue
import re
import sys
import threading
from itertools import zip_longest
from pathlib import Path

from app import config
from app.providers import yandex
from app.services import sanitizer, scanner
from app.services.portfolio import selected_cities, selected_funding

AGENT_NAMES = {"searcher.md": "Подборщик", "layer.md": "Юрист"}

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


def _find_programs(
    subjects=None, budget=None, city=None, direction=None, limit=None, campaign=2026
):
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
        if campaign != 2026:
            arguments["campaign"] = campaign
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


def _program_scores(program, scores, campaign, funding):
    """Лучший полный набор конкретного конкурса без лишних предметов."""
    from app.mcp_server import (
        competition_matches,
        ege_subject_key,
        entrance_rules_index,
        normalize,
    )

    if not scores:
        return {}
    by_key = {ege_subject_key(name): name for name in scores}
    key = (program.get("university"), normalize(program.get("direction") or ""))
    rules = [
        rule
        for rule in entrance_rules_index().get(key, ())
        if rule["campaign"] == campaign
        and competition_matches(rule, funding)
        and (
            not program.get("program_code")
            or rule["program_code"] == program["program_code"]
        )
    ]
    if program.get("program"):
        named = [
            rule
            for rule in rules
            if normalize(rule.get("program") or "") == normalize(program["program"])
        ]
        rules = named or [rule for rule in rules if not rule.get("program")]
    options = [opt for rule in rules for opt in rule["subject_sets"]]
    if not options and program.get("ege_subjects_year") in (None, campaign):
        options = [
            {"subjects": group} for group in program.get("ege_subject_options") or []
        ]
    if not options:
        return scores if len(scores) <= 3 else {}

    matches = []
    for option in options:
        minimums = option.get("minimums") or {}
        selected = {}
        for subject in option["subjects"]:
            name = by_key.get(ege_subject_key(subject))
            if name is None or scores[name] < (minimums.get(subject) or 0):
                break
            selected[name] = scores[name]
        else:
            matches.append(selected)
    return max(matches, key=lambda group: sum(group.values()), default={})


def _applicant_score(ege_scores, score_basis):
    """Показатель абитуриента под шкалу программы (DATASETS §4).

    entrance_exam_sum — сумма баллов (пилот СПбГУ); ege_per_subject —
    средний балл по выбранным предметам: групповой средний сравнивается со
    средним абитуриента, прямое сравнение группы с суммой запрещено.
    """
    values = list(ege_scores.values())
    if not values:
        return None
    if score_basis == "entrance_exam_sum":
        return sum(values)
    return sum(values) / len(values)


def _can_rank_total(program, selected, achievements, campaign, funding):
    """Переходим от среднего к сумме только для однозначного конкурса без ДВИ."""
    from app.mcp_server import (
        _achievement_points,
        competition_matches,
        ege_subject_key,
        entrance_rules_index,
        normalize,
        passing_score_rows,
    )

    university = program["university"]
    rows = passing_score_rows(university, dict(program, funding=funding), campaign)
    if len(rows) != 1 or not rows[0].get("source"):
        return False
    row = rows[0]
    rules = [
        rule
        for rule in entrance_rules_index().get(
            (university, normalize(program["direction"])), ()
        )
        if rule["campaign"] == campaign
        and rule["program_code"] == row["program_code"]
        and competition_matches(rule, funding)
        and (not row["profile"] or rule.get("program") == row["profile"])
    ]
    subjects = {ege_subject_key(subject) for subject in selected}
    if not rules or not all(
        not (rule.get("additional_exam") or {}).get("required")
        and any(
            {ege_subject_key(name) for name in option["subjects"]} == subjects
            for option in rule["subject_sets"]
        )
        for rule in rules
    ):
        return False
    _, _, _, points = _achievement_points(university, achievements, campaign, funding)
    return bool(points)


def _rank_chances_batch(
    programs, ege_scores, campaign, funding="budget", achievements=None
):
    """Категории шансов серией MCP (rank_chances, B2.4): вызов на шкалу и балл.

    programs — записи каталога (со score_basis); сопоставимость шкалы,
    группы и финансирования подтверждает вызывающая сторона
    (comparison_confirmed) после сверки score_basis записи и показателя
    абитуриента по DATASETS §4 — инструмент дополнительно проверяет допуск,
    источник и год. Возвращает (словарь по ключу вуз+программа+направление,
    число вызовов MCP); сбой даёт reason, а не исключение.
    """
    groups = {}
    for program in programs:
        basis = program.get("score_basis")
        if basis not in ("ege_per_subject", "entrance_exam_sum"):
            continue
        selected = _program_scores(program, ege_scores, campaign, funding)
        if selected and achievements and _can_rank_total(
            program, selected, achievements, campaign, funding
        ):
            basis = "entrance_exam_sum"
        score = _applicant_score(selected, basis)
        if score is not None:
            groups.setdefault((basis, score), []).append(program)
    items = []
    for (basis, score), group in groups.items():
        candidates = [
            {
                "university": program.get("university"),
                "direction": program.get("direction"),
                "program": program.get("program"),
                "program_code": program.get("program_code"),
                "funding": funding,
                "admission_status": "допущен",
                "comparison_confirmed": True,
                **(
                    {"achievements": achievements}
                    if achievements and basis == "entrance_exam_sum"
                    else {}
                ),
            }
            for program in group
        ]
        items.append(
            (
                basis,
                {
                    "score": score,
                    "score_basis": basis,
                    "candidates": candidates,
                    "campaign": campaign,
                },
            )
        )
    if not items:
        return {}, 0

    def empty_ranking(candidate):
        return {
            "category": None,
            "status": "no_category",
            "university": candidate.get("university"),
            "program": candidate.get("program"),
            "direction": candidate.get("direction"),
            "reason": "сопоставимость не подтверждена",
        }

    ranking = {}
    calls_used = 0
    try:
        answers = _mcp_calls([("rank_chances", arguments) for _, arguments in items])
        calls_used = len(items)
    except Exception as error:  # noqa: BLE001 — сбой ранжирования деградирует в отсутствие категории
        reason = f"сбой rank_chances: {error}"
        for _, arguments in items:
            for candidate in arguments["candidates"]:
                entry = empty_ranking(candidate)
                entry["reason"] = reason
                ranking[(entry["university"], entry["program"], entry["direction"])] = (
                    entry
                )
        return ranking, 0
    for (basis, arguments), answer in zip(items, answers):
        if "__error__" in answer:
            for candidate in arguments["candidates"]:
                entry = empty_ranking(candidate)
                entry["reason"] = f"сбой rank_chances: {answer['__error__']}"
                ranking[(entry["university"], entry["program"], entry["direction"])] = (
                    entry
                )
            continue
        for result in answer.get("results", []):
            key = (
                result.get("university"),
                result.get("program"),
                result.get("direction"),
            )
            ranking[key] = result
    return ranking, calls_used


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
    """Предметы ЕГЭ, бюджет, город и направление из портфеля — фильтры find_programs.

    Предметы канонизируются под каталог: лейбл формы «Математика (профиль)»
    превращается в «Математика» — ege_subject_key на MCP-сервере доводит его
    до «математика (профильная)»; без этого фильтр отсекает весь каталог.
    """
    try:
        portfolio = json.loads(portfolio_text)
    except json.JSONDecodeError:
        return {}
    if not isinstance(portfolio, dict):
        return {}
    filters = {}
    if isinstance(portfolio.get("ege_scores"), dict):
        filters["subjects"] = [
            subject.replace(" (профиль)", "") for subject in portfolio["ege_scores"]
        ]
    for key in ("budget", "city", "direction"):
        value = portfolio.get(key)
        if value:
            filters[key] = value
    return filters


def _tuition_options(answer, filters, maximum, notes):
    """Фильтр по актуальному тарифу применяется и к следующим страницам MCP."""
    rows = list(answer.get("programs", []))
    if answer.get("total", 0) > len(rows):
        pages = [
            (
                "find_programs",
                {
                    "funding": "paid",
                    "city": filters.get("city"),
                    "direction": filters.get("direction"),
                    "ege_subjects": filters.get("subjects"),
                    "limit": 100,
                    "offset": offset,
                },
            )
            for offset in range(100, answer["total"], 100)
        ]
        for page in _mcp_calls(pages):
            if "__error__" in page:
                notes.append("часть каталога недоступна, поиск неполный")
                break
            rows.extend(page["programs"])
    matches = [
        row
        for row in rows
        if (cost := _latest_cost(row))
        and cost["basis"] == "current"
        and cost["rub"] <= maximum
    ]
    if len(matches) > 20:
        notes.append("для ответа переданы первые 20 совпадений")
    return matches[:20]


def _tuition_citations(programs, reply):
    from app.mcp_server import fee_records

    for program in programs:
        name = program.get("program")
        cost = program.get("latest_tuition") or {}
        if not name or name.casefold() not in reply.casefold():
            continue
        university = program["university"]
        for fee in fee_records(university, program.get("program_code"), name):
            source = fee["source"]
            if (
                fee["year"] == cost.get("year")
                and fee["amount_rub_per_year"] == cost.get("amount_rub_per_year")
                and source.get("page")
            ):
                yield (
                    f"{university} → {source['url'].split('/')[-1]} → "
                    f"стр. {source['page']}: {source['quote']}"
                )
                break


def _chat_city_search(filters, maximum, notes):
    """Фильтры и следующие страницы одного города относятся к одному вызову."""
    answer = _find_programs(**filters)
    programs = answer.get("programs", []) if isinstance(answer, dict) else []
    if isinstance(answer, dict) and filters and answer.get("total") == 0:
        if filters.get("subjects"):
            retry = {key: value for key, value in filters.items() if key != "subjects"}
            filters = retry
            answer = _find_programs(**retry)
            programs = answer.get("programs", []) if isinstance(answer, dict) else []
            notes.append(
                "предметный фильтр снят: подтверждённые наборы ЕГЭ для этого "
                "города/направления в каталоге отсутствуют; наборы предметов "
                "проверит Юрист по чанкам корпуса"
            )
        if isinstance(answer, dict) and answer.get("total") == 0:
            notes.append(
                "совпадений 0 при фильтрах портфеля — "
                f"город «{filters.get('city') or 'не задан'}», "
                f"направление «{filters.get('direction') or 'не задано'}». "
                "Город в каталоге пишется целиком (например, «Санкт-Петербург», "
                "«Москва»), направление — часть названия направления."
            )
    if maximum and isinstance(answer, dict) and "__error__" not in answer:
        programs = _tuition_options(answer, filters, maximum, notes)
        fields = (
            "university",
            "program",
            "direction",
            "city",
            "program_code",
            "latest_tuition",
        )
        answer = {
            "programs": [{key: row.get(key) for key in fields} for row in programs],
            "total": len(programs),
        }
    return answer, programs


def _tool_data_block(portfolio_text):
    """Блок «ОТВЕТЫ ИНСТРУМЕНТОВ» для ДАННЫХ Подборщика и найденные программы.

    find_programs вызывается до цикла (ТЗ 3-1); найденные программы идут
    в ЧАНКИ КОРПУСА Юриста. calc_score и rank_chances вызываются в маршрутах
    намерений (admission_routes, ТЗ 3-6).

    Предметный фильтр учитывает только записи каталога с подтверждёнными
    наборами ЕГЭ (D-26); если для города/направления таких записей нет —
    фильтр снимается с пометкой (D-38), наборы предметов проверит Юрист
    по чанкам корпуса. Полная пустота при фильтрах — факт о фильтрах
    в ДАННЫХ, чтобы Подборщик объяснил пользователю причину.
    """
    filters = _portfolio_filters(portfolio_text)
    try:
        portfolio = json.loads(portfolio_text)
    except json.JSONDecodeError:
        portfolio = {}
    if not isinstance(portfolio, dict):
        portfolio = {}
    if portfolio.get("max_tuition"):
        modes = ["paid"]
    elif portfolio.get("funding") in ("budget", "paid"):
        modes = [portfolio["funding"]]
    elif "budget" in portfolio or portfolio.get("funding_preferences"):
        modes = selected_funding(portfolio)
    else:
        modes = [None]
    if len(modes) == 1:
        return _chat_funding_block(portfolio, filters, modes[0])

    blocks, rows, rankings = [], [], {}
    for mode, label in (("budget", "Бюджет"), ("paid", "Платное")):
        block, group, ranks = _chat_funding_block(portfolio, filters.copy(), mode)
        blocks.append(f"{label}\n{block}")
        rows.extend(group)
        for key, rank in ranks.items():
            rankings.setdefault(key, rank)
    return "\n\n".join(blocks), rows, rankings


def _chat_funding_block(portfolio, filters, funding):
    """Конкурсы с разным финансированием сравниваются отдельно."""
    if funding:
        filters["budget"] = funding == "budget"
    maximum = portfolio.get("max_tuition")
    if maximum:
        filters["limit"] = 100
    notes = []
    ranks = {}
    cities = selected_cities(portfolio)
    if len(cities) > 1:
        groups = []
        for city in cities:
            answer, group = _chat_city_search({**filters, "city": city}, maximum, notes)
            if not isinstance(answer, dict) or "__error__" in answer:
                notes.append(f"поиск в городе «{city}» недоступен")
            groups.append(group)
        # Берём по варианту из каждого города, чтобы один вуз не занял весь ответ.
        combined = [
            row for batch in zip_longest(*groups) for row in batch if row is not None
        ]
        programs = combined[: max(20, len(cities))]
        if len(programs) < len(combined):
            notes.append(f"переданы первые {len(programs)} вариантов по городам")
        answer = {"programs": programs, "total": len(programs)}
    else:
        if cities:
            filters["city"] = cities[0]
        answer, programs = _chat_city_search(filters, maximum, notes)
    block = f"find_programs → {answer}"
    if notes:
        block += "\n\nКомментарий оркестратора: " + "; ".join(notes) + "."
    ege_scores = portfolio.get("ege_scores")
    if isinstance(answer, dict) and programs:
        if isinstance(ege_scores, dict) and ege_scores:
            campaign = 2026
            campaign_match = re.search(r"20\d{2}", str(portfolio.get("campaign")))
            if campaign_match:
                campaign = int(campaign_match.group(0))
            funding = funding or "budget"
            ranks, _ = _rank_chances_batch(
                programs,
                ege_scores,
                campaign,
                funding,
                achievements=portfolio.get("individual_achievements"),
            )
            if ranks:
                block += "\n\nrank_chances → " + json.dumps(
                    list(ranks.values()), ensure_ascii=False
                )
            else:
                block += (
                    "\n\nrank_chances → категории не определены "
                    "(нет сопоставимых исторических данных по программам)"
                )
        else:
            block += (
                "\n\nrank_chances → баллы ЕГЭ не заданы — "
                "категории шансов не определяются"
            )
    return block, programs, ranks


def _strip_fences(text):
    """Срезает markdown-забор вокруг ответа модели, если он есть (текст не меняется)."""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.split("\n", 1)[-1]
        if stripped.rstrip().endswith("```"):
            stripped = stripped.rstrip()[:-3]
    return stripped.strip()


def _write_exchange(kind, round_no, body):
    """Собирает файл обмена из ответа модели (GLM 5.4 пишет размышления и
    подразделы до секции, D-41): шапку kind/round ставит оркестратор, из
    ответа берётся требуемая секция («## СПИСОК» / «## ЗАМЕЧАНИЯ»), блоки
    размышлений <think>…</think> вырезаются, markdown-забор срезается.
    Валидатор проверяет итог; при ошибках текст возвращается с errors
    (контролируемая деградация, не падение)."""
    text = _strip_fences(body.strip())
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    target = KIND_SECTION[kind]
    match = re.search(re.escape(target), text, re.IGNORECASE)
    if match:
        text = target + text[match.end() :]
    if kind == "programs" and "## СПИСОК" not in text and "## ОТВЕТ" in text:
        # справочный вопрос (D-48): модель отвечает текстом без списка —
        # СПИСОК обязателен контрактом, плейсхолдер вместо выдуманной строки
        text = "## СПИСОК\nСправочный вопрос: ответ в секции «ОТВЕТ» ниже\n\n" + text
    if kind == "remarks" and not re.search(r"##\s*ЗАМЕЧАНИЯ", text, re.IGNORECASE):
        # свободный текст Юриста вне формата замечаний: сохраняем дословно
        # с честной пометкой, а не превращаем в выдуманные претензии
        text = (
            "## ЗАМЕЧАНИЯ\nЮрист вернул ответ вне формата замечаний — "
            "проверка не завершена, данных нет по условиям вне чанков.\n\n" + text
        )
    text = f"kind: {kind}\nround: {round_no}\n\n{text}\n"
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


def _ask_role(role_file, data_block, emit=None, status=""):
    """Ответ роли: обычный вызов или стрим с событиями в emit (живой веб, D-38)."""
    if emit is None:
        return _ask(role_file, data_block)
    agent = AGENT_NAMES[role_file]
    emit({"event": "status", "agent": agent, "text": status})
    stats = {}
    parts = []
    for delta in yandex.ask_role_stream(role_file, data_block, stats):
        parts.append(delta)
        emit({"event": "delta", "agent": agent, "text": delta})
    tokens = stats.get("tokens", 0)
    print(f"[оркестратор] {role_file}: {tokens} токенов (стрим)")
    return "".join(parts), tokens


def _run_cycle(request_text, portfolio_text="", portfolio=None, emit=None):
    """Цикл «Подборщик → programs.md → Юрист → remarks.md → пересборка» (D-09).

    Максимум MAX_ROUNDS раундов, лимит вызовов на агента — MAX_STEPS,
    таймауты — в провайдере и MCP-клиенте. Превышение лимита или невалидный
    ответ — контролируемое завершение с пометкой, а не падение прогона.
    Возвращает: rounds_used, stop_reason, total_tokens и стык с вебом (ТЗ 3-1):
    reply — пересобранный список программ (programs.md), sources — цитаты
    Юриста «вуз → документ → страница» из замечаний. emit=None — обычный
    режим; с emit — события стрима статуса и дельт агентов.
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
    tool_block, found_programs, ranks = _tool_data_block(portfolio_text)
    campaign_year = 2026
    declared = re.search(r"\b20\d{2}\b", portfolio_text)
    if declared:
        campaign_year = int(declared.group(0))
    corpus_block = _corpus_block(found_programs, campaign_year)
    stop_reason = "max_rounds"
    rounds_used = 0
    remarks_text = ""
    for round_no in range(1, config.MAX_ROUNDS + 1):
        rounds_used = round_no

        if steps["searcher.md"] >= config.MAX_STEPS:
            stop_reason = "max_steps"
            break
        remarks_block = remarks_text.strip() or "это первый раунд"
        searcher_data = (
            f"Текущий раунд: {round_no}\n\n"
            f"ЗАПРОС АБИТУРИЕНТА:\n{sanitizer.sanitize(request_text.strip())}\n\n"
            f"ПОРТФЕЛЬ:\n{portfolio_text.strip() or 'не передан'}\n\n"
            f"ОТВЕТЫ ИНСТРУМЕНТОВ:\n{sanitizer.sanitize(tool_block)}\n\n"
            f"ЗАМЕЧАНИЯ ЮРИСТА (прошлый раунд):\n{remarks_block}\n"
        )
        answer, tokens = _ask_role(
            "searcher.md",
            searcher_data,
            emit=emit,
            status=(
                "пересобирает список по замечаниям Юриста…"
                if round_no > 1
                else "подбирает программы через MCP-каталог…"
            ),
        )
        total_tokens += tokens
        steps["searcher.md"] += 1
        programs_text, errors = _write_exchange("programs", round_no, answer)
        if errors and any(
            "нет секции" in item or "первая секция" in item for item in errors
        ):
            # GLM 5.4 иногда отдаёт пустой контент, израсходовав лимит на
            # размышления: повторный вызов вместо заглушки пользователю
            answer, tokens = _ask_role(
                "searcher.md",
                searcher_data,
                emit=emit,
                status="повторяет сборку списка…",
            )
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
        answer, tokens = _ask_role(
            "layer.md",
            layer_data,
            emit=emit,
            status="проверяет условия по чанкам корпуса…",
        )
        total_tokens += tokens
        steps["layer.md"] += 1
        remarks_text, errors = _write_exchange("remarks", round_no, answer)
        if errors and steps["layer.md"] < config.MAX_STEPS:
            # qwen часто пишет вне формата замечаний: один повторный вызов
            answer, tokens = _ask_role(
                "layer.md",
                layer_data,
                emit=emit,
                status="повторяет проверку условий…",
            )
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
    if portfolio and portfolio.get("max_tuition"):
        citations.extend(_tuition_citations(found_programs, programs_text))
    return {
        "rounds_used": rounds_used,
        "stop_reason": stop_reason,
        "total_tokens": total_tokens,
        "reply": programs_text,
        "sources": citations[:5],
        "ranking": ranks,
        "also_considered": _also_considered_rows(programs_text, ranks),
        "answer_text": _extract_answer_text(programs_text),
    }


def _also_considered_rows(programs_text, ranks, limit=4):
    """Строки «Можете также рассмотреть» из rank_chances (D-42), если модель
    не добавила секцию сама: программы выдачи с самым низким средним баллом
    зачисленных — куда поступить проще."""
    if "ТАКЖЕ РАССМОТРИТЕ" in programs_text or not ranks:
        return None
    scored = []
    for (university, program, direction), entry in ranks.items():
        score = entry.get("average_score")
        name = program or direction or ""
        if isinstance(score, int | float) and name:
            scored.append((score, name, university, entry))
    if len(scored) < 2:
        return None
    scored.sort(key=lambda item: item[0])
    rows = []
    for score, name, university, entry in scored[:limit]:
        year_note = f" (зачислены {entry['year']} г.)" if entry.get("year") else ""
        rows.append(
            [
                name,
                university,
                f"{score:g}{year_note}",
                entry.get("category") or "категория не определена",
            ]
        )
    return rows


def _extract_answer_text(reply_text):
    """Секция «## ОТВЕТ» Подборщика — текст на справочный вопрос (D-48)."""
    found = re.search(r"## ОТВЕТ\s*\n(.*?)(?:\n\s*\n## |\Z)", reply_text, re.DOTALL)
    if found is None:
        return ""
    return found.group(1).strip()


def run_cycle(request_text, portfolio_text="", portfolio=None):
    """Обычный (нестриминговый) запуск цикла; результат — словарь итогов."""
    return _run_cycle(request_text, portfolio_text, portfolio)


def run_cycle_stream(request_text, portfolio_text="", portfolio=None):
    """Тот же цикл для веба: yield событий для SSE-стрима процесса (ТЗ 3-1).

    События: status (агент начал работу), delta (дельта текста агента),
    final (итог — те же ключи, что возвращает run_cycle), error (сбой цикла).
    """
    events: queue.Queue = queue.Queue()

    def worker():
        try:
            result = _run_cycle(
                request_text, portfolio_text, portfolio, emit=events.put
            )
            events.put({"event": "final", **result})
        except Exception as error:  # noqa: BLE001 — сбой цикла превращается в событие, не разрыв SSE
            events.put({"event": "error", "text": str(error)})
        events.put(None)

    worker_thread = threading.Thread(target=worker, daemon=True)
    worker_thread.start()
    while True:
        event = events.get()
        if event is None:
            return
        yield event


def _chat_plan(context):
    """Подборщик выбирает только одно из доступных действий, без доступа к профилю."""
    answer, _ = _ask("chat.md", "ВЫБОР\n" + context)
    text = re.sub(r"<think>.*?</think>", "", answer, flags=re.DOTALL)
    try:
        plan = json.loads(_strip_fences(text))
    except json.JSONDecodeError:
        return {}
    return plan if isinstance(plan, dict) else {}


def _chat_filters(profile, plan):
    """Уточнения из переписки действуют только на текущий подбор."""
    filters = dict(profile)
    if isinstance(plan.get("cities"), list) or isinstance(plan.get("city"), str):
        cities = selected_cities(plan)
        if cities:
            filters.update(cities=cities, city=cities[0])
    direction = plan.get("direction")
    if isinstance(direction, str) and direction.strip():
        filters["direction"] = direction.strip()
    scores = plan.get("ege_scores")
    if isinstance(scores, dict) and scores:
        if not all(
            type(score) is int and 0 <= score <= 100 for score in scores.values()
        ):
            raise ValueError("Баллы ЕГЭ должны быть целыми числами от 0 до 100.")
        filters["ege_scores"] = scores
    funding = plan.get("funding")
    if funding in ("budget", "paid"):
        filters["funding"] = funding
        filters["budget"] = funding == "budget"
    maximum = plan.get("max_tuition")
    if maximum is not None:
        if type(maximum) is not int or maximum <= 0:
            raise ValueError("Уточните максимальную стоимость за год в рублях.")
        filters.update(budget=False, max_tuition=maximum)
    return filters


def _achievement_chunks(search, question, code):
    """Находим сам пункт и общий лимит по ссылкам каталога ИД."""
    from app.mcp_server import read_achievement_scores

    universities = search.lexical_index().mentioned_organizations(question)
    years = set(re.findall(r"\b20\d{2}\b", question))
    for rule in read_achievement_scores():
        if rule["university"] not in universities:
            continue
        if years and str(rule["year"]) not in years:
            continue
        item = rule["achievements"].get(code)
        if not item:
            continue
        for section, page in (
            (item["section"], item["page"]),
            (rule["cap_section"], rule["cap_page"]),
        ):
            number = section.split("п. ")[-1]
            for chunk in search.chunks:
                if (
                    chunk["document"] == rule["document"]
                    and chunk.get("section") == number
                    and chunk["page_start"] <= page <= chunk["page_end"]
                ):
                    yield chunk


OLYMPIAD_QUESTION = re.compile(r"олимпиад|всош|\bвош\b", re.IGNORECASE)
OLYMPIAD_SECTIONS = ("7.4", "7.4.1", "7.5", "7.6")


def _profile_mentioned(profile, text):
    from app.mcp_server import normalize

    word = normalize(profile).split()[0]
    return word[: max(4, len(word) - 2)] in text


def _name_in_text(name, text):
    from app.mcp_server import normalize

    words = re.findall(r"[а-яa-z]+", normalize(name))
    if not words:
        return False
    tokens = re.findall(r"[а-яa-z]+", text)
    if len(words) == 1:
        return words[0] in tokens
    for word in words:
        stem = word[: max(4, len(word) - 2)] if len(word) > 4 else word
        if not any(token.startswith(stem) for token in tokens):
            return False
    return True


def _mentioned_universities(search, question):
    from app.mcp_server import UNIVERSITY_ALIASES_PATH, normalize

    organizations = set(search.lexical_index().mentioned_organizations(question))
    text = normalize(question)
    aliases = json.loads(UNIVERSITY_ALIASES_PATH.read_bytes())
    chunk_names = {chunk["university"] for chunk in search.chunks}
    for entry in aliases:
        names = [entry["university"], entry["short"], *entry["aliases"]]
        if any(name and _name_in_text(name, text) for name in names):
            organization = entry.get("chunk") or entry["university"]
            if organization in chunk_names:
                organizations.add(organization)
    return organizations


def _olympiad_universities(organizations):
    from app.mcp_server import UNIVERSITY_ALIASES_PATH, normalize

    aliases = json.loads(UNIVERSITY_ALIASES_PATH.read_bytes())
    matched = []
    for organization in organizations:
        name = normalize(organization)
        entry = next(
            (
                entry
                for entry in aliases
                if name
                in {
                    normalize(entry["university"]),
                    normalize(entry["short"]),
                    *[normalize(alias) for alias in entry["aliases"]],
                }
            ),
            None,
        )
        matched.append((organization, entry["university"] if entry else organization))
    return matched


def _olympiad_primary_source(row):
    from app.mcp_server import normalize

    sources = row.get("sources") or []
    for source in sources:
        if "Пункт" in (source.get("section") or "") and "олимпиад" in normalize(
            source.get("quote") or ""
        ):
            return source
    for source in sources:
        if "Приложение 9" in (source.get("section") or ""):
            return source
    return sources[0] if sources else None


def _olympiad_program_source(row):
    sources = row.get("sources") or []
    code = row.get("program_code") or ""
    for source in sources:
        section = source.get("section") or ""
        quote = source.get("quote") or ""
        if section.startswith(("Приложение 4.", "Приложение 9")) and (
            code in section or code in quote
        ):
            return source
    return None


def _olympiad_chunks(search, question):
    from app.mcp_server import normalize, read_olympiads

    if not OLYMPIAD_QUESTION.search(question):
        return []
    organizations = _mentioned_universities(search, question)
    if not organizations:
        return []
    matched = _olympiad_universities(organizations)
    catalog_names = {university for _, university in matched}
    rows = [
        row
        for row in read_olympiads()
        if row["campaign"] == 2026 and row["university"] in catalog_names
    ]
    if not rows:
        return []
    text = normalize(question)
    if re.search(r"всош|\bвош\b", text):
        text += " всероссийская олимпиада школьников"
    profiles = []
    for row in rows:
        for profile in re.findall(r"Профиль «([^»]+)»", row["condition"]):
            if profile not in profiles and _profile_mentioned(profile, text):
                profiles.append(profile)
    if profiles:
        rows = [
            row
            for row in rows
            if any(
                normalize(profile) in normalize(row["condition"])
                for profile in profiles
            )
        ]
    if re.search(r"всош|\bвош\b|всероссийск", text):
        rows = [
            row
            for row in rows
            if "всероссийской олимпиады школьников" in normalize(row["condition"])
        ]
    winner = re.search(r"побед|выигр|первое место", text)
    prize = re.search(r"приз[её]р", text)
    if winner or prize:
        rows = [
            row
            for row in rows
            if (not winner or "победител" in normalize(row["condition"]))
            and (not prize or "призер" in normalize(row["condition"]))
        ]
    if not rows:
        return []

    documents = {}
    for chunk in search.chunks:
        if chunk["university"] in organizations:
            documents.setdefault(chunk["university"], chunk["document"])
    short = {
        university: organization for organization, university in matched
    }
    chunks = []
    for chunk in search.chunks:
        if chunk["university"] not in organizations:
            continue
        if chunk.get("section") not in OLYMPIAD_SECTIONS:
            continue
        if len(chunk["text"].strip()) < 20:
            continue
        if (
            chunk.get("section") == "7.4.1"
            and "всероссийской олимпиады" not in normalize(chunk["text"])
        ):
            continue
        chunks.append(chunk)

    groups = {}
    for row in rows:
        groups.setdefault((row["condition"], row["right"]), []).append(row)
    ordered = sorted(groups.items(), key=lambda item: (-len(item[1]), item[0][0]))
    for (condition, right), group in ordered[:3]:
        row = group[0]
        source = _olympiad_primary_source(row)
        if source is None:
            continue
        organization = short[row["university"]]
        document = documents.get(organization, source["document"])
        section = re.sub(r"^Пункт\s+", "", source.get("section") or "")
        page = source.get("page")
        chunks.append(
            {
                "university": organization,
                "document": document,
                "section": section or None,
                "page_start": page,
                "page_end": page,
                "text": (
                    f"{condition} Право: {right}. "
                    f"Программ с таким условием: {len(group)}."
                ),
            }
        )
        for example in group[:2]:
            source = _olympiad_program_source(example)
            if source is None:
                continue
            section = re.sub(r"^Пункт\s+", "", source.get("section") or "")
            page = source.get("page")
            chunks.append(
                {
                    "university": organization,
                    "document": documents.get(organization, source["document"]),
                    "section": section or None,
                    "page_start": page,
                    "page_end": page,
                    "text": (
                        f"{example['program_code']} {example['program']} — "
                        f"право: {example['right']}."
                    ),
                }
            )
    return chunks


def _consultation_sources(question, achievement=None):
    search = _corpus_search()
    chunks = []
    if isinstance(achievement, str) and achievement:
        chunks.extend(_achievement_chunks(search, question, achievement))
    if not chunks:
        chunks = _olympiad_chunks(search, question)
    if not chunks:
        chunks = search.lookup(question).get("chunks", [])
    sources = []
    fragments = []
    for chunk in chunks:
        if scanner.is_infected(chunk["text"]):
            continue
        page = chunk.get("page_start")
        end = chunk.get("page_end")
        if page is not None:
            location = f"стр. {page}"
            if end and end != page:
                location += f"–{end}"
        elif chunk.get("line"):
            location = f"строка {chunk['line']}"
        else:
            location = "страницы не подтверждены"
        if chunk.get("section"):
            prefix = (
                "" if chunk["section"].lower().startswith("приложение") else "п. "
            )
            location = f"{prefix}{chunk['section']}, {location}"
        source = f"{chunk['university']} → {chunk['document']} → {location}"
        sources.append(source)
        fragments.append(f"[{len(sources)}] {source}\n{chunk['text']}")
    return sources, sanitizer.sanitize("\n\n".join(fragments) or "Данных нет")


def _chat_citations(reply, sources, opinion):
    """Принимаем только ссылки на фрагменты, использованные Юристом."""
    used = []

    def cite(match):
        number = int(match[1])
        if not 1 <= number <= len(sources) or match[0] not in opinion:
            return "(не подтверждено)"
        source = sources[number - 1]
        if source not in used:
            used.append(source)
        return f"[{used.index(source) + 1}]"

    text = re.sub(r"\[(\d+)\]", cite, reply)
    if not used:
        return "Подтверждения в документах нет. Уточните вуз, год или условие.", []
    return text, used


# Только самостоятельная просьба целиком, без цитат и общих вопросов.
_PERSONAL_SELECTION = re.compile(
    r"(?:пожалуйста[,\s]+)?(?:подбери(?:те)?|найди(?:те)?|посоветуй(?:те)?)"
    r"\s+мне\s+(?:вуз(?:ы)?|университет(?:ы)?|программ[уы])"
    r"(?:[,\s]+пожалуйста)?[.!?]*",
    re.I,
)
_NO_PROFILE = re.compile(
    r"\b(?:без|не\s+(?:учитывай(?:те)?|используй(?:те)?|бери(?:те)?|читай(?:те)?))"
    r"\s+(?:(?:моего|мой|данных из|уч[её]та)\s+)*(?:профил[ья]|портфел[ья])\b",
    re.I,
)


def chat_events(message, history):
    """Один маршрут для JSON и SSE. Портфель и каталог запрашиваются по смыслу."""
    from app.services import portfolio

    recent = "\n".join(
        f"{item['role']}: {item['text'][:1200]}" for item in history[-6:]
    )
    context = (
        f"ДИАЛОГ:\n{sanitizer.sanitize(recent)}\nВОПРОС:\n{sanitizer.sanitize(message)}"
    )
    yield {"event": "status", "agent": "Подборщик", "text": "уточняет задачу…"}
    plan = _chat_plan(context)
    action = plan.get("action")
    personal = _PERSONAL_SELECTION.fullmatch(message.strip())
    if action == "answer" and personal:
        action = "programs"
    sources = []
    profile = {}
    use_profile = (
        action == "profile"
        or (action == "programs" and plan.get("use_profile", True) is True)
        or (action == "rules" and plan.get("use_profile") is True)
    )
    if use_profile and not _NO_PROFILE.search(message):
        profile = portfolio.read_portfolio() or {}
        saved = json.dumps(profile, ensure_ascii=False) if profile else "не заполнен"
        context += "\nПОРТФЕЛЬ:\n" + sanitizer.sanitize(saved)

    if action == "programs":
        try:
            filters = _chat_filters(profile, plan)
        except ValueError as error:
            yield {"event": "final", "reply": str(error), "sources": []}
            return
        if personal and not any(
            filters.get(key)
            for key in (
                "ege_scores",
                "city",
                "cities",
                "direction",
                "max_tuition",
                "funding",
                "olympiads",
                "individual_achievements",
                "benefits",
            )
        ):
            yield {
                "event": "final",
                "reply": "Уточните направление или предметы и баллы ЕГЭ.",
                "sources": [],
            }
            return
        result = {}
        for event in run_cycle_stream(message, portfolio=filters):
            if event["event"] == "status":
                yield event
            elif event["event"] == "error":
                raise RuntimeError("Сбой цикла подбора")
            elif event["event"] == "final":
                result = event
        reply = result.get("reply", "").partition("## СПИСОК")[2].strip()
        if not reply:
            reply = "Не удалось завершить подбор. Попробуйте ещё раз."
        sources = result.get("sources", [])
        if result.get("stop_reason") in ("max_rounds", "max_steps"):
            reply += (
                "\n\nПроверка условий не завершена. Уточните их в приёмной комиссии."
            )
    elif action in ("rules", "profile"):
        if action == "rules":
            query = plan.get("query")
            if not isinstance(query, str) or not query.strip():
                query = message
            elif OLYMPIAD_QUESTION.search(message):
                query = f"{query} {message}"
            yield {"event": "status", "agent": "Юрист", "text": "сверяет документы…"}
            available, fragments = _consultation_sources(query, plan.get("achievement"))
            opinion, _ = _ask(
                "layer.md",
                f"КОНСУЛЬТАЦИЯ\n{context}\nФРАГМЕНТЫ:\n{fragments}",
            )
            context += "\nЗАКЛЮЧЕНИЕ ЮРИСТА:\n" + sanitizer.sanitize(opinion)
        yield {"event": "status", "agent": "Подборщик", "text": "готовит ответ…"}
        parts = []
        stats = {}
        for delta in yandex.ask_role_stream("chat.md", "ОТВЕТ\n" + context, stats):
            parts.append(delta)
            yield {"event": "delta", "agent": "Подборщик", "text": delta}
        print(f"[оркестратор] chat.md: {stats.get('tokens', 0)} токенов (стрим)")
        reply = "".join(parts)
        if action == "rules":
            reply, sources = _chat_citations(reply, available, opinion)
    else:
        reply = plan.get("reply") if action == "answer" else None
    if isinstance(reply, str):
        reply = re.sub(r"<think>.*?</think>", "", reply, flags=re.DOTALL).strip()
    if not isinstance(reply, str) or not reply:
        reply = "Не удалось понять вопрос. Уточните, что вы хотите узнать."
    yield {"event": "final", "reply": reply, "sources": sources}


def _parse_program_rows(reply_text, section="СПИСОК"):
    """Секция «## СПИСОК» → колонки и строки таблицы для чата (SCHEMA §2, D-40).

    section — заголовок секции (D-42: «ТАКЖЕ РАССМОТРИТЕ» парсится так же).
    Если первой строкой секции была шапка колонок через «|», названия
    колонок берутся из неё (модель подбирает их под смысл вопроса);
    иначе — базовые «Программа, Вуз, Балл, Шанс» с разбором строки
    «название, вуз, балл, шанс» (префиксы «шанс:/категория:» поддержаны).
    """
    found = re.search(rf"## {section}\s*\n(.*?)(?:\n\s*\n|\Z)", reply_text, re.DOTALL)
    if found is None:
        return None, []
    lines = [
        line.strip()
        for line in found.group(1).splitlines()
        if line.strip() and not line.lower().startswith(("ориентир", "условия"))
    ]
    columns = None
    if lines and "|" in lines[0]:
        columns = [
            column.strip(' «»"')
            for column in lines[0].strip("|").split("|")
            if column.strip()
        ]
        lines = lines[1:]
    rows = []
    for line in lines:
        line = re.sub(r"^\d+[.)]\s*", "", line).strip()
        if not line:
            continue
        if columns is None:
            chance = ""
            chance_match = re.search(
                r"(категория шанса\s*:?\s*[^,;\n]+"
                r"|категория\s*:\s*[^,;\n]+"
                r"|шанс[а-я]*\s*:?\s*[^,;\n]+)",
                line,
                re.IGNORECASE,
            )
            if chance_match:
                chance = re.sub(
                    r"^(категория шанса|категория|шанс[а-я]*)\s*:?\s*",
                    "",
                    chance_match.group(1).strip(),
                    flags=re.IGNORECASE,
                )
                line = line[: chance_match.start()].strip().rstrip(",;")
            parts = [
                part.strip(' «»"')
                for part in re.split(r"\s*[—–|]\s*|\s*,\s*", line)
                if part.strip(' «»"')
            ]
            if len(parts) >= 3 and not chance:
                chance = parts.pop()
            score = ""
            for index, part in enumerate(parts):
                number = re.fullmatch(r"(?:балл[а-я]*\s*)?(\d{1,3}(?:\.\d+)?)", part)
                if number:
                    raw = number.group(1)
                    score = raw
                    parts.pop(index)
                    break
            values = [
                parts[0] if parts else line,
                parts[1] if len(parts) > 1 else "",
                score,
                chance,
            ]
        else:
            values = [value.strip(' «»"') for value in line.strip("|").split("|")]
            values += [""] * (len(columns) - len(values))
            values = values[: len(columns)]
        rows.append(values)
    return columns, rows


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
        "city": program.get("city"),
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
    """Стоимость платного обучения в год: тариф 2026 из find_programs
    (latest_tuition, D-44) или последний платный приём каталога (D-22);
    нет данных — None."""
    tuition = program.get("latest_tuition") or {}
    amount = tuition.get("amount_rub_per_year")
    if isinstance(amount, int) and amount > 0:
        return {
            "year": tuition.get("year"),
            "rub": amount,
            "basis": tuition.get("basis") or "historical",
        }
    admissions = program.get("admissions") or {}
    for year in sorted(admissions, reverse=True):
        paid = admissions[year].get("paid")
        if paid and paid.get("tuition_rub_per_year") is not None:
            return {
                "year": year,
                "rub": paid["tuition_rub_per_year"],
                "basis": "historical",
            }
    return None


def _card_cost(program, fees, campaign):
    """Тарифы одной карточки. Групповая цена не переносится на отдельную ОП."""
    from app.mcp_server import (
        entrance_rules_index,
        fee_records,
        normalize,
        passing_scores_index,
    )

    university = program.get("university")
    name = program.get("program")
    code = program.get("program_code")
    direction = program.get("direction") or ""
    rows = [
        fee
        for fee in fees
        if fee["university"] == university
        and fee["year"] == campaign
        and fee["study_form"] == "Очная"
        and (not fee.get("city") or fee["city"] == program.get("city"))
        and fee["amount_rub_per_year"] > 0
    ]
    if name and code:
        rows = fee_records(university, code, name, fees=rows)
    elif (
        rows
        and not name
        and not code
        and direction
        and program.get("granularity") == "direction_group"
    ):
        key = normalize(direction)
        rules = entrance_rules_index().get((university, key), ())
        scores = passing_scores_index().get((university, direction), ())
        codes = {
            row["program_code"] for row in (*rules, *scores) if row.get("program_code")
        }
        rows = [
            fee
            for fee in rows
            if normalize(fee.get("direction") or fee.get("program") or "") == key
            or (not fee.get("direction") and fee["program_code"] in codes)
        ]
    else:
        rows = []

    if not rows:
        cost = _latest_cost(program)
        if cost and cost.get("year"):
            if int(cost["year"]) > campaign:
                return None
            if int(cost["year"]) < campaign:
                cost["basis"] = "historical"
            source = (program.get("latest_tuition") or {}).get("source")
            if source:
                cost["source"] = source
        return cost

    tariffs = []
    for fee in sorted(rows, key=lambda row: row["amount_rub_per_year"]):
        source = fee["source"]
        url = source["url"]
        if source.get("page"):
            url = f"{url.split('#')[0]}#page={source['page']}"
        tariffs.append(
            {
                "code": fee["program_code"],
                "name": fee.get("program") or direction,
                "rub": fee["amount_rub_per_year"],
                "url": url,
                "section": source.get("section"),
            }
        )
    low, high = tariffs[0]["rub"], tariffs[-1]["rub"]
    return {
        "year": campaign,
        "rub": low if low == high else None,
        "basis": "current",
        "tariffs": tariffs,
    }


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
        item
        for item in profile.get("olympiads") or ()
        if isinstance(item, dict) and (item.get("profile") or "").strip()
    ]
    options = []

    campaign_match = re.search(r"20\d{2}", str(profile.get("campaign") or ""))
    campaign = int(campaign_match.group(0)) if campaign_match else 2026

    def candidates(funding=None, with_subjects=True):
        """find_programs по городам/направлениям; дубли — конфликт источников (ТЗ 3-7).

        Ключ повтора — вуз + направление + программа: у укрупнённых групп
        program=None, и без направления разные направления вуза схлопываются
        в одну карточку.
        """
        calls.append("find_programs")
        subjects = (list(ege_scores) or None) if with_subjects else None
        cities = selected_cities(profile) or [None]
        directions = profile.get("directions") or [profile.get("direction")]
        budget_by_funding = {"budget": True, "paid": False}

        def fetch(subjects_filter):
            rows = []
            for city in cities:
                for direction in directions:
                    answer = _find_programs(
                        subjects=subjects_filter,
                        budget=budget_by_funding.get(funding),
                        city=city,
                        direction=direction,
                        limit=100,
                        campaign=campaign,
                    )
                    if isinstance(answer, dict):
                        rows.extend(answer.get("programs", []))
                    else:
                        notices.append(f"find_programs: {answer}")
            return rows

        programs = fetch(subjects)
        if not programs and subjects:
            # D-38: предметный фильтр снимается — наборы ЕГЭ пользователя
            # не совпали с подтверждёнными наборами каталога 2026
            notices.append(
                "предметный фильтр снят: подтверждённые наборы ЕГЭ для этих "
                "городов/направлений в каталоге отсутствуют; наборы предметов "
                "проверит Юрист по чанкам корпуса"
            )
            programs = fetch(None)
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
        if not olympiads:
            notices.append("Для БВИ укажите предмет олимпиады в портфеле")
            kept = []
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
                f"профиль: {item['profile']}"
                for item in olympiads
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
        from app.mcp_server import FEES_PATH

        fees = json.loads(FEES_PATH.read_bytes())
        for funding in selected_funding(profile):
            kept, conflicts = candidates(funding=funding)
            jobs = [
                {
                    "university": program.get("university"),
                    "ege_scores": _program_scores(
                        program, ege_scores, campaign, funding
                    ),
                    "achievements": achievements,
                    "funding": funding,
                }
                for program in kept
            ]
            ready = [job for job in jobs if job["ege_scores"]]
            scores = iter(_calc_score_batch(ready)) if ready else iter(())
            calls.extend(["calc_score"] * len(ready))
            ranks, rank_calls = _rank_chances_batch(
                kept,
                ege_scores,
                campaign,
                funding,
                achievements=achievements,
            )
            calls.extend(["rank_chances"] * rank_calls)
            for program, job in zip(kept, jobs):
                selected = job["ege_scores"]
                score = (
                    next(scores)
                    if selected
                    else _unknown_score(job, "нет полного набора баллов ЕГЭ")
                )
                key = (
                    program.get("university"),
                    program.get("program"),
                    program.get("direction"),
                )
                conflicted = key in conflicts
                sources = program.get("sources") or [program.get("source")]
                cost = _card_cost(program, fees, campaign)
                rank = ranks.get(key)
                ranking = None
                if rank and rank.get("status") == "ok":
                    ranking = rank
                elif rank and rank.get("status") != "ok":
                    notices.append(
                        f"rank_chances ({program.get('university')} "
                        f"«{program.get('direction')}»): {rank.get('reason')}"
                    )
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
                        f"calc_score ({program.get('university')}): "
                        f"{score.get('message')}"
                    )
                citations = [
                    item["citation"]["source"]
                    for item in score.get("breakdown") or []
                    if isinstance(item.get("citation"), dict)
                ]
                options.append(
                    _admission_option(
                        program,
                        "общий" if funding == "budget" else "платное",
                        profile,
                        state,
                        prefix
                        + (
                            "Предметы расчёта — " + ", ".join(selected)
                            if selected
                            else "Нет полного набора баллов ЕГЭ для расчёта"
                        ),
                        sources + citations,
                        score={
                            "total": score.get("total_score"),
                            "subjects": selected,
                            "breakdown": score.get("breakdown"),
                        },
                        ranking=ranking,
                        cost=cost,
                    )
                )
                if funding == "paid":
                    continue
                quota_conditions = (
                    prefix + "особая квота: основание требует подтверждения документами"
                )
                target_conditions = (
                    prefix
                    + "целевое обучение: основание требует подтверждения договором"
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
                                cost=cost,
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
                                cost=cost,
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
        if "paid" not in selected_funding(profile):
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
