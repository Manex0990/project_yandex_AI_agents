"""Эндпоинт программ: GET /programs — карточки из живого ответа (ТЗ 3-1)."""

import re

from flask import Blueprint, render_template

programs_bp = Blueprint("programs", __name__)

# категории шансов rank_chances — множественное число; единственное —
# алиас старых ответов инструмента
_RANKING_CATEGORIES = {
    "надёжные": "reliable",
    "надёжная": "reliable",
    "средние": "medium",
    "средняя": "medium",
    "амбициозные": "ambitious",
    "амбициозная": "ambitious",
}
_CATEGORY_ORDER = {"reliable": 0, "medium": 1, "ambitious": 2}


def _build_source_item(university, url, year=None, basis_label=None):
    """Карточка источника в формате вуз → документ → страница."""
    page_match = re.search(r"#page=(\d+)", url)
    page = int(page_match.group(1)) if page_match else 1

    if "ege.hse.ru" in url:
        year_part = year or "актуальный год"
        basis_part = f", {basis_label}" if basis_label else ""
        doc_title = f"Мониторинг качества приёма ЕГЭ ({year_part}{basis_part})"
    elif "postupashkin.ru" in url:
        doc_title = f"Сводка проходных баллов Postupashkin.ru ({year or '2026'})"
    elif ".pdf" in url.lower():
        filename = url.split("#")[0].rstrip("/").split("/")[-1]
        doc_title = filename or "Сводка приёмной комиссии (PDF)"
    else:
        doc_title = "Официальная сводка приёма"

    return {
        "university": university,
        "document": doc_title,
        "page": page,
        "snippet": f"Первоисточник данных приёма: {url}",
        "url": url,
    }


def _option_to_card(option):
    """Карточка программы из варианта ответа admission_routes (SCHEMA.md, раздел 9)."""
    university = option.get("university") or "Данных нет"
    ranking = (option.get("ranking") or {}).get("category")
    text = option.get("conditions") or ""
    # убираем служебные формулировки оркестратора — пользователю нужен понятный текст
    text = text.replace("конфликт источников — обе ссылки сохранены; ", "")
    text = text.replace("; условия проверит Юрист", "").replace(
        "условия проверит Юрист", ""
    )
    text = text.strip().rstrip(";").strip()
    confirmation = option.get("confirmation")

    conditions = []
    if text:
        conditions.append(text)
    score = option.get("score") or {}
    if score.get("total") is not None:
        conditions.append(f"Расчёт баллов (ЕГЭ и ИД): {score['total']}")

    sources = []
    seen_urls = set()
    for url in option.get("sources") or []:
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        sources.append(_build_source_item(university, url))
    cost = option.get("cost") or {}

    return {
        "university": university,
        "name": option.get("program"),
        "category": _RANKING_CATEGORIES.get(ranking),
        "chance": ranking,
        "cost": cost.get("rub"),
        "cost_year": cost.get("year"),
        "cost_basis": cost.get("basis"),
        "competition": option.get("competition"),
        "conditions": conditions,
        "sources": sources,
        "url": sources[0]["url"] if sources else None,
        "conditions_unverified": confirmation in ("conditional", "unknown"),
        "id_coeff_unverified": "коэффициент не подтверждён" in text,
        "warnings": [],
    }


def _sort_cards(cards):
    """Порядок от надёжных к амбициозным; без категории — в конце."""
    return sorted(
        cards, key=lambda card: _CATEGORY_ORDER.get(card.get("category") or "", 99)
    )


@programs_bp.route("/programs")
def programs():
    """Страница программ — карточки из живого ответа оркестратора (ТЗ 3-1)."""
    from app.orchestrator import admission_routes
    from app.services import portfolio as portfolio_service

    profile = portfolio_service.read_portfolio() or {}
    result = admission_routes("full_match", profile)

    # профиль с фильтрами дал пусто — показываем все программы с понятной пометкой
    filtered_note = ""
    if profile and not result.get("options"):
        result = admission_routes("full_match", {})
        filtered_note = (
            "По фильтрам из профиля (город и направление) совпадений не нашлось, "
            "поэтому показаны все программы. Измените город и направление в профиле "
            "и сохраните его, чтобы подбор стал точнее."
        )

    # один вариант на программу и конкурс — без дублирующих карточек
    seen = set()
    options = []
    for option in result["options"]:
        key = (
            option.get("university"),
            option.get("program"),
            option.get("competition"),
        )
        if key in seen:
            continue
        seen.add(key)
        options.append(option)
    cards = _sort_cards([_option_to_card(option) for option in options])

    return render_template(
        "programs.html",
        programs=cards,
        is_demo=False,
        filtered_note=filtered_note,
    )
