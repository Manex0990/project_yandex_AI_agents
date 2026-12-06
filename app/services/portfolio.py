"""portfolio.py — валидация и файловые операции портфеля (portfolio v1, SCHEMA.md)."""

import json
from pathlib import Path

from app.services import confirmations

PORTFOLIO_PATH = Path(__file__).resolve().parents[2] / "data" / "memory" / "portfolio.json"

PORTFOLIO_FIELDS = (
    "ege_scores",
    "individual_achievements",
    "olympiads",
    "benefits",
    "budget",
    "city",
    "direction",
)

# типы льгот — фиксированный перечень; новая льгота — запись в DECISIONS.md
BENEFIT_TYPES = ("special_right", "target_training", "special_quota")

SCORE_MIN, SCORE_MAX = 0, 100


def validate_portfolio(data):
    """Возвращает список нарушений схемы портфеля; пустой список — данные валидны."""
    errors = []
    if not isinstance(data, dict):
        return ["портфель должен быть JSON-объектом"]

    for key in data:
        if key not in PORTFOLIO_FIELDS:
            errors.append(f"«{key}»: неизвестное поле — схема portfolio v1 заморожена")
    for key in PORTFOLIO_FIELDS:
        if key not in data:
            errors.append(f"нет обязательного поля «{key}»")

    scores = data.get("ege_scores")
    if not isinstance(scores, dict):
        errors.append("ege_scores: ожидался объект «предмет: балл»")
    else:
        for subject, score in scores.items():
            if isinstance(score, bool) or not isinstance(score, int):
                errors.append(f"ege_scores[«{subject}»]: балл должен быть целым числом")
            elif not SCORE_MIN <= score <= SCORE_MAX:
                errors.append(f"ege_scores[«{subject}»]: балл вне диапазона 0…100")

    achievements = data.get("individual_achievements")
    if not isinstance(achievements, list) or not all(
        isinstance(item, str) for item in achievements
    ):
        errors.append("individual_achievements: ожидался список строк")

    olympiads = data.get("olympiads")
    if not isinstance(olympiads, list):
        errors.append("olympiads: ожидался список")
    else:
        for olympiad in olympiads:
            if not isinstance(olympiad, dict) or set(olympiad) != {"name", "result"}:
                errors.append("olympiads: запись — объект с полями name и result")

    benefits = data.get("benefits")
    if not isinstance(benefits, list):
        errors.append("benefits: ожидался список типов льгот")
    else:
        allowed = ", ".join(BENEFIT_TYPES)
        for benefit in benefits:
            if benefit not in BENEFIT_TYPES:
                errors.append(
                    f"«{benefit}»: неизвестный тип льготы — допустимо: {allowed}"
                )

    if not isinstance(data.get("budget"), bool):
        errors.append("budget: ожидался true или false")
    for key in ("city", "direction"):
        if not isinstance(data.get(key), str):
            errors.append(f"{key}: ожидалась строка")

    return errors


def read_portfolio():
    """Читает портфель с диска; файла нет или он пуст — None (портфель не создан)."""
    if not PORTFOLIO_PATH.exists():
        return None
    text = PORTFOLIO_PATH.read_text(encoding="utf-8")
    if not text.strip():
        return None
    data = json.loads(text)
    errors = validate_portfolio(data)
    if errors:
        raise ValueError("портфель на диске не проходит схему: " + "; ".join(errors))
    return data


def write_portfolio(data, confirmed=False, actor="unknown"):
    """Пишет портфель после подтверждения (D-10) и валидации portfolio v1.

    Без confirmed=True — отказ ConfirmationRequired, файл не меняется;
    подтверждённая запись логируется в data/logs/confirmations.jsonl.
    """
    confirmations.ensure_confirmed(confirmed, "write_portfolio")
    errors = validate_portfolio(data)
    if errors:
        raise ValueError("портфель не проходит схему portfolio v1: " + "; ".join(errors))
    PORTFOLIO_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    PORTFOLIO_PATH.write_text(payload + "\n", encoding="utf-8")
    confirmations.log_confirmation(actor, "write_portfolio")


def delete_portfolio(confirmed=False, actor="unknown"):
    """Удаляет портфель после подтверждения (D-10); нет файла — FileNotFoundError.

    Подтверждённое удаление логируется в data/logs/confirmations.jsonl.
    """
    confirmations.ensure_confirmed(confirmed, "delete_portfolio")
    PORTFOLIO_PATH.unlink()
    confirmations.log_confirmation(actor, "delete_portfolio")

