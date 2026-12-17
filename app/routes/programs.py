"""Эндпоинт программ: GET /programs — карточки из живого ответа (ТЗ 3-1)."""

import json
import re
from hashlib import sha256
from pathlib import Path
from threading import Lock

from flask import Blueprint, Response, current_app, stream_template

_CATALOG = Path(__file__).resolve().parents[2] / "data" / "catalog"
_SELECTION_LOCK = Lock()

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
_CATEGORY_ORDER = {"bvi_possible": 0, "reliable": 1, "medium": 2, "ambitious": 3}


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

    id_coeff_unverified = "коэффициент не подтверждён" in text
    text = text.removeprefix("коэффициент не подтверждён").lstrip("; ")
    conditions = []
    if text:
        conditions.append(text)
    score = option.get("score") or {}
    if score.get("total") is not None:
        conditions.append(f"Расчёт баллов (ЕГЭ и ИД): {score['total']}")

    rank = option.get("ranking") or {}
    if rank.get("basis") == "passing_score_2026" and rank.get("achievement_score"):
        conditions.append(
            f"Прибавка за ИД в оценке шансов — {rank['achievement_score']}. "
            f"Проходной балл за {rank['year']} год — {rank['passing_score']}."
        )

    sources = []
    seen_urls = set()
    for url in option.get("sources") or []:
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        sources.append(_build_source_item(university, url))
    cost = option.get("cost") or {}
    tariffs = cost.get("tariffs") or []
    amounts = {fee["rub"] for fee in tariffs}

    return {
        "university": university,
        "name": option.get("program"),
        "city": option.get("city"),
        "category": _RANKING_CATEGORIES.get(ranking),
        "chance": ranking,
        "cost": cost.get("rub"),
        "cost_year": cost.get("year"),
        "cost_basis": cost.get("basis"),
        "cost_source": cost.get("source"),
        "tariffs": tariffs,
        "price_range": (min(amounts), max(amounts)) if len(amounts) > 1 else None,
        "competition": option.get("competition"),
        "conditions": conditions,
        "sources": sources,
        "url": sources[0]["url"] if sources else None,
        "conditions_unverified": confirmation in ("conditional", "unknown"),
        "id_coeff_unverified": id_coeff_unverified,
        "warnings": [],
    }


def _sort_cards(cards):
    """Порядок категорий совпадает с фильтрами на странице."""
    return sorted(cards, key=lambda card: _CATEGORY_ORDER.get(card.get("category"), 99))


def _bvi_notes(profile):
    """Проверяем название, профиль и вид диплома. Прочие условия требуют сверки."""
    from app.mcp_server import (
        condition_diploma,
        normalize,
        olympiad_key,
        olympiad_profile_matches,
        read_olympiads,
    )

    results = {
        "победитель": "winner",
        "призер": "prize",
        "winner": "winner",
        "prize": "prize",
    }
    diplomas = set()
    for item in profile.get("olympiads") or []:
        if not isinstance(item, dict):
            continue
        result = results.get(normalize(item.get("result") or ""))
        name = olympiad_key(item.get("name") or "").replace("„", '"').replace("“", '"')
        name = re.sub(r"^олимпиада(?: школьников)?\s+", "", name).strip('" ')
        subject = normalize(item.get("profile") or "")
        if result and name and subject:
            diplomas.add((name, result, subject))
    if not diplomas:
        return {}
    year = re.search(r"20\d{2}", str(profile.get("campaign") or ""))
    campaign = int(year[0]) if year else 2026
    notes = {}
    for row in read_olympiads():
        if row["campaign"] != campaign or row["right"] != "БВИ":
            continue
        condition = olympiad_key(row["condition"])
        allowed = condition_diploma(condition)
        if not any(
            allowed[result]
            and f'"{name}"' in condition
            and olympiad_profile_matches(condition, subject)
            for name, result, subject in diplomas
        ):
            continue
        key = (row["university"], row["program"])
        links = [
            f"{src['url']}#page={src['page']}"
            for src in row["sources"]
            if src.get("page") and (src.get("url") or "").startswith("https://")
        ]
        notes.setdefault(key, []).append(
            {"text": row["condition"], "links": list(dict.fromkeys(links))}
        )
    return notes


def _selection(profile):
    from app.orchestrator import admission_routes

    result = admission_routes("full_match", profile)
    filtered_note = ""
    if profile and not result.get("options") and not _failed(result):
        result = admission_routes("full_match", {})
        filtered_note = (
            "По фильтрам профиля совпадений не нашлось. Показаны варианты без фильтров."
        )

    bvi = _bvi_notes(profile) if not filtered_note else {}
    seen = set()
    cards = []
    for option in result["options"]:
        key = (
            option.get("university"),
            option.get("program"),
            option.get("competition"),
        )
        if key not in seen:
            seen.add(key)
            card = _option_to_card(option)
            if card["competition"] == "общий":
                card["bvi_notes"] = bvi.get((card["university"], card["name"]), [])
                if card["bvi_notes"]:
                    card["category"] = "bvi_possible"
            cards.append(card)
    return {
        "programs": _sort_cards(cards),
        "filtered_note": filtered_note,
        "failed": _failed(result),
    }


def _failed(result):
    return any(
        "сбой" in note.casefold() or "__error__" in note
        for note in result.get("notice", ())
    )


def _selection_key(profile):
    encoded = json.dumps(profile, sort_keys=True, ensure_ascii=False).encode()
    versions = tuple(
        (path.name, path.stat().st_mtime_ns) for path in sorted(_CATALOG.glob("*.json"))
    )
    return sha256(encoded).digest(), versions


def _cached_selection(key):
    cached = current_app.extensions.get("program_selection")
    if cached and cached[0] == key:
        return cached[1]
    return None


def _load_selection(key, profile):
    # Две вкладки с одним портфелем ждут один расчёт.
    with _SELECTION_LOCK:
        cached = _cached_selection(key)
        if cached is not None:
            return cached
        try:
            result = _selection(profile)
        except Exception as error:
            current_app.logger.warning("Сбой подбора: %s", type(error).__name__)
            return {"programs": [], "filtered_note": "", "failed": True}
        if not result["failed"]:
            current_app.extensions["program_selection"] = (key, result)
        return result


@programs_bp.route("/programs")
def programs():
    """Сначала отдаём шапку и экран загрузки, затем карточки."""
    from app.services import portfolio

    profile = portfolio.read_portfolio() or {}
    key = _selection_key(profile)
    response = Response(
        stream_template(
            "programs.html",
            cached=_cached_selection(key),
            load_selection=lambda: _load_selection(key, profile),
        ),
        mimetype="text/html",
    )
    response.cache_control.no_store = True
    return response
