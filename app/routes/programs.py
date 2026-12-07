"""Эндпоинт программ: GET /programs."""

import json
import re
from pathlib import Path

from flask import Blueprint, render_template

programs_bp = Blueprint("programs", __name__)

_COMPETITION_LABELS = {
    "Основные места в рамках КЦП": "бюджет, общий конкурс",
    "Платные места": "платное обучение",
}
_CATEGORY_ORDER = {"reliable": 0, "medium": 1, "ambitious": 2}
_catalog_dir = Path(__file__).resolve().parents[2] / "data" / "catalog"
_CATALOG_PATH = _catalog_dir / "programs.json"
_SCORES_PATH = _catalog_dir / "passing_scores.json"

_SCORE_BASIS_LABELS = {
    "ege_per_subject": "за 1 предмет ЕГЭ",
    "entrance_exam_sum": "сумма баллов",
}


def _sort_programs(programs: list[dict]) -> list[dict]:
    """Сортировка по возрастанию конкурса: reliable → medium → ambitious."""
    return sorted(
        programs, key=lambda p: _CATEGORY_ORDER.get(p.get("category") or "", 99)
    )


def _extract_latest_year(admissions: dict) -> tuple[str | None, dict | None]:
    """Возвращает (самый_свежий_год, словарь_данных_за_год)."""
    if not isinstance(admissions, dict) or not admissions:
        return None, None

    def _year_key(y: object) -> int:
        return int(y) if str(y).isdigit() else 0

    latest_year = max(admissions.keys(), key=_year_key)
    year_data = admissions.get(latest_year)
    if not isinstance(year_data, dict):
        return latest_year, None
    return latest_year, year_data


def _build_source_item(
    university: str, url: str, year: str | None, basis_label: str | None = None
) -> dict:
    """Формирует карточку источника в формате вуз → документ → страница."""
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


def _read_json_list(path: Path) -> list[dict]:
    """Безопасно читает список словарей из JSON-файла."""
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    if isinstance(payload, dict):
        items = payload.get("programs") or payload.get("items") or []
    elif isinstance(payload, list):
        items = payload
    else:
        return []
    return [item for item in items if isinstance(item, dict)]


def _index_passing_scores(scores: list[dict]) -> dict[tuple[str, str], list[dict]]:
    """Группирует записи passing_scores.json по (вуз, код_или_направление)."""
    index: dict[tuple[str, str], list[dict]] = {}
    for row in scores:
        comp = str(row.get("competition") or "")
        if "квота" in comp.lower():
            continue
        uni = str(row.get("university") or "").strip().lower()
        code = str(row.get("program_code") or "").strip()
        direction = str(row.get("direction") or "").strip().lower()
        if uni and code:
            index.setdefault((uni, code), []).append(row)
        if uni and direction:
            index.setdefault((uni, direction), []).append(row)
    return index


