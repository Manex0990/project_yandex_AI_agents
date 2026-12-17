import json
import re
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/corpus/raw"
CATALOG = ROOT / "data/catalog"
OUTPUT = CATALOG / "extracted"
REPORT = ROOT / "docs/table_extraction_report.md"
PILOTS = ("НИУ МЭИ", "РГПУ имени Герцена", "СПбПУ")
CODE = re.compile(r"(?<!\d)\d{2}\.\d{2}\.\d{2}(?!\d)")
EXAM = re.compile(
    r"русск\w*\s+язык|математик\w*|информатик\w*|физик\w*|хими\w*|"
    r"биологи\w*|истори\w*|обществознан\w*|литератур\w*|"
    r"географи\w*|иностранн\w*\s+язык|вступительн\w*\s+испытан\w*",
    re.IGNORECASE,
)
SCORE = re.compile(r"(?:-|–|—)\s*\d{2,3}\b")


def extract_rows(alias):
    short = alias["short"]
    path = RAW / f"{alias['chunk']} — Правила приёма 2026.pdf"
    reader = PdfReader(path)
    rows = []
    candidate_pages = []
    empty_pages = []
    code_lines = 0
    for page_number, page in enumerate(reader.pages, 1):
        text = page.extract_text(extraction_mode="layout") or ""
        if not text.strip():
            empty_pages.append(page_number)
            continue
        folded = text.casefold()
        if not (
            "математика" in folded
            and "русский язык" in folded
            and ("направлен" in folded or "специальност" in folded)
        ):
            continue
        candidate_pages.append(page_number)
        lines = text.splitlines()
        matches = [(index, CODE.search(line)) for index, line in enumerate(lines)]
        matches = [(index, match) for index, match in matches if match]
        code_lines += len(matches)
        for position, (index, match) in enumerate(matches):
            previous = matches[position - 1][0] + 1 if position else 0
            following = (
                matches[position + 1][0] if position + 1 < len(matches) else len(lines)
            )
            window = lines[max(previous, index - 3) : min(following, index + 10)]
            exams = [line for line in window if EXAM.search(line)]
            if not exams:
                continue
            minimums = [line for line in exams if SCORE.search(line)]
            rows.append(
                {
                    "university": alias["university"],
                    "short": short,
                    "document": path.relative_to(ROOT).as_posix(),
                    "page": page_number,
                    "code": match.group(),
                    "direction_raw": lines[index][match.end() :],
                    "profile_raw": None,
                    "exams_raw": "\n".join(exams),
                    "min_scores_raw": "\n".join(minimums) if minimums else None,
                    "parser": (
                        "code_at_line_start"
                        if match.start() == 0
                        else "code_inside_line"
                    ),
                }
            )
    rows.sort(key=lambda row: (row["page"], row["code"]))
    return rows, candidate_pages, empty_pages, code_lines


def main():
    aliases = json.loads((CATALOG / "university_aliases.json").read_bytes())
    scores = json.loads((CATALOG / "passing_scores.json").read_bytes())
    OUTPUT.mkdir(parents=True, exist_ok=True)
    inventory = (ROOT / "docs/rule_tables_inventory.md").read_text(encoding="utf-8")
    inventory_summary = next(
        line for line in inventory.splitlines() if line.startswith("PDF правил:")
    )
    no_candidates = (
        inventory.split(
            "## Документы без страниц-кандидатов на таблицы направлений\n", 1
        )[1]
        .split("\n## ", 1)[0]
        .strip()
    )
    report = [
        "# Замер извлечения таблиц",
        "",
        inventory_summary,
        "Поиск строк выполняется по текстовому слою трёх пилотных документов. "
        "Кандидаты ниже считаются по layout, инвентарь использует обычное "
        "извлечение pypdf, поэтому результаты могут различаться.",
        "",
    ]
    for short in PILOTS:
        alias = next(entry for entry in aliases if entry["short"] == short)
        rows, pages, empty, code_lines = extract_rows(alias)
        codes = {row["code"] for row in rows}
        catalog = {
            entry["program_code"]
            for entry in scores
            if entry["university"] == alias["university"]
        }
        matched = codes & catalog
        recall = len(matched) / len(catalog) if catalog else 0
        (OUTPUT / f"{short}.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        print(
            f"{short}: страниц-кандидатов {len(pages)}, строк {len(rows)}, "
            f"кодов {len(codes)}, совпало {len(matched)} из {len(catalog)}, "
            f"recall {recall:.1%}."
        )
        report += [
            f"## {short}",
            "",
            f"- Страницы-кандидаты: {', '.join(map(str, pages)) or 'нет'}.",
            f"- Строк с кодом на страницах-кандидатах: {code_lines}; "
            f"сохранено с фрагментом экзаменов: {len(rows)}.",
            f"- Уникальных кодов: {len(codes)}; совпало с каталогом: "
            f"{len(matched)} из {len(catalog)}; recall: {recall:.1%}.",
            f"- Повторных строк по коду: {len(rows) - len(codes)}.",
            f"- Страницы без текста: {', '.join(map(str, empty)) or 'нет'}.",
            "- Вывод: полуавтомат. Многострочные ячейки и соседние колонки "
            "могут попасть в один фрагмент; минимум не всегда расположен рядом.",
            "",
            "Примеры смешанных строк для ручной проверки:",
            "",
        ]
        examples = [row for row in rows if CODE.search(row["exams_raw"])][:3]
        for row in examples:
            excerpt = next(
                line.strip().replace("|", "\\|")
                for line in row["exams_raw"].splitlines()
                if CODE.search(line)
            )
            report.append(f"- Стр. {row['page']}, {row['code']}: {excerpt}")
        if not examples:
            report.append("- По выбранному признаку примеров нет.")
        report.append("")
        if recall < 0.2:
            REPORT.write_text("\n".join(report) + "\n", encoding="utf-8", newline="\n")
            raise SystemExit(
                f"Разобрано менее 20% кодов {short}; нужна проверка автора"
            )

    report += [
        "## Пробелы корпуса",
        "",
        "В PDF правил МГУ страницы по выбранному признаку не найдены. "
        "Для перечня экзаменов нужны отдельные документы. ИТМО представлен "
        "в корпусе льготами по олимпиадам, PDF правил приёма отсутствует.",
        "Документы без страниц-кандидатов по выбранному признаку:",
        "",
        no_candidates,
        "",
        "## Методика",
        "",
        "Страницы извлечены pypdf в режиме layout. Страница-кандидат содержит "
        "«математика», «русский язык» и «направлен» или «специальност». "
        "Для кода сохраняются исходные строки с названиями испытаний в окне "
        "между соседними кодами. Из строки берётся первое найденное в ней "
        "значение кода. Колонки и принадлежность строк к программе "
        "не проверяются. Повторы кода могут относиться к разным программам, "
        "формам или основаниям. Recall показывает совпадение кодов, "
        "а не правильность распознавания экзаменов или подтверждение правил.",
        "При извлечении pypdf сообщает о повёрнутом тексте, который может "
        "быть представлен неполно.",
        "",
    ]
    REPORT.write_text("\n".join(report), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
