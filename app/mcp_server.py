import json
import os
import re
import warnings
from contextvars import ContextVar
from datetime import UTC, datetime
from functools import cache, wraps
from inspect import signature
from pathlib import Path
from time import perf_counter
from typing import Literal, NotRequired, TypedDict

from mcp.server.mcpserver import MCPServer

CATALOG_PATH = Path(__file__).resolve().parents[1] / "data/catalog/programs.json"
ACHIEVEMENT_SCORES_PATH = CATALOG_PATH.with_name("achievement_scores.json")
ENTRANCE_RULES_PATH = CATALOG_PATH.with_name("entrance_rules.json")
OLYMPIAD_RIGHTS_PATH = CATALOG_PATH.with_name("olympiad_rights.json")
QUOTA_RIGHTS_PATH = CATALOG_PATH.with_name("quota_rights.json")
COST_RULES_PATH = CATALOG_PATH.with_name("cost_rules.json")
FEES_PATH = CATALOG_PATH.with_name("fees_2026.json")
PASSING_SCORES_PATH = CATALOG_PATH.with_name("passing_scores.json")
OLYMPIADS_PATH = CATALOG_PATH.with_name("olympiads_2026.json")
QUOTA_PLACES_PATH = CATALOG_PATH.with_name("quota_places_2026.json")
QUOTA_ELIGIBILITY_PATH = CATALOG_PATH.with_name("quota_eligibility_2026.json")
TARGET_ALLOCATION_PATH = CATALOG_PATH.with_name("target_allocation_2026.json")
SPECIAL_CATEGORIES_PATH = CATALOG_PATH.with_name("special_categories_2026.json")
OTHER_LEVEL_RULES_PATH = CATALOG_PATH.with_name("other_level_rules_2026.json")
FEES_UNCONFIRMED_PATH = CATALOG_PATH.with_name("fees_unconfirmed_period_2026.json")
OLYMPIAD_LIST_PATH = CATALOG_PATH.parents[1] / (
    "corpus/text/Минобрнауки — Приказ № 521 — Перечень олимпиад школьников 2026–27.txt"
)
UNIVERSITY_ALIASES_PATH = CATALOG_PATH.with_name("university_aliases.json")
MCP_LOG_PATH = Path(
    os.environ.get("MCP_CALLS_PATH", CATALOG_PATH.parents[1] / "logs/mcp_calls.jsonl")
)
server = MCPServer("Каталог программ")
MCP_CALL_ACTIVE = ContextVar("mcp_call_active", default=False)

