"""portfolio.py — валидация портфеля абитуриента по схеме portfolio v1 (SCHEMA.md)."""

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

