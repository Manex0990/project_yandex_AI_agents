"""portfolio.py — валидация и файловые операции портфеля (portfolio v1, SCHEMA.md)."""

import json
from pathlib import Path

from app.services import confirmations

PORTFOLIO_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "memory" / "portfolio.json"
)

PORTFOLIO_FIELDS = (
    "ege_scores",
    "individual_achievements",
    "olympiads",
    "benefits",
    "budget",
)

# city и direction пользователь может не указывать — он как раз ищет,
# куда подходит по баллам (D-47); None и пустая строка — отсутствие
PORTFOLIO_OPTIONAL_FIELDS = ("city", "direction")

# типы льгот — фиксированный перечень; новая льгота — запись в DECISIONS.md
BENEFIT_TYPES = ("special_right", "target_training", "special_quota")

SCORE_MIN, SCORE_MAX = 0, 100

V2_FIELDS = (
    "exams",
    "education_type",
    "declared_grounds",
    "campaign",
    "cities",
    "directions",
    "funding_preferences",
)
EXAM_KINDS = ("ege", "dvi")
EXAM_FIELDS = {"kind", "subject", "year", "score"}
FUNDING_OPTIONS = ("budget", "paid")
OLYMPIAD_REQUIRED = {"name", "result"}
OLYMPIAD_OPTIONAL = {"profile", "status", "year", "grade", "exam_to_confirm"}


def selected_funding(profile):
    """Формы финансирования в портфеле v2 и в старой форме с флагом budget."""
    preferences = profile.get("funding_preferences")
    if preferences:
        return [kind for kind in FUNDING_OPTIONS if kind in preferences]
    return ["budget", "paid"] if profile.get("budget") is False else ["budget"]


def selected_cities(profile):
    """Города в порядке выбора, с поддержкой старого поля city."""
    values = profile.get("cities") or [profile.get("city")]
    cities = {}
    for value in values:
        if isinstance(value, str) and (name := " ".join(value.split())):
            cities.setdefault(name.casefold().replace("ё", "е"), name)
    return list(cities.values())


def validate_portfolio(data, *, allow_legacy=False):
    """Возвращает список нарушений схемы портфеля; пустой список — данные валидны."""
    errors = []
    if not isinstance(data, dict):
        return ["портфель должен быть JSON-объектом"]

    known = (
        set(PORTFOLIO_FIELDS)
        | set(V2_FIELDS)
        | set(PORTFOLIO_OPTIONAL_FIELDS)
    )
    for key in data:
        if key not in known:
            errors.append(
                f"«{key}»: неизвестное поле — схема профиля заморожена (portfolio v2)"
            )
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
            keys = set(olympiad) if isinstance(olympiad, dict) else set()
            extra = keys - OLYMPIAD_REQUIRED - OLYMPIAD_OPTIONAL
            if not OLYMPIAD_REQUIRED <= keys or extra:
                errors.append(
                    "олимпиада: обязательны name и result; дополнительно — "
                    "profile, status, year, grade, exam_to_confirm"
                )
                continue
            if not isinstance(olympiad["name"], str) or not isinstance(
                olympiad["result"], str
            ):
                errors.append("олимпиада: name и result — строки")
            if not allow_legacy and not all(
                isinstance(olympiad.get(key), str) and olympiad[key].strip()
                for key in ("name", "profile", "result")
            ):
                errors.append("Укажите название, предмет и результат олимпиады")
            for key in ("profile", "status", "exam_to_confirm"):
                if key in olympiad and not isinstance(olympiad[key], str):
                    errors.append(f"олимпиада[{key}]: ожидалась строка")
            for key in ("year", "grade"):
                if key in olympiad and (
                    isinstance(olympiad[key], bool)
                    or not isinstance(olympiad[key], int)
                ):
                    errors.append(f"олимпиада[{key}]: ожидалось целое число")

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

    exams = data.get("exams")
    if "exams" in data:
        if not isinstance(exams, list):
            errors.append("exams: ожидался список")
        else:
            for exam in exams:
                if not isinstance(exam, dict) or set(exam) != EXAM_FIELDS:
                    errors.append("exam: объект с полями kind, subject, year, score")
                    continue
                if exam["kind"] not in EXAM_KINDS:
                    errors.append(
                        f"exam[kind]: ожидалось ege или dvi, получено «{exam['kind']}»"
                    )
                if not isinstance(exam["subject"], str):
                    errors.append("exam[subject]: ожидалась строка")
                for key in ("year", "score"):
                    if isinstance(exam[key], bool) or not isinstance(exam[key], int):
                        errors.append(f"exam[{key}]: ожидалось целое число")
    for key in ("education_type", "campaign"):
        if key in data and not isinstance(data[key], str):
            errors.append(f"{key}: ожидалась строка")
    for key in ("declared_grounds", "cities", "directions"):
        items = data.get(key)
        if key in data and (
            not isinstance(items, list)
            or not all(isinstance(item, str) for item in items)
        ):
            errors.append(f"{key}: ожидался список строк")
    preferences = data.get("funding_preferences")
    if "funding_preferences" in data and (
        not isinstance(preferences, list)
        or not all(item in FUNDING_OPTIONS for item in preferences)
    ):
        errors.append("funding_preferences: ожидались значения budget или paid")
    if not isinstance(data.get("budget"), bool):
        errors.append("budget: ожидался true или false")
    for key in PORTFOLIO_OPTIONAL_FIELDS:
        value = data.get(key)
        if value is not None and not isinstance(value, str):
            errors.append(f"{key}: ожидалась строка или null")

    return errors


def read_portfolio():
    """Читает портфель с диска; файла нет или он пуст — None (портфель не создан)."""
    if not PORTFOLIO_PATH.exists():
        return None
    text = PORTFOLIO_PATH.read_text(encoding="utf-8")
    if not text.strip():
        return None
    data = json.loads(text)
    errors = validate_portfolio(data, allow_legacy=True)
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
        raise ValueError(
            "портфель не проходит схему portfolio v1: " + "; ".join(errors)
        )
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


def update_portfolio_fields(updates, confirmed=False, actor="unknown"):
    """Частичное обновление профиля между сообщениями (portfolio v2, D-32).

    Меняет только переданные поля, остальные сохраняет; требует
    подтверждения (D-10) и логируется. Возвращает обновлённый профиль.
    """
    confirmations.ensure_confirmed(confirmed, "update_portfolio")
    merged = {**(read_portfolio() or {}), **updates}
    errors = validate_portfolio(merged)
    if errors:
        raise ValueError("обновлённый профиль не проходит схему: " + "; ".join(errors))
    PORTFOLIO_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(merged, ensure_ascii=False, indent=2)
    PORTFOLIO_PATH.write_text(payload + "\n", encoding="utf-8")
    confirmations.log_confirmation(actor, "update_portfolio")
    return merged