def _normalize_program(
    raw: dict, scores_index: dict[tuple[str, str], list[dict]] | None = None
) -> dict:
    """Приведение записи каталога к контракту карточки без выдумывания данных."""
    category = raw.get("category")
    if category not in _CATEGORY_ORDER:
        category = None

    university = raw.get("university") or "Данных нет"
    title = (
        raw.get("profile")
        or raw.get("program")
        or raw.get("direction")
        or raw.get("name")
    )

    year, year_data = _extract_latest_year(raw.get("admissions") or {})
    score_basis_raw = raw.get("score_basis") or ""
    score_basis_text = _SCORE_BASIS_LABELS.get(score_basis_raw, score_basis_raw)
    suffix = f" ({score_basis_text})" if score_basis_text else ""

    conditions: list[str] = []
    if isinstance(raw.get("conditions"), list):
        conditions.extend(str(item) for item in raw["conditions"] if item)

    if raw.get("program_code"):
        conditions.append(f"Код направления: {raw['program_code']}")

    if raw.get("degree"):
        conditions.append(f"Уровень: {raw['degree']}")

    if raw.get("passing_score") is not None:
        raw_comp = raw.get("competition") or "конкурс"
        comp_label = _COMPETITION_LABELS.get(raw_comp, raw_comp)
        conditions.append(
            f"Проходной балл (2026, {comp_label}): {raw['passing_score']}"
        )

    cost = raw.get("cost")
    seen_urls: set[str] = set()
    sources: list[dict] = []

    matched_scores: list[dict] = []
    if scores_index:
        uni_key = university.strip().lower()
        code_key = str(raw.get("program_code") or "").strip()
        dir_key = str(raw.get("direction") or raw.get("program") or "").strip().lower()
        matched_scores = (
            scores_index.get((uni_key, code_key))
            or scores_index.get((uni_key, dir_key))
            or []
        )

    for sc in matched_scores[:2]:
        p_score = sc.get("passing_score")
        raw_comp = sc.get("competition") or "конкурс"
        comp = _COMPETITION_LABELS.get(raw_comp, raw_comp)
        if p_score is not None:
            conditions.append(f"Проходной балл (2026, {comp}): {p_score}")
        sc_url = sc.get("source")
        if sc_url and sc_url not in seen_urls:
            seen_urls.add(sc_url)
            sources.append(_build_source_item(university, sc_url, "2026"))

    if year_data:
        for basis_key, basis_label in (("budget", "бюджет"), ("paid", "платное")):
            adm = year_data.get(basis_key)
            if not isinstance(adm, dict):
                continue

            avg_score = adm.get("average_score")
            if avg_score is not None:
                score_line = (
                    f"Средний балл ({year}, {basis_label}): {avg_score}{suffix}"
                )
                conditions.append(score_line)

            enrolled = adm.get("enrolled")
            if enrolled is not None:
                enrolled_line = (
                    f"Зачислено в {year} г. ({basis_label}): {enrolled} чел."
                )
                conditions.append(enrolled_line)

            if cost is None and adm.get("tuition_rub_per_year") is not None:
                cost = adm["tuition_rub_per_year"]

            adm_url = adm.get("source")
            if adm_url and adm_url not in seen_urls:
                seen_urls.add(adm_url)
                item = _build_source_item(university, adm_url, year, basis_label)
                sources.append(item)

    raw_url = raw.get("source")
    if raw_url and raw_url not in seen_urls:
        seen_urls.add(raw_url)
        sources.append(_build_source_item(university, raw_url, year or "2026"))

    if isinstance(raw.get("sources"), list):
        sources = raw["sources"]

    warnings: list[str] = []
    if isinstance(raw.get("warnings"), list):
        warnings = [str(w) for w in raw["warnings"] if w]

    first_url = sources[0]["url"] if sources else None

    cond_unverified = raw.get("conditions_unverified")
    if cond_unverified is None:
        cond_unverified = True

    id_unverified = raw.get("id_coeff_unverified")
    if id_unverified is None:
        id_unverified = True

    return {
        "university": university,
        "name": title,
        "category": category,
        "chance": raw.get("chance"),
        "cost": cost,
        "conditions": conditions,
        "sources": sources,
        "url": raw.get("url") or first_url,
        "conditions_unverified": bool(cond_unverified),
        "id_coeff_unverified": bool(id_unverified),
        "warnings": warnings,
    }


def _load_catalog_sample(limit: int = 12) -> list[dict]:
    """Загрузка статичной выборки из каталога programs.json и passing_scores.json."""
    items = _read_json_list(_CATALOG_PATH)
    scores_items = _read_json_list(_SCORES_PATH)

    if items:
        scores_index = _index_passing_scores(scores_items)
        normalized = [_normalize_program(item, scores_index) for item in items]
    elif scores_items:
        filtered = [
            row
            for row in scores_items
            if "квота" not in str(row.get("competition") or "").lower()
        ]
        normalized = [_normalize_program(row) for row in filtered]
    else:
        return []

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
