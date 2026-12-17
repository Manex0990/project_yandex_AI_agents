import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "data/catalog"
CHUNKS = ROOT / "data/corpus/chunks"
REPORT = ROOT / "docs/coverage_report.md"


def build_report():
    programs = json.loads((CATALOG / "programs.json").read_bytes())
    scores = json.loads((CATALOG / "passing_scores.json").read_bytes())
    aliases = json.loads((CATALOG / "university_aliases.json").read_bytes())
    universities = {program["university"] for program in programs}
    if not isinstance(aliases, list) or any(
        not isinstance(entry, dict)
        or not isinstance(entry.get("university"), str)
        or not isinstance(entry.get("short"), str)
        or not isinstance(entry.get("aliases"), list)
        or "chunk" not in entry
        or not (entry["chunk"] is None or isinstance(entry["chunk"], str))
        for entry in aliases
    ):
        raise ValueError(
            "У каждой записи должны быть вуз, краткое имя, псевдонимы и chunk"
        )
    names = [entry["university"] for entry in aliases]
    chunks = [entry["chunk"] for entry in aliases if entry["chunk"] is not None]
    files = {path.stem for path in CHUNKS.glob("*.json")} - {"Минобрнауки"}

    if len(names) != len(set(names)) or set(names) != universities:
        raise ValueError(
            "Псевдонимы должны содержать каждый вуз каталога ровно один раз"
        )
    if len(chunks) != len(set(chunks)) or set(chunks) != files:
        raise ValueError(
            "Файлы чанков должны быть сопоставлены вузам ровно по одному разу"
        )
    if any(
        not entry["short"]
        or entry["short"] not in entry["aliases"]
        or not all(isinstance(alias, str) and alias for alias in entry["aliases"])
        for entry in aliases
    ):
        raise ValueError("У каждого вуза нужны краткое название и список псевдонимов")
    if len({entry["short"] for entry in aliases}) != len(aliases):
        raise ValueError("Краткие названия вузов должны быть уникальны")

    counts = Counter(program["university"] for program in programs)
    directions = defaultdict(set)
    for score in scores:
        directions[score["university"]].add((score["program_code"], score["direction"]))
    if set(directions) != universities:
        raise ValueError("Вузы проходных баллов не совпадают с вузами каталога")

    rows = []
    missing = []
    total_chunks = 0
    for entry in sorted(aliases, key=lambda item: item["university"]):
        name = entry["university"]
        chunk_name = entry["chunk"]
        count = 0
        last_page = "—"
        status = "правил нет"
        if chunk_name is not None:
            data = json.loads((CHUNKS / f"{chunk_name}.json").read_bytes())
            if not data or {chunk["university"] for chunk in data} != {chunk_name}:
                raise ValueError(
                    f"Файл «{chunk_name}.json» пуст или содержит другой вуз"
                )
            count = len(data)
            total_chunks += count
            last_page = max(chunk["page_end"] for chunk in data)
            status = "правила в корпусе"
        else:
            missing.append(entry["short"])
        rows.append(
            f"| {name} | {entry['short']} | {counts[name]} | "
            f"{len(directions[name])} | {count} | {last_page} | {status} |"
        )

    summary = (
        f"Вузов: {len(universities)}; записей каталога: {len(programs)}; "
        f"вузов с файлами чанков: {len(chunks)}; без файлов: {len(missing)}; "
        f"чанков вузов: {total_chunks}."
    )
    report = [
        "# Наличие документов вузов в корпусе",
        "",
        summary,
        "",
        "Наличие документа не является проверкой содержания правил.",
        "",
        "| Вуз | Краткое название | Записей каталога | Направлений | "
        "Чанков | Максимальная страница | Статус |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- |",
        *rows,
        "",
        "## Вузы без файлов чанков",
        "",
        *(f"- {name}" for name in missing),
        "",
        "## Методика",
        "",
        "Вузы и число записей взяты из programs.json. Направления подсчитаны "
        "по уникальной комбинации вуза, кода и названия направления в "
        "passing_scores.json за все доступные годы и конкурсные группы.",
        "Файлы чанков сопоставлены по university_aliases.json. Количество чанков "
        "и максимальная страница взяты из файлов вузов в data/corpus/chunks. "
        "Файл Минобрнауки и текстовые выгрузки в этот подсчёт не входят.",
        "Статус «правил нет» означает отсутствие JSON-файла чанков. "
        "При этом текстовая выгрузка документа может присутствовать в корпусе. "
        "Статус не подтверждает правила конкретного направления или кампании.",
        "",
    ]
    return summary, "\n".join(report)


if __name__ == "__main__":
    try:
        summary, report = build_report()
    except ValueError as error:
        raise SystemExit(str(error)) from error
    REPORT.write_text(report, encoding="utf-8", newline="\n")
    print(summary)
