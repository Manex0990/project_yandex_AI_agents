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

    Портфель хранит budget как true/false, инструмент — funding как budget/paid.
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
        direction=direction,
        funding=funding,
    )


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


def run_cycle(request_text, portfolio_text=""):
    """Цикл «Подборщик → programs.md → Юрист → remarks.md → пересборка» (D-09).

    Максимум MAX_ROUNDS раундов, лимит вызовов на агента — MAX_STEPS,
    таймауты — в провайдере и MCP-клиенте. Превышение лимита или невалидный
    ответ — контролируемое завершение с пометкой, а не падение прогона.
    Возвращает: rounds_used, stop_reason, total_tokens.
    """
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

