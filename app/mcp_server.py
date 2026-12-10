import json
from functools import cache
from pathlib import Path
from typing import Literal, TypedDict

from mcp.server.mcpserver import MCPServer

CATALOG_PATH = Path(__file__).resolve().parents[1] / "data/catalog/programs.json"
ACHIEVEMENT_SCORES_PATH = CATALOG_PATH.with_name("achievement_scores.json")
ENTRANCE_RULES_PATH = CATALOG_PATH.with_name("entrance_rules.json")
UNIVERSITY_ALIASES_PATH = CATALOG_PATH.with_name("university_aliases.json")
server = MCPServer("Каталог программ")

EGE_ALIASES = {
    "информатика и икт": "информатика",
    "математика": "математика (профильная)",
    "профильная математика": "математика (профильная)",
}


class ProgramSearchResult(TypedDict):
    programs: list[dict]
    total: int


class EligibilityResult(TypedDict, total=False):
    status: str
    reason: str
    matched_set: list[str]
    matched_sets: list[list[str]]
    checks: list[dict]
    sources: list[dict]
    programs: list[str]
    same_sets_for_all_programs: bool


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


@server.tool(
    structured_output=True,
    description=(
        "Проверить набор предметов, минимальные баллы и ДВИ по пилотным "
        "правилам 2026 года. Для СПбГУ укажите название программы, если их "
        "несколько; для МЭИ данные относятся к очному обучению в Москве. "
        "Неизвестные условия возвращаются как не подтверждённые."
    ),
)
def check_eligibility(
    university: str,
    program_code: str,
    scores: dict[str, int],
    program: str | None = None,
    additional_exam_passed: bool | None = None,
) -> EligibilityResult:
    if any(not 0 <= score <= 100 for score in scores.values()):
        raise ValueError("Укажите баллы ЕГЭ от 0 до 100 для каждого предмета")
    score_keys = {ege_subject_key(subject): score for subject, score in scores.items()}
    if len(score_keys) != len(scores):
        raise ValueError("Укажите каждый предмет ЕГЭ один раз")
    aliases = json.loads(UNIVERSITY_ALIASES_PATH.read_bytes())
    name = normalize(university)
    alias = next(
        (
            entry
            for entry in aliases
            if name
            in {normalize(value) for value in [entry["university"], *entry["aliases"]]}
        ),
        None,
    )
    rules = json.loads(ENTRANCE_RULES_PATH.read_bytes())
    candidates = [
        rule
        for rule in rules
        if alias
        and rule["university"] == alias["university"]
        and rule["program_code"] == program_code
    ]
    catalog_programs = [
        entry
        for entry in read_catalog()
        if alias
        and entry["university"] == alias["university"]
        and entry.get("program_code") == program_code
        and entry.get("ege_subjects_year") == 2026
    ]
    catalog_names = {entry["program"] for entry in catalog_programs if entry["program"]}
    rules_by_program = [rule for rule in candidates if rule["program"]]
    names = {rule["program"] for rule in rules_by_program}
    universal = next((rule for rule in candidates if rule["program"] is None), None)
    selected = next(
        (
            rule
            for rule in candidates
            if program
            and rule["program"]
            and normalize(rule["program"]) == normalize(program)
        ),
        None,
    )
    if selected is None:
        selected = universal
    same_sets = False
    if selected is None and not program and catalog_names == names:
        if len(catalog_names) == 1:
            selected = rules_by_program[0]
        elif rules_by_program and all(
            {
                frozenset(ege_subject_key(subject) for subject in option["subjects"])
                for option in rule["subject_sets"]
            }
            == {
                frozenset(ege_subject_key(subject) for subject in option["subjects"])
                for option in rules_by_program[0]["subject_sets"]
            }
            and rule["additional_exam"] == rules_by_program[0]["additional_exam"]
            for rule in rules_by_program[1:]
        ):
            selected = rules_by_program[0]
            same_sets = True
    if selected is None:
        sources = []
        if candidates:
            sources = list(
                {
                    source["document"]: source
                    for rule in candidates
                    for source in rule["sources"]
                }.values()
            )
        elif alias and alias["chunk"]:
            document = f"data/corpus/raw/{alias['chunk']} — Правила приёма 2026.pdf"
            if (CATALOG_PATH.parents[2] / document).is_file():
                sources = [{"document": document, "page": None, "quote": None}]
        reason = (
            "набор предметов зависит от программы"
            if candidates and not program
            else "правила не подтверждены"
        )
        result = {
            "status": "не подтверждено",
            "reason": reason,
            "matched_set": [],
            "matched_sets": [],
            "checks": [],
            "sources": sources,
        }
        if catalog_names or names:
            result["programs"] = sorted(catalog_names or names)
        return result

    sources = selected["sources"]
    matching = [
        option
        for option in selected["subject_sets"]
        if {ege_subject_key(subject) for subject in option["subjects"]}
        <= score_keys.keys()
    ]
    checks = []
    if not matching:
        checks.append(
            {
                "condition": "набор предметов",
                "status": "fail",
                "detail": "Нет полного подходящего набора предметов",
                "sources": sources,
            }
        )
    else:
        checks.append(
            {
                "condition": "набор предметов",
                "status": "ok",
                "detail": ", ".join(matching[0]["subjects"]),
                "sources": sources,
            }
        )
        option = matching[0]
        for subject in option["subjects"]:
            minimum = (option["minimums"] or {}).get(subject)
            actual = score_keys[ege_subject_key(subject)]
            if minimum is None:
                status, detail = (
                    "unknown",
                    f"{subject}: минимум не подтверждён, балл {actual}",
                )
            elif actual < minimum:
                status, detail = "fail", f"{subject}: балл {actual}, минимум {minimum}"
            else:
                status, detail = "ok", f"{subject}: балл {actual}, минимум {minimum}"
            checks.append(
                {
                    "condition": f"минимум: {subject}",
                    "status": status,
                    "detail": detail,
                    "sources": sources,
                }
            )
    if selected["additional_exam"]["required"]:
        if additional_exam_passed is None:
            status, detail = "unknown", "Требуется ДВИ, результат не указан"
        elif additional_exam_passed:
            status, detail = "ok", "ДВИ пройдено"
        else:
            status, detail = "fail", "ДВИ не пройдено"
        checks.append(
            {"condition": "ДВИ", "status": status, "detail": detail, "sources": sources}
        )
    failures = [check for check in checks if check["status"] == "fail"]
    unknown = [check for check in checks if check["status"] == "unknown"]
    if failures:
        status, reason = "не допущен", failures[0]["detail"]
    elif unknown:
        status, reason = "не подтверждено", unknown[0]["detail"]
    else:
        status, reason = "допущен", "Проверенные условия выполнены"
    result = {
        "status": status,
        "reason": reason,
        "matched_set": matching[0]["subjects"] if matching else [],
        "matched_sets": [option["subjects"] for option in matching],
        "checks": checks,
        "sources": sources,
    }
    if same_sets:
        result["same_sets_for_all_programs"] = True
    return result


if __name__ == "__main__":
    server.run(transport="stdio")