EGE_ALIASES = {
    "информатика и икт": "информатика",
    "информатика и икт (икт)": "информатика",
    "информатика и информационно-коммуникационные технологии": "информатика",
    "информатика и информационно-коммуникационные технологии (икт)": "информатика",
    "информатика и информационные технологии": "информатика",
    "математика": "математика (профильная)",
    "математика (профиль)": "математика (профильная)",
    "профильная математика": "математика (профильная)",
    "математика профильная": "математика (профильная)",
    "математика профиль": "математика (профильная)",
    "математика (профильный уровень)": "математика (профильная)",
    "математика профильного уровня": "математика (профильная)",
    "математика (профильный)": "математика (профильная)",
    "базовая математика": "математика (базовая)",
    "математика базовая": "математика (базовая)",
    "математика база": "математика (базовая)",
    "математика (база)": "математика (базовая)",
    "математика (базовый уровень)": "математика (базовая)",
    "математика базового уровня": "математика (базовая)",
    "русский": "русский язык",
    "русский яз": "русский язык",
    "обществознание (общество)": "обществознание",
    "общество": "обществознание",
    "английский": "английский язык",
    "немецкий": "немецкий язык",
    "французский": "французский язык",
    "испанский": "испанский язык",
    "китайский": "китайский язык",
    "иностранный": "иностранный язык",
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
    program: str
    applicant_group: str
    admission_basis: str
    right_sources: list[dict]
    applied_replacement: dict
    caveats: list[str]


class SpecialRightsResult(TypedDict):
    status: str
    right: str | None
    reason: str
    matches: list[dict]
    checks: list[dict]
    sources: list[dict]
    universities_without_data: list[str]
    caveats: list[str]
    programs: NotRequired[list[str]]


class ChancesResult(TypedDict):
    results: list[dict]
    message: str


class CostResult(TypedDict):
    status: str
    reason: str
    base: dict | None
    discounts: list[dict]
    applied: list[dict]
    conditional: list[dict]
    incompatible: list[dict]
    total: int | None
    caveats: list[str]
    sources: list[dict]
    options: NotRequired[list[dict]]


class ScoreResult(TypedDict):
    status: Literal["ok", "coefficient_unconfirmed", "route_unconfirmed", "bvi"]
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
    right_sources: NotRequired[list[dict]]
    applied_replacement: NotRequired[dict | None]
    quota_checks: NotRequired[list[dict]]
    route: NotRequired[str]
    competition: NotRequired[str]
    sources: NotRequired[list[dict]]
    caveats: NotRequired[list[str]]


@cache
def read_catalog():
    return json.loads(CATALOG_PATH.read_bytes())


@cache
def read_achievement_scores():
    return json.loads(ACHIEVEMENT_SCORES_PATH.read_bytes())


@cache
def read_passing_scores():
    return json.loads(PASSING_SCORES_PATH.read_bytes())


@cache
def read_olympiads():
    return json.loads(OLYMPIADS_PATH.read_bytes())


@cache
def read_quota_places():
    return json.loads(QUOTA_PLACES_PATH.read_bytes())


@cache
def read_quota_eligibility():
    return json.loads(QUOTA_ELIGIBILITY_PATH.read_bytes())


@cache
def read_other_level_rules():
    return json.loads(OTHER_LEVEL_RULES_PATH.read_bytes())


@cache
def read_fees_unconfirmed():
    return json.loads(FEES_UNCONFIRMED_PATH.read_bytes())


QUOTA_NAMES = {
    "special": ("Особая квота",),
    "separate": ("Отдельная квота",),
    "target": ("Целевая квота", "Целевая детализированная квота"),
}


def condition_levels(condition):
    text = normalize(condition)
    match = re.search(r"(?:уров\w*|ур\.)\s*([ivx,\s–—-]+)", text)
    if match:
        chunk = match[1]
        tokens = re.findall(r"i{1,3}", chunk)
        if len(tokens) == 2 and re.search(r"i{1,3}\s*[–—-]\s*i{1,3}", chunk):
            return set(range(len(tokens[0]), len(tokens[1]) + 1))
        if tokens:
            return {len(token) for token in tokens}
    match = re.search(r"(i{1,3})\s*[–—-]\s*(i{1,3})\s*(?:ур\.|уров)", text)
    if match:
        return set(range(len(match[1]), len(match[2]) + 1))
    return None


def condition_diploma(condition):
    text = normalize(condition)
    return {
        "winner": "победител" in text,
        "prize": "призер" in text,
    }


def condition_classes(condition):
    text = normalize(condition)
    if re.search(r"10\s+или\s+11\s+класс", text):
        return {10, 11}
    return {int(value) for value in re.findall(r"(\d{1,2})\s+класс", text)}


def olympiad_mention(condition, kind, olympiad):
    text = olympiad_key(condition)
    if kind == "vseros":
        return bool(
            re.search(r'всероссийск\w*\s+олимпиад\w*\s+школьник\w*\b(?!\s*")', text)
        )
    if "перечень" in text and "школьников" not in text and '"' not in text:
        return True
    return bool(olympiad) and olympiad_key(olympiad) in olympiad_key(condition)


def olympiad_right_value(right):
    text = normalize(right)
    if text == "бви":
        return "bvi"
    if text.startswith(("100", "максимальное количество")):
        return "score_100"
    return None


def olympiad_exam_subject(row):
    if row.get("exam"):
        return row["exam"]
    match = re.search(r"«([^»]+)»", row["right"])
    return match[1] if match else None


def olympiad_minimum(row):
    if row.get("minimum") is not None:
        return row["minimum"]
    text = normalize(row["condition"])
    for pattern in (
        r"требуется\s+(\d{2,3})\s+и более",
        r"(?:минимум|не ниже)\D{0,20}(\d{2,3})\s+балл",
    ):
        match = re.search(pattern, text)
        if match:
            return int(match[1])
    return None


def olympiad_rows(university, program_code, program):
    rows = [
        row
        for row in read_olympiads()
        if row["university"] == university
        and (not program_code or row["program_code"] == program_code)
        and row["campaign"] == 2026
    ]
    if program:
        exact = [
            row
            for row in rows
            if row.get("program") and normalize(row["program"]) == normalize(program)
        ]
        if exact:
            return exact
        return [
            row
            for row in rows
            if row.get("program")
            and normalize(row["program"]).startswith(normalize(program))
        ]
    return rows


def quota_places_records(university, program_code, program, quota, campaign):
    names = QUOTA_NAMES[quota]
    rows = [
        row
        for row in read_quota_places()
        if row["university"] == university
        and row["campaign"] == campaign
        and row["quota"] in names
        and (not program_code or row["program_code"] == program_code)
    ]
    if program:
        exact = [
            row
            for row in rows
            if row.get("program") and normalize(row["program"]) == normalize(program)
        ]
        rows = exact or [
            row
            for row in rows
            if row.get("program")
            and normalize(row["program"]).startswith(normalize(program))
        ]
    return rows


def quota_seat_check(rows, quota):
    if not rows:
        return {
            "condition": "места квоты",
            "status": "unknown",
            "detail": "Места квоты для программы не подтверждены",
            "sources": [],
        }
    seats = sum(row["seats"] for row in rows if row.get("seats") is not None)
    sources = [source for row in rows for source in row["sources"]]
    if not seats:
        return {
            "condition": "места квоты",
            "status": "unknown",
            "detail": "Число мест квоты не подтверждено",
            "sources": sources,
        }
    detail = f"{seats} мест"
    if quota == "target":
        customers = [
            f"{row['customer']}: {row['seats']}"
            for row in rows
            if row.get("customer") and row.get("seats") is not None
        ]
        if customers:
            detail += " (" + "; ".join(customers) + ")"
    return {
        "condition": "места квоты",
        "status": "информационно",
        "detail": detail,
        "sources": sources,
    }


def quota_eligibility_condition(university, quota, program_code):
    names = QUOTA_NAMES[quota]
    rules = [
        rule
        for rule in read_quota_eligibility()
        if rule["university"] == university
        and rule["quota"] in names
        and (
            not rule.get("program_codes")
            or not program_code
            or program_code in rule["program_codes"]
        )
    ]
    return rules[0] if rules else None


def normalize(text):
    return " ".join(text.casefold().replace("ё", "е").split())


def ege_subject_key(subject):
    name = normalize(subject)
    if not name:
        raise ValueError("Название предмета ЕГЭ не может быть пустым")
    return EGE_ALIASES.get(name, name)


def olympiad_key(name):
    return normalize(name).translate(str.maketrans("«»“”„", '"' * 5))


def olympiad_profile_matches(condition, profile):
    """Профиль диплома не обязательно совпадает с подтверждающим ЕГЭ."""
    subject = normalize(profile or "")
    text = olympiad_key(condition)
    if not subject:
        return False
    explicit = re.findall(r'профиль "([^"]+)"', text)
    if explicit:
        return subject in explicit
    group = re.search(r"один из профилей \(([^)]+)\)", text)
    if group:
        return subject in {value.strip() for value in group[1].split(",")}
    group = re.search(
        r"(?:один из профилей|указанных вступительных испытаний) — ([^.]+)", text
    )
    if group:
        return subject in {v.strip() for v in re.split("[,;]", group[1])}
    return False


def quota_check(
    university, year, funding, quota, basis, basis_confirmed, program_code=None
):
    aliases = json.loads(UNIVERSITY_ALIASES_PATH.read_bytes())
    alias = next(
        (
            entry
            for entry in aliases
            if normalize(university)
            in {normalize(name) for name in [entry["university"], *entry["aliases"]]}
        ),
        None,
    )
    rule = next(
        (
            rule
            for rule in json.loads(QUOTA_RIGHTS_PATH.read_bytes())
            if alias
            and rule["university"] == alias["university"]
            and rule["campaign"] == year
            and rule["quota"] == quota
            and rule["basis"] == basis
        ),
        None,
    )
    if rule is None:
        eligibility = (
            quota_eligibility_condition(alias["university"], quota, program_code)
            if alias
            else None
        )
        if eligibility is None:
            return {
                "condition": "основание квоты",
                "status": "unknown",
                "detail": "Основание или правило квоты не подтверждено",
                "sources": [],
            }
        if funding != "budget":
            status, detail = "unknown", "Правило относится к бюджетным местам"
        elif basis_confirmed is True:
            status, detail = "ok", "Категория подтверждена вызывающей стороной"
        elif basis_confirmed is False:
            status, detail = "fail", "Категория не подтверждена"
        else:
            status, detail = (
                "unknown",
                "Нужно подтвердить документы на основание квоты",
            )
        return {
            "condition": "основание квоты",
            "status": status,
            "detail": detail,
            "condition_text": eligibility["condition"],
            "sources": eligibility["sources"],
        }
    if funding != "budget":
        status, detail = "unknown", "Правило относится к бюджетным местам"
    elif basis_confirmed is True:
        status, detail = "ok", "Категория подтверждена вызывающей стороной"
    elif basis_confirmed is False:
        status, detail = "fail", "Категория не подтверждена"
    else:
        status, detail = "unknown", "Нужно подтвердить документы на основание квоты"
    result = {
        "condition": "основание квоты",
        "status": status,
        "detail": detail,
        "sources": rule["sources"],
    }
    if "exam_condition" in rule:
        result["exam_condition"] = rule["exam_condition"]
    return result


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


PASSING_COMPETITIONS = (
    "Основные места в рамках КЦП",
    "Особая квота",
    "Отдельная квота",
    "Целевая детализированная квота",
    "Целевая недетализированная квота",
    "Платные места",
)


@cache
def passing_scores_index():
    index = {}
    for row in read_passing_scores():
        index.setdefault((row["university"], row["program_code"]), []).append(row)
        index.setdefault((row["university"], row["direction"]), []).append(row)
    return index


@cache
def entrance_rules_index():
    index = {}
    for rule in json.loads(ENTRANCE_RULES_PATH.read_bytes()):
        if rule.get("campaign") == 2026:
            key = (rule["university"], normalize(rule["direction"]))
            index.setdefault(key, []).append(rule)
    return index


def rule_subject_options(program, funding):
    rules = entrance_rules_index().get(
        (program["university"], normalize(program["direction"])), ()
    )
    if program.get("program_code"):
        coded = [
            rule for rule in rules if rule["program_code"] == program["program_code"]
        ]
        rules = coded or rules
    return [
        {ege_subject_key(subject) for subject in option["subjects"]}
        for rule in rules
        if competition_matches(rule, funding)
        for option in rule["subject_sets"]
    ]


def passing_scores_for(program, funding, limit=10):
    key = program.get("program_code") or program["direction"]
    rows = passing_scores_index().get((program["university"], key), [])
    if funding == "budget":
        rows = [row for row in rows if row["competition"] != "Платные места"]
    elif funding == "paid":
        rows = [row for row in rows if row["competition"] == "Платные места"]
    if not rows:
        return None
    order = {name: index for index, name in enumerate(PASSING_COMPETITIONS)}
    groups = sorted(
        rows,
        key=lambda row: (
            order.get(row["competition"], len(order)),
            -row["passing_score"],
        ),
    )
    return {
        "year": 2026,
        "total": len(groups),
        "groups": [
            {
                "competition": row["competition"],
                "profile": row["profile"],
                "passing_score": row["passing_score"],
                "source": row["source"],
            }
            for row in groups[:limit]
        ],
    }


def mcp_outcome(result):
    if result.get("status") in {
        "не подтверждено",
        "не допущен",
        "права нет",
        "coefficient_unconfirmed",
        "route_unconfirmed",
    }:
        return "refusal"
    if result.get("results") and all(
        item.get("status") == "no_category" for item in result["results"]
    ):
        return "refusal"
    return "ok"


def write_mcp_log(tool, parameters, started, outcome):
    try:
        MCP_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with MCP_LOG_PATH.open("a", encoding="utf-8") as log:
            log.write(
                json.dumps(
                    {
                        "caller": "неизвестен",
                        "tool": tool,
                        "parameters": parameters,
                        "time": datetime.now(UTC).isoformat(),
                        "duration_ms": round((perf_counter() - started) * 1000, 3),
                        "outcome": outcome,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    except OSError:
        try:
            warnings.warn("Не удалось записать журнал вызовов MCP", stacklevel=2)
        except Warning:
            pass


def log_mcp_call(function):
    parameters = tuple(signature(function).parameters)

    @wraps(function)
    def logged(*args, **kwargs):
        if MCP_CALL_ACTIVE.get():
            return function(*args, **kwargs)
        token = MCP_CALL_ACTIVE.set(True)
        started = perf_counter()
        outcome = "error"
        try:
            result = function(*args, **kwargs)
            outcome = mcp_outcome(result)
            return result
        finally:
            MCP_CALL_ACTIVE.reset(token)
            names = [
                name
                for index, name in enumerate(parameters)
                if index < len(args) or name in kwargs
            ]
            write_mcp_log(function.__name__, names, started, outcome)

    return logged


async def log_mcp_request(ctx, call_next):
    tools = {
        "find_programs",
        "calc_score",
        "check_eligibility",
        "check_special_rights",
        "rank_chances",
        "estimate_cost",
    }
    params = ctx.params if isinstance(ctx.params, dict) else {}
    name = params.get("name")
    if ctx.method != "tools/call" or not isinstance(name, str) or name not in tools:
        return await call_next(ctx)
    arguments = params.get("arguments")
    arguments = arguments if isinstance(arguments, dict) else {}
    names = [key for key in signature(globals()[name]).parameters if key in arguments]
    started = perf_counter()
    outcome = "error"
    token = MCP_CALL_ACTIVE.set(True)
    try:
        result = await call_next(ctx)
        content = (
            result.model_dump(by_alias=True)
            if hasattr(result, "model_dump")
            else result
        )
        if isinstance(content, dict) and not content.get("isError", False):
            outcome = mcp_outcome(content.get("structuredContent") or {})
        return result
    finally:
        MCP_CALL_ACTIVE.reset(token)
        write_mcp_log(name, names, started, outcome)


server.middleware.append(log_mcp_request)


@server.tool(
    structured_output=True,
    description=(
        "Поиск по каталогу приёма. Передайте все предметы ЕГЭ абитуриента "
        "в ege_subjects. ege_year задаёт год требований к экзаменам. "
        "funding фильтрует историческую статистику, стоимость и проходные "
        "баллы 2026 года бюджетного или платного приёма. "
        "include_unconfirmed добавляет варианты с неподтверждёнными требованиями ЕГЭ."
    ),
)
@log_mcp_call
def find_programs(
    ege_subjects: list[str] | None = None,
    city: str | None = None,
    funding: Literal["budget", "paid"] | None = None,
    direction: str | None = None,
    ege_year: int | None = None,
    limit: int = 20,
    offset: int = 0,
    include_unconfirmed: bool = False,
    campaign: int = 2026,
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
        options = program.get("ege_subject_options") or []
        year_matches = ege_year is None or ege_year == program.get("ege_subjects_year")
        source_options = [
            {ege_subject_key(subject) for subject in option} for option in options
        ]
        if not source_options:
            source_options = rule_subject_options(program, funding)
            year_matches = bool(source_options) and ege_year in (None, 2026)
        if (ege_year is not None or subject_keys is not None) and (
            not year_matches or (subject_keys is not None and not source_options)
        ):
            if not include_unconfirmed:
                continue
            ege_match = "не подтверждено"
        elif subject_keys is not None:
            if not any(option <= subject_keys for option in source_options):
                continue
            ege_match = "совпадает"
        else:
            ege_match = "не проверялось"

        admissions = latest_admissions(program["admissions"], funding)
        if not admissions:
            continue
        if offset <= total < offset + limit:
            programs.append(
                dict(
                    program,
                    admissions=admissions,
                    ege_match=ege_match,
                    display_name=program["program"]
                    or f"Группа направлений: {program['direction']}",
                    latest_tuition=search_tuition(program, campaign),
                    passing_scores=passing_scores_for(program, funding),
                )
            )
        total += 1
    return {"programs": programs, "total": total}


@server.tool(
    structured_output=True,
    description=(
        "Найти программы вне основного набора: уровень «Высшее образование» "
        "и филиалы. Основной набор бакалавриата и специалитета не смешивается."
    ),
)
@log_mcp_call
def find_other_level_programs(
    university: str | None = None,
    program_code: str | None = None,
    program: str | None = None,
    city: str | None = None,
    degree: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> ProgramSearchResult:
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("Укажите limit от 1 до 100 и неотрицательный offset")
    alias = None
    if university:
        aliases = json.loads(UNIVERSITY_ALIASES_PATH.read_bytes())
        alias = next(
            (
                entry
                for entry in aliases
                if normalize(university)
                in {
                    normalize(name) for name in [entry["university"], *entry["aliases"]]
                }
            ),
            None,
        )
        if alias is None:
            return {"programs": [], "total": 0}
    name = normalize(program or "")
    city_key = normalize(city or "")
    degree_key = normalize(degree or "")
    rows = [
        row
        for row in read_other_level_rules()
        if (alias is None or row["university"] == alias["university"])
        and (not program_code or row["program_code"] == program_code)
        and (not name or name in normalize(row.get("program") or ""))
        and (not city_key or city_key == normalize(row.get("city") or ""))
        and (not degree_key or degree_key in normalize(row.get("degree") or ""))
    ]
    return {"programs": rows[offset : offset + limit], "total": len(rows)}


def score_citation(rule, page, section):
    return {
        "university": rule["university"],
        "document": rule["document"],
        "page": page,
        "section": section,
        "source": f"{rule['source']}#page={page}",
    }


def _achievement_points(university, achievements, year, funding):
    aliases = {
        "гто": "gto",
        "знак гто": "gto",
        "значок гто": "gto",
        "золотой знак гто": "gto",
        "золотой значок гто": "gto",
        "аттестат с отличием": "honors_document",
    }
    names = (normalize(code) for code in achievements or ())
    codes = list(dict.fromkeys(aliases.get(name, name) for name in names))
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
        return rule, unconfirmed, [], None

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
    achievement_score = min(
        rule["cap"], sum(item["points"] for item in best_by_group.values())
    )
    return rule, [], breakdown, achievement_score


@server.tool(
    structured_output=True,
    description=(
        "Сложить баллы предметов ЕГЭ для программы и общие индивидуальные "
        "достижения. Передавайте коды только для достижений, условия которых "
        "подтверждены. Для БВИ и замены на 100 баллов передайте "
        "конкурс и сведения об олимпиаде. Неизвестные квоты не рассчитываются."
    ),
)
@log_mcp_call
def calc_score(
    university: str,
    ege_scores: dict[str, int],
    achievements: list[str] | None = None,
    year: int = 2026,
    funding: Literal["budget", "paid"] = "budget",
    admission_basis: Literal["exams", "bvi", "score_100"] = "exams",
    program_code: str | None = None,
    program: str | None = None,
    olympiad: dict | None = None,
    replacement_subject: str | None = None,
    achievements_independent: bool = False,
    quota: Literal["general", "special", "separate", "target"] = "general",
    quota_basis: str | None = None,
    quota_basis_confirmed: bool | None = None,
    route: Literal["general", "bvi", "quota"] | None = None,
) -> ScoreResult:
    if route == "bvi" and admission_basis == "exams":
        admission_basis = "bvi"
    if route == "bvi" and admission_basis != "bvi":
        raise ValueError("Маршрут БВИ несовместим с выбранным основанием")
    if route == "general" and (quota != "general" or admission_basis == "bvi"):
        raise ValueError("Общий маршрут несовместим с квотой или БВИ")
    route_name = route or (
        "quota"
        if quota != "general"
        else "bvi"
        if admission_basis == "bvi"
        else "general"
    )
    if (not ege_scores and admission_basis != "bvi") or any(
        not 0 <= score <= 100 for score in ege_scores.values()
    ):
        raise ValueError("Укажите баллы ЕГЭ от 0 до 100 для каждого предмета")
    if len({ege_subject_key(subject) for subject in ege_scores}) != len(ege_scores):
        raise ValueError("Укажите каждый предмет ЕГЭ один раз")

    replacement = None
    right_sources = []
    if admission_basis != "exams" or quota != "general" or route_name == "quota":
        route_result: ScoreResult = {
            "status": "route_unconfirmed",
            "message": "основание поступления не подтверждено",
            "university": university,
            "year": year,
            "funding": funding,
            "ege_score": None,
            "achievement_score": None,
            "total_score": None,
            "breakdown": [],
            "cap_citation": None,
            "unconfirmed_achievements": [],
            "right_sources": [],
            "applied_replacement": None,
            "route": route_name,
            "competition": quota,
            "sources": [],
            "caveats": [],
        }
        if route_name == "quota":
            if quota == "general":
                route_result["message"] = "укажите вид квоты"
                return route_result
            quota_result = quota_check(
                university, year, funding, quota, quota_basis, quota_basis_confirmed
            )
            route_result["message"] = "условия квоты для конкурса не подтверждены"
            route_result["quota_checks"] = [quota_result]
            route_result["right_sources"] = quota_result["sources"]
            route_result["sources"] = quota_result["sources"]
            route_result["caveats"] = ["Место и допуск на конкурс не подтверждены"]
            return route_result
        if not program_code or not program or not olympiad:
            return route_result
        if admission_basis == "bvi" and funding != "budget":
            route_result["message"] = "БВИ для платного приёма не подтверждено"
            return route_result
        rights = check_special_rights(
            university=university,
            program_code=program_code,
            program=program,
            ege_scores=ege_scores,
            campaign=year,
            **olympiad,
        )
        right_sources = rights["sources"]
        route_result["right_sources"] = right_sources
        matched = next(
            (
                match
                for match in rights["matches"]
                if match["status"] == "право есть"
                and match["right"] == admission_basis
                and (
                    admission_basis != "score_100"
                    or replacement_subject
                    and ege_subject_key(match["exam_subject"])
                    == ege_subject_key(replacement_subject)
                )
            ),
            None,
        )
        if matched is None:
            route_result["message"] = rights["reason"]
            return route_result
        right_sources = matched["sources"]
        route_result["right_sources"] = right_sources
        route_result["sources"] = right_sources
        route_result["caveats"] = rights["caveats"]
        independent_codes = {
            "gto",
            "honors_document",
            "honors_medal",
            "volunteering_100",
            "military_service",
        }
        if any(normalize(code) not in independent_codes for code in achievements or ()):
            route_result["message"] = (
                "не подтверждено отсутствие повторного учёта диплома"
            )
            return route_result
        if admission_basis == "bvi":
            route_result["status"] = "bvi"
            route_result["message"] = (
                "БВИ подтверждено; конкурсный балл не рассчитывается"
            )
            return route_result
        if achievements and not achievements_independent:
            route_result["message"] = (
                "не подтверждено отсутствие повторного учёта достижения"
            )
            return route_result
        subject = next(
            (
                subject
                for subject in ege_scores
                if ege_subject_key(subject) == ege_subject_key(replacement_subject)
            ),
            None,
        )
        if subject is None:
            route_result["message"] = "предмет замены не найден среди результатов"
            return route_result
        original_score = ege_scores[subject]
        ege_scores = dict(ege_scores, **{subject: 100})
        replacement = {
            "subject": subject,
            "original_score": original_score,
            "score": 100,
        }

    rule, unconfirmed, breakdown, achievement_score = _achievement_points(
        university, achievements, year, funding
    )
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
            "route": route_name,
            "competition": quota,
            "sources": right_sources,
            "caveats": [],
        }

    if replacement:
        breakdown.append(
            {"kind": "replacement", **replacement, "sources": right_sources}
        )
    ege_score = sum(ege_scores.values())
    result: ScoreResult = {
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
        "route": route_name,
        "competition": quota,
        "sources": right_sources
        + [item["citation"] for item in breakdown if "citation" in item]
        + [score_citation(rule, rule["cap_page"], rule["cap_section"])],
        "caveats": rights["caveats"] if admission_basis != "exams" else [],
    }
    if admission_basis != "exams":
        result["right_sources"] = right_sources
        result["applied_replacement"] = replacement
    return result


def competition_matches(rule, funding):
    competition = rule.get("competition")
    if funding is None or competition in (None, "Бюджет и платные места"):
        return True
    return competition == ("Бюджет" if funding == "budget" else "Платные места")


@server.tool(
    structured_output=True,
    description=(
        "Проверить набор предметов, минимальные баллы и ДВИ по правилам 2026 "
        "года для 59 вузов. Передайте название программы, если для кода их "
        "несколько или пороги бюджета и платных мест различаются. Данные "
        "относятся к очной форме головного вуза. Неизвестные условия "
        "возвращаются как не подтверждённые."
    ),
)
@log_mcp_call
def check_eligibility(
    university: str,
    program_code: str,
    scores: dict[str, int],
    program: str | None = None,
    additional_exam_passed: bool | None = None,
    quota: Literal["general", "special", "separate", "target"] = "general",
    funding: Literal["budget", "paid"] = "budget",
    admission_basis: Literal["exams", "bvi", "score_100"] = "exams",
    olympiad: dict | None = None,
    replacement_subject: str | None = None,
    quota_basis: str | None = None,
    quota_basis_confirmed: bool | None = None,
    applicant_group: str | None = None,
) -> EligibilityResult:
    if any(not 0 <= score <= 100 for score in scores.values()):
        raise ValueError("Укажите баллы ЕГЭ от 0 до 100 для каждого предмета")
    score_keys = {ege_subject_key(subject): score for subject, score in scores.items()}
    if len(score_keys) != len(scores):
        raise ValueError("Укажите каждый предмет ЕГЭ один раз")
    if quota != "general":
        basis_check = quota_check(
            university,
            2026,
            funding,
            quota,
            quota_basis,
            quota_basis_confirmed,
            program_code=program_code,
        )
        return {
            "status": "не подтверждено",
            "reason": "условия квоты для конкурса не подтверждены",
            "matched_set": [],
            "matched_sets": [],
            "checks": [basis_check],
            "sources": basis_check["sources"],
        }
    right_sources = []
    caveats = []
    replacement = None
    if admission_basis != "exams":
        result: EligibilityResult = {
            "status": "не подтверждено",
            "reason": "основание поступления не подтверждено",
            "matched_set": [],
            "matched_sets": [],
            "checks": [],
            "sources": [],
            "admission_basis": admission_basis,
        }
        if not olympiad:
            return result
        if olympiad.get("campaign", 2026) != 2026:
            result["reason"] = "правила конкурса для указанной кампании не подтверждены"
            return result
        if admission_basis == "bvi" and funding != "budget":
            result["reason"] = "БВИ для платного приёма не подтверждено"
            return result
        rights = check_special_rights(
            university=university,
            program_code=program_code,
            program=program,
            ege_scores=scores,
            **olympiad,
        )
        result["sources"] = rights["sources"]
        result["checks"] = rights["checks"]
        result["caveats"] = rights["caveats"]
        if "programs" in rights:
            result["programs"] = rights["programs"]
        match = next(
            (
                item
                for item in rights["matches"]
                if item["status"] == "право есть"
                and item["right"] == admission_basis
                and (
                    admission_basis != "score_100"
                    or replacement_subject
                    and ege_subject_key(item["exam_subject"])
                    == ege_subject_key(replacement_subject)
                )
            ),
            None,
        )
        if match is None:
            result["reason"] = rights["reason"]
            return result
        right_sources = match["sources"]
        caveats = rights["caveats"]
        program = match["program"]
        if admission_basis == "bvi":
            result["status"] = "допущен"
            result["reason"] = "подтверждено право БВИ; остальные условия не проверены"
            result["sources"] = right_sources
            result["right_sources"] = right_sources
            return result
        score_keys[ege_subject_key(replacement_subject)] = 100
        replacement = {"subject": replacement_subject, "score": 100}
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
    if applicant_group:
        rules = [
            rule
            for rule in json.loads(SPECIAL_CATEGORIES_PATH.read_bytes())
            if normalize(applicant_group) in normalize(rule["applicant_group"])
        ]
    candidates = [
        rule
        for rule in rules
        if alias
        and rule["university"] == alias["university"]
        and rule["program_code"] == program_code
        and competition_matches(rule, funding)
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
    if selected is None and program:
        variants = {
            rule["program"]: rule
            for rule in rules_by_program
            if normalize(rule["program"]).startswith(normalize(program))
        }
        if len(variants) == 1:
            selected = next(iter(variants.values()))
    if selected is None:
        selected = universal
    same_sets = False
    if selected is None and not program and rules_by_program:
        first = rules_by_program[0]
        if len(names) == 1 or all(
            {
                frozenset(ege_subject_key(subject) for subject in option["subjects"])
                for option in rule["subject_sets"]
            }
            == {
                frozenset(ege_subject_key(subject) for subject in option["subjects"])
                for option in first["subject_sets"]
            }
            and rule["additional_exam"] == first["additional_exam"]
            for rule in rules_by_program[1:]
        ):
            selected = first
            same_sets = len(names) > 1
    if selected is not None and selected["program"]:
        exam_key = (
            selected["additional_exam"]["required"],
            selected["additional_exam"]["name"],
        )
        same_program = [
            rule
            for rule in candidates
            if rule["program"] == selected["program"]
            and (
                rule["additional_exam"]["required"],
                rule["additional_exam"]["name"],
            )
            == exam_key
        ]
        if len(same_program) > 1:
            options = {}
            for rule in same_program:
                for option in rule["subject_sets"]:
                    key = (
                        tuple(option["subjects"]),
                        tuple(sorted((option["minimums"] or {}).items())),
                    )
                    options.setdefault(key, option)
            selected = dict(
                selected,
                subject_sets=list(options.values()),
                sources=[source for rule in same_program for source in rule["sources"]],
            )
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
        if rules_by_program and not program:
            reason = "набор предметов зависит от программы"
        elif not candidates and any(
            alias
            and rule["university"] == alias["university"]
            and rule["program_code"] == program_code
            for rule in rules
        ):
            reason = "правила для выбранного конкурса не подтверждены"
        else:
            reason = "правила не подтверждены"
        result = {
            "status": "не подтверждено",
            "reason": reason,
            "matched_set": [],
            "matched_sets": [],
            "checks": [],
            "sources": sources,
        }
        if names or catalog_names:
            result["programs"] = sorted(names or catalog_names)
        return result

    sources = selected["sources"] + [
        source for source in right_sources if source not in selected["sources"]
    ]
    matching = [
        option
        for option in selected["subject_sets"]
        if {ege_subject_key(subject) for subject in option["subjects"]}
        <= score_keys.keys()
    ]
    checks = []
    option = None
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
        best_weight = None
        best_checks = []
        for candidate_option in matching:
            option_checks = []
            for subject in candidate_option["subjects"]:
                minimum = (candidate_option["minimums"] or {}).get(subject)
                actual = score_keys[ege_subject_key(subject)]
                if minimum is None:
                    status, detail = (
                        "unknown",
                        f"{subject}: минимум не подтверждён, балл {actual}",
                    )
                elif actual < minimum:
                    status, detail = (
                        "fail",
                        f"{subject}: балл {actual}, минимум {minimum}",
                    )
                else:
                    status, detail = (
                        "ok",
                        f"{subject}: балл {actual}, минимум {minimum}",
                    )
                option_checks.append(
                    {
                        "condition": f"минимум: {subject}",
                        "status": status,
                        "detail": detail,
                        "sources": sources,
                    }
                )
            if selected.get("minimum_total") is not None:
                total = sum(
                    score_keys[ege_subject_key(subject)]
                    for subject in candidate_option["subjects"]
                )
                minimum = selected["minimum_total"]
                option_checks.append(
                    {
                        "condition": "минимальная сумма баллов",
                        "status": "ok" if total >= minimum else "fail",
                        "detail": f"сумма баллов {total}, минимум {minimum}",
                        "sources": sources,
                    }
                )
            statuses = {item["status"] for item in option_checks}
            weight = 2 if "fail" in statuses else 1 if "unknown" in statuses else 0
            if best_weight is None or weight < best_weight:
                option, best_weight = candidate_option, weight
                best_checks = option_checks
            if best_weight == 0:
                break
        checks.append(
            {
                "condition": "набор предметов",
                "status": "ok",
                "detail": ", ".join(option["subjects"]),
                "sources": sources,
            }
        )
        checks.extend(best_checks)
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
        "matched_set": option["subjects"] if option else [],
        "matched_sets": [item["subjects"] for item in matching],
        "checks": checks,
        "sources": sources,
    }
    if same_sets:
        result["same_sets_for_all_programs"] = True
    if selected["program"]:
        result["program"] = selected["program"]
    if applicant_group:
        result["applicant_group"] = selected["applicant_group"]
    caveats = list(caveats)
    if selected.get("competition") is None:
        caveats.append(
            "Конкурс не указан в источнике: наличие мест "
            "на выбранном конкурсе требует проверки"
        )
    if caveats:
        result["caveats"] = caveats
    if replacement:
        result["admission_basis"] = admission_basis
        result["right_sources"] = right_sources
        result["applied_replacement"] = replacement
        result["caveats"] = caveats
    return result


def cost_base(entry, campaign):
    prices = [
        (int(year), data["paid"])
        for year, data in entry["admissions"].items()
        if int(year) <= campaign
        and "paid" in data
        and data["paid"]["tuition_rub_per_year"] is not None
    ]
    if not prices:
        return None
    year, admission = max(prices, key=lambda item: item[0])
    return {
        "year": year,
        "amount_rub_per_year": admission["tuition_rub_per_year"],
        "source": admission["source"],
        "granularity": entry["granularity"],
        "basis": "current" if year == campaign else "historical",
    }


@cache
def read_fees():
    return json.loads(FEES_PATH.read_bytes())


def fee_records(university, program_code, program, *, fees=None):
    rows = [
        row
        for row in (read_fees() if fees is None else fees)
        if row["university"] == university and row["program_code"] == program_code
    ]
    if program:
        exact = [
            row
            for row in rows
            if normalize(row.get("program") or "") == normalize(program)
        ]
        if exact:
            return exact
        rows = [
            row
            for row in rows
            if normalize(row.get("program") or "").startswith(normalize(program))
        ]
    return rows


def search_tuition(program, campaign):
    code = program.get("program_code")
    name = program.get("program")
    if code and name:
        fees = [
            fee
            for fee in fee_records(program["university"], code, name)
            if fee["year"] <= campaign
        ]
        if fees:
            year = max(fee["year"] for fee in fees)
            latest = [fee for fee in fees if fee["year"] == year]
            if len({fee["amount_rub_per_year"] for fee in latest}) != 1:
                return None
            fee = latest[0]
            return {
                "year": year,
                "amount_rub_per_year": fee["amount_rub_per_year"],
                "source": fee["source"]["url"],
                "granularity": "program",
                "basis": "current" if year == campaign else "historical",
            }
    return cost_base(program, campaign)


@server.tool(
    structured_output=True,
    description=(
        "Показать стоимость обучения 2026 года по официальному тарифу вуза "
        "и явно отделить историческую цену."
    ),
)
@log_mcp_call
def estimate_cost(
    university: str,
    program_code: str,
    program: str | None = None,
    campaign: int = 2026,
    benefits: list[dict] | None = None,
) -> CostResult:
    result: CostResult = {
        "status": "не подтверждено",
        "reason": "стоимость и скидки не подтверждены",
        "base": None,
        "discounts": [],
        "applied": [],
        "conditional": [],
        "incompatible": [],
        "total": None,
        "caveats": ["скидки и гранты не подтверждены"],
        "sources": [],
    }
    aliases = json.loads(UNIVERSITY_ALIASES_PATH.read_bytes())
    alias = next(
        (
            entry
            for entry in aliases
            if normalize(university)
            in {normalize(name) for name in [entry["university"], *entry["aliases"]]}
        ),
        None,
    )
    if not alias:
        result["reason"] = "вуз не найден в каталоге"
        return result
    fees = [
        fee
        for fee in fee_records(alias["university"], program_code, program)
        if fee["year"] <= campaign
    ]
    if len(fees) > 1 and len({fee["amount_rub_per_year"] for fee in fees}) == 1:
        fees = fees[:1]
    if len(fees) > 1:
        result["reason"] = "тариф зависит от факультета: уточните программу"
        result["options"] = [
            {
                "section": fee["source"].get("section"),
                "amount_rub_per_year": fee["amount_rub_per_year"],
                "source": fee["source"]["url"],
            }
            for fee in fees
        ]
        return result
    matching = [
        entry
        for entry in read_catalog()
        if entry["university"] == alias["university"]
        and entry.get("program_code") == program_code
        and (program is None or entry["program"] == program)
    ]
    entry = matching[0] if len(matching) == 1 else None
    fee_source = None
    if fees:
        fee = fees[0]
        base = {
            "year": fee["year"],
            "amount_rub_per_year": fee["amount_rub_per_year"],
            "source": fee["source"]["url"],
            "granularity": "program",
            "basis": "current" if fee["year"] == campaign else "historical",
        }
        fee_source = {"document": fee["source"]["url"], **fee["source"]}
    else:
        unconfirmed = [
            row
            for row in read_fees_unconfirmed()
            if row["university"] == alias["university"]
            and row["program_code"] == program_code
            and row["year"] == campaign
            and (
                program is None
                or normalize(row["program"]).startswith(normalize(program))
            )
        ]
        if unconfirmed:
            fee = unconfirmed[0]
            base = {
                "year": fee["year"],
                "amount_rub": fee["amount_rub_per_year"],
                "period": fee.get("period"),
                "source": fee["source"]["url"],
                "granularity": "program",
                "basis": "current",
                "period_confirmed": False,
            }
            fee_source = {"document": fee["source"]["url"], **fee["source"]}
            result["reason"] = "тариф 2026 года найден, период действия не подтверждён"
            result["caveats"].append("период действия тарифа не подтверждён")
        else:
            base = cost_base(entry, campaign) if entry else None
            if base is None and any(
                row["university"] == alias["university"] for row in read_fees()
            ):
                result["reason"] = "тариф 2026 года для программы не подтверждён"
    program_name = program or (entry["program"] if entry else None)
    rules = json.loads(COST_RULES_PATH.read_bytes())
    eligible = []
    requested_rules = []
    for benefit in benefits or []:
        rule = next(
            (
                item
                for item in rules
                if item["code"] == benefit.get("code")
                and item["university"] == alias["university"]
                and item["campaign"] == campaign
                and item["program_code"] == program_code
                and item["program"] in (None, program_name)
            ),
            None,
        )
        if rule is None:
            result["conditional"].append(
                {"code": benefit.get("code"), "reason": "льгота не подтверждена"}
            )
        else:
            requested_rules.append(rule)
            result["sources"].append(rule["source"])
            if (
                benefit.get("conditions_confirmed") is True
                and all(
                    rule.get(field)
                    for field in (
                        "conditions",
                        "period",
                        "continuation",
                        "compatibility",
                        "source",
                    )
                )
                and all(
                    rule["source"].get(field) for field in ("document", "page", "quote")
                )
            ):
                eligible.append(rule)
            else:
                result["conditional"].append(
                    {
                        **rule,
                        "reason": "условия получения или продления не подтверждены",
                    }
                )
    for index, rule in enumerate(requested_rules):
        for other in requested_rules[index + 1 :]:
            if other["code"] in rule.get("compatibility", {}).get(
                "incompatible", []
            ) or rule["code"] in other.get("compatibility", {}).get("incompatible", []):
                for item in (rule, other):
                    if item not in result["incompatible"]:
                        result["incompatible"].append(item)
    if result["incompatible"]:
        result["reason"] = "льготы несовместимы"
    if base:
        result["base"] = base
        result["sources"].append(fee_source or {"url": base["source"]})
        if base.get("period_confirmed") is False:
            result["reason"] = "период действия тарифа не подтверждён"
            result["caveats"].append("нельзя считать сумму за год или семестр")
        elif base["year"] == campaign and not result["incompatible"]:
            result["total"] = base["amount_rub_per_year"]
            if benefits:
                result["reason"] = "скидки и гранты не подтверждены"
            else:
                result["status"] = "ok"
                result["reason"] = "стоимость подтверждена по тарифу 2026 года"
                result["caveats"] = []
            if len(eligible) == 1:
                rule = eligible[0]
                amount = rule["amount"]
                if amount["unit"] == "rub":
                    reduction = amount["value"]
                elif (
                    amount["unit"] == "percent"
                    and result["total"] * amount["value"] % 100 == 0
                ):
                    reduction = result["total"] * amount["value"] // 100
                else:
                    reduction = None
                if isinstance(reduction, int) and 0 <= reduction <= result["total"]:
                    result["total"] -= reduction
                    result["applied"].append({**rule, "amount_rub": reduction})
                    result["reason"] = "стоимость рассчитана по подтверждённой льготе"
                    if not result["conditional"]:
                        result["status"] = "ok"
                        result["caveats"] = []
                else:
                    result["total"] = None
                    result["reason"] = "размер льготы или округление не подтверждены"
            elif len(eligible) > 1:
                result["total"] = None
                result["reason"] = "порядок совместного расчёта льгот не подтверждён"
        elif base["year"] != campaign and not result["incompatible"]:
            result["reason"] = "текущая стоимость и скидки не подтверждены"
            result["caveats"].append("цена относится к прошлой кампании")
    return result


def passing_score_rows(university, candidate, campaign):
    key = candidate.get("program_code") or candidate["direction"]
    rows = passing_scores_index().get((university, key), [])
    competition = (
        "Платные места"
        if candidate["funding"] == "paid"
        else "Основные места в рамках КЦП"
    )
    rows = [
        row
        for row in rows
        if row["competition"] == competition and row["year"] == campaign
    ]
    group = candidate.get("competition_group_id")
    if group:
        return [row for row in rows if row["competition_group_id"] == group]
    program = candidate.get("program")
    if program:
        return [
            row
            for row in rows
            if row.get("profile") and normalize(row["profile"]) == normalize(program)
        ]
    return rows


def apply_passing_score(result, university, candidate, score, campaign):
    rows = passing_score_rows(university, candidate, campaign)
    if not rows:
        result["reason"] = "проходной балл 2026 не опубликован"
        return
    scores = sorted({row["passing_score"] for row in rows})
    result["passing_options"] = [
        {
            "passing_score": row["passing_score"],
            "profile": row.get("profile"),
            "competition": row["competition"],
            "source": row["source"],
        }
        for row in rows
    ]
    if len(scores) > 1:
        result["reason"] = "несколько конкурсных групп с разными проходными баллами"
        return
    row = rows[0]
    achievements = candidate.get("achievements")
    if achievements:
        if not isinstance(achievements, list) or not all(
            isinstance(code, str) for code in achievements
        ):
            raise ValueError("Ожидается список кодов индивидуальных достижений")
        rule, unknown, breakdown, points = _achievement_points(
            university, achievements, campaign, candidate["funding"]
        )
        if points is None:
            result["reason"] = "коэффициент ИД не подтверждён"
            result["unconfirmed_achievements"] = unknown
            return
        result.update(
            exam_score=score,
            achievement_score=points,
            achievement_breakdown=breakdown,
            cap_citation=score_citation(rule, rule["cap_page"], rule["cap_section"]),
        )
        score += points
        result["score"] = score
    delta = score - row["passing_score"]
    caveats = [
        "Проходной балл 2026 относится к конкурсной группе и не гарантирует зачисление",
        "Состав испытаний проверяется по правилам приёма отдельно",
    ]
    if not candidate.get("program"):
        caveats.append("Программа не определена: балл относится к направлению")
    result.update(
        status="ok",
        category="надёжные"
        if delta >= 5
        else "амбициозные"
        if delta <= -5
        else "средние",
        reason="сравнение с проходным баллом 2026",
        basis="passing_score_2026",
        passing_score=row["passing_score"],
        passing_year=campaign,
        passing_competition=row["competition"],
        passing_source=row["source"],
        source=row["source"],
        year=campaign,
        delta=delta,
        caveats=caveats,
    )


@server.tool(
    structured_output=True,
    description=(
        "Сравнить подтверждённый показатель с историческим средним баллом или "
        "проходным баллом 2026. При наличии achievements в кандидате передайте "
        "score без ИД: они учитываются только для проходного балла. "
        "comparison_confirmed передают только после проверки "
        "одинакового конкурса, группы, состава испытаний, шкалы и финансирования."
    ),
)
@log_mcp_call
def rank_chances(
    score: float | None,
    score_basis: Literal["ege_per_subject", "entrance_exam_sum"] | None,
    candidates: list[dict],
    campaign: int = 2026,
) -> ChancesResult:
    aliases = json.loads(UNIVERSITY_ALIASES_PATH.read_bytes())
    catalog = read_catalog()
    results = []
    for candidate in candidates:
        result = {
            "status": "no_category",
            "university": candidate["university"],
            "direction": candidate["direction"],
            "program_code": candidate.get("program_code"),
            "program": candidate.get("program"),
            "funding": candidate["funding"],
            "score": score,
            "score_basis": score_basis,
            "average_score": None,
            "year": None,
            "delta": None,
            "category": None,
            "basis": None,
            "passing_score": None,
            "passing_year": None,
            "passing_competition": None,
            "passing_options": [],
            "reason": "сопоставимость не подтверждена",
            "caveats": [],
        }
        name = normalize(candidate["university"])
        alias = next(
            (
                entry
                for entry in aliases
                if name
                in {
                    normalize(label)
                    for label in [entry["university"], *entry["aliases"]]
                }
            ),
            None,
        )
        matches = [
            entry
            for entry in catalog
            if alias
            and entry["university"] == alias["university"]
            and entry["direction"] == candidate["direction"]
            and entry["program"] == candidate.get("program")
        ]
        if (
            candidate.get("admission_basis") == "bvi"
            or candidate.get("route") == "bvi"
            or candidate.get("status") == "bvi"
        ):
            result["status"] = "bvi"
            result["reason"] = "БВИ не ранжируется по статистике"
        elif score is None:
            result["reason"] = "конкурсный балл не указан"
        elif candidate.get("admission_status") != "допущен":
            result["reason"] = "допуск не подтверждён"
        elif candidate.get("comparison_confirmed") is not True:
            result["reason"] = "сопоставимость не подтверждена"
        else:
            matched = matches[0] if len(matches) == 1 else None
            if matched is None:
                result["reason"] = "запись каталога не определена однозначно"
            elif candidate.get("program_code") and candidate[
                "program_code"
            ] != matched.get("program_code"):
                result["reason"] = "код программы не соответствует каталогу"
            elif matched["score_basis"] != score_basis:
                result["reason"] = "шкалы баллов не совпадают"
            else:
                admissions = {
                    year: value
                    for year, value in matched["admissions"].items()
                    if int(year) < campaign
                    and candidate["funding"] in value
                    and value[candidate["funding"]].get("average_score") is not None
                }
                latest = latest_admissions(admissions, candidate["funding"])
                if latest:
                    year, funding_data = next(iter(latest.items()))
                    historical = funding_data[candidate["funding"]]
                    bases = {
                        item.get("score_basis", matched["score_basis"])
                        for item in admissions[year].values()
                    }
                    if len(bases) != 1 or score_basis not in bases:
                        result["reason"] = (
                            "шкалы баллов в наблюдениях за год не совпадают"
                        )
                    elif not historical.get("source"):
                        result["reason"] = "источник среднего балла не подтверждён"
                    else:
                        delta = score - historical["average_score"]
                        threshold = 0.5 if score_basis == "ege_per_subject" else 5
                        caveats = [
                            "Сопоставимость группы и состава испытаний "
                            "подтверждена вызывающей стороной"
                        ]
                        if matched["granularity"] == "direction_group":
                            caveats.append(
                                "Средний балл относится к укрупнённой группе, "
                                "не к отдельной программе"
                            )
                        result.update(
                            status="ok",
                            program_code=matched.get("program_code"),
                            category="надёжные"
                            if delta >= threshold
                            else "амбициозные"
                            if delta <= -threshold
                            else "средние",
                            reason="сопоставимость подтверждена вызывающей стороной",
                            basis="average_score",
                            year=int(year),
                            average_score=historical["average_score"],
                            delta=delta,
                            source=historical["source"],
                            caveats=caveats,
                        )
                else:
                    result["reason"] = "исторических данных по финансированию нет"
            if result["status"] != "ok" and score_basis == "entrance_exam_sum":
                apply_passing_score(
                    result,
                    alias["university"] if alias else candidate["university"],
                    candidate,
                    score,
                    campaign,
                )
        results.append(result)
    order = {"надёжные": 0, "средние": 1, "амбициозные": 2, None: 3}
    results.sort(
        key=lambda result: (
            order[result["category"]],
            -result["delta"] if result["delta"] is not None else 0,
        )
    )
    return {"results": results, "message": "ориентир по статистике, не гарантия"}


def olympiad_catalog_result(
    result,
    alias,
    university,
    program_code,
    program,
    kind,
    stage,
    level,
    olympiad,
    profile,
    diploma,
    class_year,
    olympiad_year,
    ege_scores,
    campaign,
):
    rows = olympiad_rows(alias["university"], program_code, program)
    if not rows:
        if university:
            result["universities_without_data"] = [university]
        return result
    names = sorted({row["program"] for row in rows if row.get("program")})
    if program_code and not program and len(names) > 1:
        result["reason"] = "набор зависит от программы"
        result["programs"] = names
        return result
    if not kind or not (profile or "").strip() or not diploma:
        result["reason"] = "укажите вид, профиль и результат олимпиады"
        return result
    if kind == "list" and (not olympiad or not level):
        result["reason"] = "название или уровень олимпиады не указан"
        return result
    mentioned = [
        row for row in rows if olympiad_mention(row["condition"], kind, olympiad)
    ]
    if not mentioned:
        result["reason"] = "олимпиада не упомянута в правилах программы"
        return result
    scores = {
        ege_subject_key(subject): score for subject, score in (ege_scores or {}).items()
    }
    for row in mentioned:
        text = normalize(row["condition"])
        if not condition_diploma(row["condition"]).get(diploma):
            continue
        if kind == "list":
            levels = condition_levels(row["condition"])
            if levels is not None and normalize(level) not in {
                "i" * value for value in levels
            }:
                continue
        if not olympiad_profile_matches(text, profile):
            continue
        classes = condition_classes(row["condition"])
        if classes and class_year is not None and class_year not in classes:
            continue
        if olympiad_year is not None and olympiad_year > campaign:
            continue
        checks = []
        status = "не проверено" if classes and class_year is None else "ok"
        checks.append(
            {
                "condition": "класс",
                "status": status,
                "detail": str(class_year)
                if class_year is not None
                else "класс не указан",
            }
        )
        if kind == "list" and condition_levels(row["condition"]) is None:
            checks.append(
                {
                    "condition": "уровень олимпиады",
                    "status": "не проверено",
                    "detail": "уровень в условии не указан",
                }
            )
        subject = olympiad_exam_subject(row)
        minimum = olympiad_minimum(row)
        if minimum is None:
            requires = any(
                marker in text for marker in ("требуется", "минимум", "не ниже")
            )
            checks.append(
                {
                    "condition": "минимум ЕГЭ",
                    "status": "не проверено" if requires else "информационно",
                    "detail": "минимум в условии не подтверждён",
                }
            )
            caveat = "минимум ЕГЭ по условию не подтверждён"
            if caveat not in result["caveats"]:
                result["caveats"].append(caveat)
        else:
            actual = scores.get(ege_subject_key(subject)) if subject else None
            checks.append(
                {
                    "condition": "минимум ЕГЭ",
                    "status": "не проверено"
                    if actual is None
                    else "ok"
                    if actual >= minimum
                    else "не выполнено",
                    "detail": f"{subject}: минимум {minimum}"
                    + ("" if actual is None else f", балл {actual}"),
                }
            )
        if row.get("fallback"):
            checks.append(
                {
                    "condition": "если право не используется",
                    "status": "информационно",
                    "detail": row["fallback"],
                }
            )
        state = (
            "права нет"
            if any(item["status"] == "не выполнено" for item in checks)
            else "не подтверждено"
            if any(item["status"] == "не проверено" for item in checks)
            else "право есть"
        )
        right = olympiad_right_value(row["right"])
        match = {
            "university": row["university"],
            "program_code": row["program_code"],
            "program": row.get("program"),
            "right": right,
            "right_text": row["right"],
            "exam_subject": subject,
            "campaign": campaign,
            "olympiad_year": olympiad_year,
            "status": state,
            "checks": checks,
            "sources": row["sources"],
        }
        result["matches"].append(match)
        for source in row["sources"]:
            if source not in result["sources"]:
                result["sources"].append(source)
    for state in ("право есть", "не подтверждено", "права нет"):
        match = next(
            (item for item in result["matches"] if item["status"] == state), None
        )
        if match:
            result["status"] = state
            result["right"] = match["right"]
            result["checks"] = match["checks"]
            result["reason"] = state
            return result
    if all("перечень" in normalize(row["condition"]) for row in mentioned):
        result["status"] = "права нет"
        result["reason"] = "условие для указанных олимпиад отсутствует"
    else:
        result["reason"] = "соответствие олимпиады не подтверждено"
    return result


@server.tool(
    structured_output=True,
    description=(
        "Проверить олимпиадные права и квоты по правилам приёма 2026. "
        "Квоту и олимпиаду проверяйте отдельными запросами."
    ),
)
@log_mcp_call
def check_special_rights(
    university: str | None = None,
    program_code: str | None = None,
    program: str | None = None,
    olympiad: str | None = None,
    kind: str | None = None,
    stage: str | None = None,
    level: str | None = None,
    profile: str | None = None,
    diploma: str | None = None,
    class_year: int | None = None,
    olympiad_year: int | None = None,
    ege_scores: dict[str, int] | None = None,
    campaign: int = 2026,
    quota: Literal["special", "separate", "target"] | None = None,
    quota_basis: str | None = None,
    quota_basis_confirmed: bool | None = None,
    funding: Literal["budget", "paid"] = "budget",
) -> SpecialRightsResult:
    if kind not in (None, "vseros", "list"):
        raise ValueError("Укажите вид олимпиады vseros или list")
    if stage is not None and kind != "vseros":
        raise ValueError("Этап указывается только для ВсОШ")
    if level is not None and (kind != "list" or level not in ("I", "II", "III")):
        raise ValueError(
            "Уровень I, II или III указывается только для перечневой олимпиады"
        )
    if diploma is not None and diploma not in ("winner", "prize"):
        raise ValueError("Укажите победителя или призёра")
    if class_year is not None and class_year not in (8, 9, 10, 11):
        raise ValueError("Укажите класс от 8 до 11")
    if any(not 0 <= score <= 100 for score in (ege_scores or {}).values()):
        raise ValueError("Укажите баллы ЕГЭ от 0 до 100")

    result: SpecialRightsResult = {
        "status": "не подтверждено",
        "right": None,
        "reason": "правила не подтверждены",
        "matches": [],
        "checks": [],
        "sources": [],
        "universities_without_data": [],
        "caveats": [],
    }
    aliases = json.loads(UNIVERSITY_ALIASES_PATH.read_bytes())
    alias = next(
        (
            entry
            for entry in aliases
            if university
            and normalize(university)
            in {normalize(name) for name in [entry["university"], *entry["aliases"]]}
        ),
        None,
    )
    if quota is not None:
        if kind or stage or level or olympiad or profile or diploma:
            raise ValueError(
                "Квоту и олимпиадное право проверяйте отдельными запросами"
            )
        if not university:
            result["reason"] = "укажите вуз для проверки квоты"
            return result
        check = quota_check(
            university,
            campaign,
            funding,
            quota,
            quota_basis,
            quota_basis_confirmed,
            program_code=program_code,
        )
        places = quota_places_records(
            alias["university"] if alias else "",
            program_code,
            program,
            quota,
            campaign,
        )
        seat_check = quota_seat_check(places, quota)
        result["checks"] = [
            check,
            seat_check,
            {
                "condition": "место и допуск на конкурс",
                "status": "unknown",
                "detail": "Наличие места и допуск на конкретный конкурс не проверены",
                "sources": [],
            },
        ]
        result["sources"] = check["sources"]
        result["caveats"] = ["Место и допуск на конкурс не подтверждены"]
        if "condition_text" in check:
            result["checks"].append(
                {
                    "condition": "условия квоты",
                    "status": "информационно",
                    "detail": check["condition_text"],
                    "sources": check["sources"],
                }
            )
        if seat_check["sources"]:
            for source in seat_check["sources"]:
                if source not in result["sources"]:
                    result["sources"].append(source)
        if check["status"] == "ok" and "exam_condition" in check:
            result["checks"].append(
                {
                    "condition": "вступительные испытания",
                    "status": "информационно",
                    "detail": check["exam_condition"],
                    "sources": check["sources"],
                }
            )
        if check["status"] == "ok":
            result["status"] = "право есть"
            result["right"] = quota
            result["reason"] = "основание квоты подтверждено вызывающей стороной"
            seats = sum(row["seats"] for row in places if row.get("seats") is not None)
            result["matches"] = [
                {
                    "university": university,
                    "program_code": program_code,
                    "program": program,
                    "right": quota,
                    "basis": quota_basis,
                    "basis_confirmed": True,
                    "seats": seats if places else None,
                    "contest_admission": "не подтверждено",
                }
            ]
        else:
            result["reason"] = check["detail"]
        return result
    if university and (
        alias
        and alias["short"] == "РАНХиГС"
        or normalize(university) == normalize("Президентская академия")
    ):
        result["reason"] = (
            "перечень установлен отдельным актом, документа нет в корпусе"
        )
        result["universities_without_data"] = [university]
        return result
    rules = [
        rule
        for rule in json.loads(OLYMPIAD_RIGHTS_PATH.read_bytes())
        if rule["campaign"] == campaign
        and (not university or alias and rule["university"] == alias["university"])
        and (not program_code or rule["program_code"] == program_code)
        and (
            not program
            or normalize(program)
            in {
                normalize(name)
                for name in [rule["program"], *rule.get("program_aliases", [])]
            }
        )
    ]
    if not rules:
        catalog = (
            olympiad_rows(alias["university"], program_code, program) if alias else []
        )
        if not catalog:
            if university:
                result["universities_without_data"] = [university]
            return result
    names = sorted({rule["program"] for rule in rules if rule["program"]})
    if program_code and not program and len(names) > 1:
        result["reason"] = "набор зависит от программы"
        result["programs"] = names
        return result
    if not kind or not (profile or "").strip() or not diploma:
        result["reason"] = "укажите вид, профиль и результат олимпиады"
        return result
    if kind == "vseros" and stage == "региональный":
        result["status"] = "права нет"
        result["reason"] = "для права требуется заключительный этап ВсОШ"
        result["sources"] = [source for rule in rules for source in rule["sources"]]
        return result
    if kind == "vseros" and stage != "заключительный":
        result["reason"] = "этап олимпиады не подтверждён"
        return result
    if kind == "list" and (not olympiad or not level):
        result["reason"] = "название или уровень олимпиады не указан"
        return result
    if (
        rules
        and kind == "list"
        and all(rule["coverage"] == "full" for rule in rules)
        and not any(
            option["kind"] == "list"
            and normalize(option["profile"]) == normalize(profile)
            and option["level"] == level
            for rule in rules
            for option in rule["options"]
        )
    ):
        result["status"] = "права нет"
        result["reason"] = "профиль или уровень не предусмотрен для программы"
        result["sources"] = [source for rule in rules for source in rule["sources"]]
        for rule in rules:
            program_sources = [
                source
                for option in rule["options"]
                for source in option.get("sources", [])
                if source["section"] == "Приложение 9"
            ]
            if program_sources:
                result["sources"].append(
                    max(program_sources, key=lambda source: len(source["quote"]))
                )
        return result
    if kind == "list" and olympiad_year == campaign:
        rows = (
            [field.strip() for field in line.split("|")]
            for line in OLYMPIAD_LIST_PATH.read_text(encoding="utf-8").splitlines()
        )
        if not any(
            len(row) == 6
            and row[0].isdigit()
            and olympiad_key(row[1]) == olympiad_key(olympiad)
            and normalize(row[3]) == normalize(profile)
            and row[5] == level
            for row in rows
        ):
            result["reason"] = "уровень олимпиады не подтверждён перечнем № 521"
            return result
    if olympiad_year is not None and olympiad_year > campaign:
        result["status"] = "права нет"
        result["reason"] = "год олимпиады позже кампании"
        return result
    if not rules:
        return olympiad_catalog_result(
            result,
            alias,
            university,
            program_code,
            program,
            kind,
            stage,
            level,
            olympiad,
            profile,
            diploma,
            class_year,
            olympiad_year,
            ege_scores,
            campaign,
        )

    scores = {
        ege_subject_key(subject): score for subject, score in (ege_scores or {}).items()
    }
    for rule in rules:
        for option in rule["options"]:
            if (
                option["kind"] != kind
                or normalize(option["profile"]) != normalize(profile)
                or diploma not in option["diploma"]
                or kind == "list"
                and olympiad_key(option["olympiad"]) != olympiad_key(olympiad)
                or kind == "list"
                and option["level"] != level
                and (olympiad_year == campaign or rule["short"] != "НИУ МЭИ")
            ):
                continue
            conditions = option.get("conditions", rule["conditions"])
            checks = []
            if conditions["class_min"] is not None:
                status = (
                    "не проверено"
                    if class_year is None
                    else "ok"
                    if class_year >= conditions["class_min"]
                    else "не выполнено"
                )
                checks.append(
                    {"condition": "класс", "status": status, "detail": str(class_year)}
                )
            years = conditions["valid_years"]
            if years is not None:
                status = (
                    "не проверено"
                    if olympiad_year is None
                    else "ok"
                    if campaign - olympiad_year <= years
                    else "не выполнено"
                )
                checks.append(
                    {
                        "condition": "срок",
                        "status": status,
                        "detail": str(olympiad_year),
                    }
                )
            else:
                checks.append(
                    {
                        "condition": "срок",
                        "status": "не проверено",
                        "detail": "срок не подтверждён",
                    }
                )
            if conditions["min_ege"] is not None:
                values = [
                    scores.get(ege_subject_key(subject))
                    for subject in option["confirmation_subjects"]
                ]
                known = [value for value in values if value is not None]
                status = (
                    "не проверено"
                    if not known
                    or max(known) < conditions["min_ege"]
                    and len(known) < len(values)
                    else "ok"
                    if max(known) >= conditions["min_ege"]
                    else "не выполнено"
                )
                checks.append(
                    {
                        "condition": "минимум ЕГЭ",
                        "status": status,
                        "detail": str(conditions["min_ege"]),
                    }
                )
            if kind == "list" and olympiad_year == campaign:
                checks.append(
                    {
                        "condition": "уровень олимпиады",
                        "status": "ok",
                        "detail": "совпадает с перечнем № 521 за 2026/27",
                    }
                )
            elif kind == "list" and olympiad_year is not None:
                checks.append(
                    {
                        "condition": "уровень олимпиады",
                        "status": "информационно",
                        "detail": f"перечень № 521 относится к 2026/27; "
                        f"уровень диплома {olympiad_year} не подтверждён",
                    }
                )
                caveat = (
                    "исторический уровень не подтверждён: "
                    "в корпусе только перечень 2026/27"
                )
                if caveat not in result["caveats"]:
                    result["caveats"].append(caveat)
            state = (
                "права нет"
                if any(item["status"] == "не выполнено" for item in checks)
                else "не подтверждено"
                if any(item["status"] == "не проверено" for item in checks)
                else "право есть"
            )
            sources = rule["sources"] + option.get("sources", [])
            result["matches"].append(
                {
                    "university": rule["university"],
                    "program_code": rule["program_code"],
                    "program": rule["program"],
                    "right": option["right"],
                    "exam_subject": option["exam_subject"],
                    "campaign": campaign,
                    "olympiad_year": olympiad_year,
                    "status": state,
                    "checks": checks,
                    "coverage": rule["coverage"],
                    "sources": sources,
                }
            )
            for source in sources:
                if source not in result["sources"]:
                    result["sources"].append(source)
    for state in ("право есть", "не подтверждено", "права нет"):
        match = next(
            (item for item in result["matches"] if item["status"] == state), None
        )
        if match:
            result["status"] = state
            result["right"] = match["right"]
            result["checks"] = match["checks"]
            result["reason"] = (
                "год олимпиады не указан"
                if olympiad_year is None
                and any(item["condition"] == "срок" for item in match["checks"])
                else state
            )
            return result
    if all(rule["coverage"] == "full" for rule in rules):
        result["status"] = "права нет"
        result["reason"] = "правило для указанных условий отсутствует"
    else:
        result["reason"] = "соответствие олимпиады не подтверждено"
    return result


if __name__ == "__main__":
    server.run(transport="stdio")
