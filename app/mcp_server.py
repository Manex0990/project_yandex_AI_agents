import json
from functools import cache
from pathlib import Path
from typing import Literal, TypedDict

from mcp.server.mcpserver import MCPServer

CATALOG_PATH = Path(__file__).resolve().parents[1] / "data/catalog/programs.json"
ACHIEVEMENT_SCORES_PATH = CATALOG_PATH.with_name("achievement_scores.json")
server = MCPServer("Каталог программ")

EGE_ALIASES = {
    "информатика и икт": "информатика",
    "математика": "математика (профильная)",
    "профильная математика": "математика (профильная)",
}


class ProgramSearchResult(TypedDict):
    programs: list[dict]
    total: int


class ScoreResult(TypedDict):
    status: Literal["ok", "coefficient_unconfirmed"]
    message: str | None
    university: str
    year: int
    funding: str
    ege_score: int | None
    achievement_score: int | None
    total_score: int | None
    breakdown: list[dict]
    cap_citation: dict | None
    unconfirmed_achievements: list[str]


@cache
def read_catalog():
    return json.loads(CATALOG_PATH.read_bytes())


@cache
def read_achievement_scores():
    return json.loads(ACHIEVEMENT_SCORES_PATH.read_bytes())


def normalize(text):
    return " ".join(text.casefold().replace("ё", "е").split())


def ege_subject_key(subject):
    name = normalize(subject)
    if not name:
        raise ValueError("Название предмета ЕГЭ не может быть пустым")
    return EGE_ALIASES.get(name, name)


def latest_admissions(admissions, funding):
    remaining = {"budget", "paid"} if funding is None else {funding}
    latest = {}
    for year in sorted(admissions, reverse=True):
        for kind, admission in admissions[year].items():
            if kind in remaining:
                latest.setdefault(year, {})[kind] = admission
                remaining.remove(kind)
        if not remaining:
            break
    return latest


@server.tool(
    structured_output=True,
    description=(
        "Поиск по каталогу приёма. Передайте все предметы ЕГЭ абитуриента "
        "в ege_subjects. ege_year задаёт год требований к экзаменам. "
        "funding фильтрует историческую статистику бюджетного или платного приёма."
    ),
)
def find_programs(
    ege_subjects: list[str] | None = None,
    city: str | None = None,
    funding: Literal["budget", "paid"] | None = None,
    direction: str | None = None,
    ege_year: int | None = None,
    limit: int = 20,
    offset: int = 0,
) -> ProgramSearchResult:
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("Укажите limit от 1 до 100 и неотрицательный offset")

    subject_keys = None
    if ege_subjects is not None:
        subject_keys = {ege_subject_key(subject) for subject in ege_subjects}
    city = normalize(city or "")
    direction = normalize(direction or "")
    programs = []
    total = 0
    for program in read_catalog():
        if city and city != normalize(program.get("city") or ""):
            continue
        if direction and not any(
            direction in normalize(label)
            for label in (
                program["direction"],
                program["program"] or "",
                program.get("program_code") or "",
            )
        ):
            continue
        if ege_year is not None and ege_year != program.get("ege_subjects_year"):
            continue
        if subject_keys is not None and not any(
            {ege_subject_key(subject) for subject in option} <= subject_keys
            for option in program.get("ege_subject_options") or ()
        ):
            continue

        admissions = latest_admissions(program["admissions"], funding)
        if not admissions:
            continue
        if offset <= total < offset + limit:
            programs.append(dict(program, admissions=admissions))
        total += 1
    return {"programs": programs, "total": total}


def score_citation(rule, page, section):
    return {
        "university": rule["university"],
        "document": rule["document"],
        "page": page,
        "section": section,
        "source": f"{rule['source']}#page={page}",
    }


@server.tool(
    structured_output=True,
    description=(
        "Сложить баллы предметов ЕГЭ для программы и общие индивидуальные "
        "достижения. Передавайте коды только для достижений, условия которых "
        "подтверждены. БВИ, право на 100 баллов, ДВИ и целевая квота "
        "учитываются отдельно."
    ),
)
def calc_score(
    university: str,
    ege_scores: dict[str, int],
    achievements: list[str] | None = None,
    year: int = 2026,
    funding: Literal["budget", "paid"] = "budget",
) -> ScoreResult:
    if not ege_scores or any(not 0 <= score <= 100 for score in ege_scores.values()):
        raise ValueError("Укажите баллы ЕГЭ от 0 до 100 для каждого предмета")
    if len({ege_subject_key(subject) for subject in ege_scores}) != len(ege_scores):
        raise ValueError("Укажите каждый предмет ЕГЭ один раз")

    codes = list(dict.fromkeys(normalize(code) for code in achievements or ()))
    name = normalize(university)
    rule = next(
        (
            rule
            for rule in read_achievement_scores()
            if year == rule["year"]
            and funding in rule["funding"]
            and name
            in {normalize(alias) for alias in [rule["university"], *rule["aliases"]]}
        ),
        None,
    )
    confirmed = rule["achievements"] if rule else {}
    unconfirmed = [code for code in codes if code not in confirmed]
    if rule is None or unconfirmed:
        return {
            "status": "coefficient_unconfirmed",
            "message": "коэффициент не подтверждён",
            "university": rule["university"] if rule else university,
            "year": year,
            "funding": funding,
            "ege_score": None,
            "achievement_score": None,
            "total_score": None,
            "breakdown": [],
            "cap_citation": None,
            "unconfirmed_achievements": unconfirmed,
        }

    best_by_group = {}
    for code in codes:
        achievement = confirmed[code]
        group = achievement.get("group", code)
        if (
            group not in best_by_group
            or achievement["points"] > best_by_group[group]["points"]
        ):
            best_by_group[group] = {
                "achievement": code,
                "points": achievement["points"],
                "citation": score_citation(
                    rule, achievement["page"], achievement["section"]
                ),
            }

    breakdown = list(best_by_group.values())
    achievement_score = min(rule["cap"], sum(item["points"] for item in breakdown))
    ege_score = sum(ege_scores.values())
    return {
        "status": "ok",
        "message": None,
        "university": rule["university"],
        "year": year,
        "funding": funding,
        "ege_score": ege_score,
        "achievement_score": achievement_score,
        "total_score": ege_score + achievement_score,
        "breakdown": breakdown,
        "cap_citation": score_citation(rule, rule["cap_page"], rule["cap_section"]),
        "unconfirmed_achievements": [],
    }


if __name__ == "__main__":
    server.run(transport="stdio")
