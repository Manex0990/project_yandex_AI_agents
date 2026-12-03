"""orchestrator.py — валидатор файлов обмена агентов по контракту SCHEMA.md."""

import re

from app import config

# обязательная секция для каждого типа файла обмена (раздел 2 SCHEMA.md)
KIND_SECTION = {
    "request": "## ЗАПРОС",
    "programs": "## СПИСОК",
    "remarks": "## ЗАМЕЧАНИЯ",
}

HEADER_FIELDS = ("kind", "round")

# цитата «вуз → документ → страница»: строка с двумя стрелками и номером страницы
CITATION_RE = re.compile(r"^.* → .+ → .*\d.*$", re.MULTILINE)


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

