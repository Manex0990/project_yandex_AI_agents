import json
from functools import cache
from pathlib import Path
from typing import Literal, TypedDict

from mcp.server.mcpserver import MCPServer

CATALOG_PATH = Path(__file__).resolve().parents[1] / "data/catalog/programs.json"
server = MCPServer("Каталог программ")

EGE_ALIASES = {
    "информатика и икт": "информатика",
    "математика": "математика (профильная)",
    "профильная математика": "математика (профильная)",
}


class ProgramSearchResult(TypedDict):
    programs: list[dict]
    total: int


@cache
def read_catalog():
    return json.loads(CATALOG_PATH.read_bytes())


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


if __name__ == "__main__":
    server.run(transport="stdio")
