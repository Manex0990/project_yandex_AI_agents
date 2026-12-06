"""orchestrator.py — валидатор обмена и цикл «Подборщик ↔ Юрист» (SCHEMA.md, D-09)."""

import json
import re
from pathlib import Path

from app import config
from app.providers import yandex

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


def _find_programs(subjects=None, budget=None, city=None, direction=None):
    """Инструмент find_programs: подбор программ по фильтрам (ТЗ 2-3, B2.2).

    Реализация — app/mcp_server.py Александра; контракт его параметров:
    ege_subjects (список предметов), city, funding («budget»/«paid»),
    direction. Портфельный бюджет (true/false) отображается на funding.
    Таймаут MCP_TIMEOUT_SEC применит вызов через MCP-клиент (ТЗ 2-3).
    """
    try:
        from app.mcp_server import find_programs
    except ImportError:
        return "ИНСТРУМЕНТ НЕДОСТУПЕН: MCP-сервер ещё не подключён."
    funding = None if budget is None else ("budget" if budget else "paid")
    return find_programs(
        ege_subjects=subjects,
        city=city,
        funding=funding,
        direction=direction,
    )


def _calc_score(university, ege_scores, achievements=None, year=2026, funding="budget"):
    """Инструмент calc_score: сумма баллов с достижениями по корпусу (ТЗ 3-1, B2.3)."""
    try:
        from app.mcp_server import calc_score
    except ImportError:
        return {
            "status": "unknown",
            "message": "ИНСТРУМЕНТ НЕДОСТУПЕН: MCP-сервер ещё не подключён.",
            "university": university,
            "total_score": None,
            "breakdown": [],
            "unconfirmed_achievements": list(achievements or ()),
        }
    return calc_score(university, ege_scores, achievements, year=year, funding=funding)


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
    """Блок «ОТВЕТЫ ИНСТРУМЕНТОВ» для ДАННЫХ Подборщика.

    Сейчас вызывается find_programs; calc_score (ТЗ 3-1) и rank_chances
    (ТЗ 3-2) добавляются в этот блок сразу после их реализации.
    """
    filters = _portfolio_filters(portfolio_text)
    return f"find_programs → {_find_programs(**filters)}"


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
    Возвращает: rounds_used, stop_reason, total_tokens.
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
    tool_block = _tool_data_block(portfolio_text)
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
            "ЧАНКИ КОРПУСА:\n(не переданы — поиск подключается позже, B1.4)\n"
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

    return {
        "rounds_used": rounds_used,
        "stop_reason": stop_reason,
        "total_tokens": total_tokens,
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
        "program": program.get("program"),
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
                )
                if isinstance(answer, dict):
                    programs.extend(answer.get("programs", []))
                else:
                    notices.append(f"find_programs: {answer}")
        return programs

    if intent == "bvi":
        for program in candidates(with_subjects=False):
            grounds_note = "; ".join(
                f"{item.get('name')} ({item.get('result')}), "
                f"испытание: {item['exam_to_confirm']}"
                for item in olympiads
                if item.get("exam_to_confirm")
            )
            conditions = (
                "БВИ по диплому без вступительных испытаний; право требует "
                "подтверждения документами"
            )
            if grounds_note:
                conditions += f". Основание: {grounds_note}"
            options.append(
                _admission_option(
                    program,
                    "БВИ",
                    profile,
                    "conditional",
                    conditions,
                    [program.get("source")],
                )
            )

    if intent == "full_match":
        notices.append(
            "rank_chances ещё не реализован — ранжирование подключается позже"
        )
        pay_online = "paid" in [
            item.lower() for item in profile.get("funding_preferences") or ()
        ]
        for program in candidates(funding=None):
            sources = [program.get("source")]
            score = _calc_score(
                program.get("university"), ege_scores, achievements, funding="budget"
            )
            calls.append("calc_score")
            state = "confirmed" if score.get("status") == "ok" else "unknown"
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
                    "расчёт по баллам ЕГЭ и ИД; условия проверит Юрист",
                    sources + citations,
                    score={
                        "total": score.get("total_score"),
                        "breakdown": score.get("breakdown"),
                    },
                )
            )
            if pay_online:
                options.append(
                    _admission_option(
                        program,
                        "платное",
                        profile,
                        "conditional",
                        "платное обучение; стоимость из каталога",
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
                            "conditional",
                            "особая квота: основание требует подтверждения документами",
                            sources,
                        )
                    )
                if "цел" in ground:
                    options.append(
                        _admission_option(
                            program,
                            "целевой",
                            profile,
                            "conditional",
                            "целевое обучение: основание требует подтверждения договором",
                            sources,
                        )
                    )

    if intent == "hundred_points":
        exam_to_confirm = next(
            (
                item.get("exam_to_confirm")
                for item in olympiads
                if item.get("exam_to_confirm")
            ),
            None,
        )
        for program in candidates(funding="budget"):
            if exam_to_confirm is None:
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
                continue
            ege_with_100 = {**ege_scores, exam_to_confirm: 100}
            score = _calc_score(
                program.get("university"), ege_with_100, achievements, funding="budget"
            )
            calls.append("calc_score")
            options.append(
                _admission_option(
                    program,
                    "общий (право на 100 баллов)",
                    profile,
                    "conditional",
                    (
                        f"право на 100 баллов по испытанию «{exam_to_confirm}» "
                        "требует подтверждения дипломом"
                    ),
                    [program.get("source")],
                    score={
                        "total": score.get("total_score"),
                        "breakdown": score.get("breakdown"),
                    },
                )
            )

    if intent == "narrow_achievements":
        for university in universities or ():
            calls.append("calc_score")
            score = _calc_score(university, ege_scores, achievements)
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
        for program in candidates(funding="paid"):
            calls.append("cost")
            options.append(
                _admission_option(
                    program,
                    "платное",
                    profile,
                    "conditional",
                    "платное обучение; стоимость из каталога",
                    [program.get("source")],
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

