"""Эндпоинт программ: GET /programs."""

import json
import re
from pathlib import Path

from flask import Blueprint, render_template

programs_bp = Blueprint("programs", __name__)

_CATEGORY_ORDER = {"reliable": 0, "medium": 1, "ambitious": 2}
_CATALOG_PATH = Path(__file__).resolve().parents[2] / "data" / "catalog" / "programs.json"

_SCORE_BASIS_LABELS = {
    "ege_per_subject": "за 1 предмет ЕГЭ",
    "entrance_exam_sum": "сумма баллов",
}


def _sort_programs(programs: list[dict]) -> list[dict]:
    """Сортировка по возрастанию конкурса: reliable → medium → ambitious."""
    return sorted(programs, key=lambda p: _CATEGORY_ORDER.get(p.get("category", ""), 99))


def _extract_latest_admission(admissions: dict) -> tuple[str | None, dict | None, str | None]:
    """Возвращает (год, данные_приёма, основание_обучения) по самому свежему году."""
    if not isinstance(admissions, dict) or not admissions:
        return None, None, None

    latest_year = max(admissions.keys(), key=lambda y: int(y) if str(y).isdigit() else 0)
    year_data = admissions.get(latest_year)
    if not isinstance(year_data, dict):
        return latest_year, None, None

    if isinstance(year_data.get("budget"), dict):
        return latest_year, year_data["budget"], "бюджет"
    if isinstance(year_data.get("paid"), dict):
        return latest_year, year_data["paid"], "платное"
    return latest_year, None, None


def _build_source_item(university: str, url: str, year: str | None) -> dict:
    """Формирует карточку источника в формате вуз → документ → страница."""
    page_match = re.search(r"#page=(\d+)", url)
    page = int(page_match.group(1)) if page_match else 1

    if "ege.hse.ru" in url:
        doc_title = f"Мониторинг качества приёма ЕГЭ ({year or 'актуальный год'})"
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


def _normalize_program(raw: dict) -> dict:
    """Приведение записи каталога к контракту карточки без выдумывания данных."""
    category = raw.get("category")
    if category not in _CATEGORY_ORDER:
        category = "ambitious"

    university = raw.get("university") or "Данных нет"
    title = raw.get("program") or raw.get("direction") or raw.get("name")

    year, latest_adm, basis_label = _extract_latest_admission(raw.get("admissions") or {})
    score_basis_raw = raw.get("score_basis") or ""
    score_basis_text = _SCORE_BASIS_LABELS.get(score_basis_raw, score_basis_raw)

    conditions: list[str] = []
    if isinstance(raw.get("conditions"), list):
        conditions.extend(str(item) for item in raw["conditions"] if item)

    if latest_adm:
        avg_score = latest_adm.get("average_score")
        if avg_score is not None:
            suffix = f" ({score_basis_text})" if score_basis_text else ""
            conditions.append(f"Средний балл ({year}, {basis_label}): {avg_score}{suffix}")

        enrolled = latest_adm.get("enrolled")
        if enrolled is not None:
            conditions.append(f"Зачислено в {year} г. ({basis_label}): {enrolled} чел.")

        budget_places = latest_adm.get("budget_places")
        if budget_places is not None:
            conditions.append(f"Бюджетных мест: {budget_places}")

    if raw.get("program_code"):
        conditions.append(f"Код направления: {raw['program_code']}")

    cost = raw.get("cost")
    if cost is None and latest_adm:
        cost = latest_adm.get("tuition_rub_per_year")

    source_url = raw.get("source") or (latest_adm.get("source") if latest_adm else None)
    sources: list[dict] = []
    if isinstance(raw.get("sources"), list):
        sources = raw["sources"]
    elif source_url:
        sources = [_build_source_item(university, source_url, year)]

    return {
        "university": university,
        "name": title,
        "category": category,
        "chance": raw.get("chance"),
        "cost": cost,
        "conditions": conditions,
        "sources": sources,
        "url": raw.get("url") or source_url,
        "conditions_unverified": bool(raw.get("conditions_unverified", False)),
        "id_coeff_unverified": bool(raw.get("id_coeff_unverified", False)),
    }


def _load_catalog_sample(limit: int = 12) -> list[dict]:
    """Загрузка статичной выборки из реального каталога data/catalog/programs.json."""
    if not _CATALOG_PATH.exists():
        return []

    try:
        payload = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    if isinstance(payload, dict):
        items = payload.get("programs") or payload.get("items") or []
    elif isinstance(payload, list):
        items = payload
    else:
        return []

    normalized = [_normalize_program(item) for item in items if isinstance(item, dict)]
    return _sort_programs(normalized)[:limit]


@programs_bp.route("/programs")
def programs():
    """Страница программ — статичная выборка из реального каталога."""
    programs_data = _load_catalog_sample()

    return render_template(
        "programs.html",
        programs=programs_data,
        is_demo=False,
    )
