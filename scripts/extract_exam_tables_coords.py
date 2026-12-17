import json
import re
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "data/catalog"
RAW = ROOT / "data/corpus/raw"
OUTPUT = CATALOG / "extracted_coords"
REPORT = ROOT / "docs/table_extraction_coords_report.md"
PILOTS = ("НИУ МЭИ", "РГПУ имени Герцена", "СПбПУ")
# Границы разделов с перечнями испытаний в трёх документах пилота.
TABLE_SECTIONS = {
    "НИУ МЭИ": (38, 60),
    "РГПУ имени Герцена": (58, 146),
    "СПбПУ": (45, 72),
}
CODE = re.compile(r"\b\d{2}\.\d{2}\.\d{2}\b")
CODE_START = re.compile(r"^\s*(\d{2}\.\d{2}\.\d{2})\b")
SUBJECT = re.compile(
    r"русск|математик|физик|хими|биологи|истори|информатик|"
    r"литератур|обществознан|географи|иностранн\w*\s+язык",
    re.IGNORECASE,
)


def page_fragments(page):
    fragments = []

    def collect(text, matrix, text_matrix, font, font_size):
        if not text.strip():
            return
        x = text_matrix[4] * matrix[0] + text_matrix[5] * matrix[2] + matrix[4]
        y = text_matrix[4] * matrix[1] + text_matrix[5] * matrix[3] + matrix[5]
        fragments.append({"x": x, "y": y, "text": text})

    text = page.extract_text(visitor_text=collect) or ""
    if CODE.search(text) and (
        len({round(fragment["x"], 1) for fragment in fragments}) < 2
        or len({round(fragment["y"], 1) for fragment in fragments}) < 2
    ):
        raise ValueError("Координаты текста на странице отсутствуют или вырождены")
    return text, fragments


def clusters(values, tolerance):
    groups = []
    for value in sorted(values):
        if not groups or value - groups[-1][0] > tolerance:
            groups.append([value])
        else:
            groups[-1].append(value)
    return [(sum(group) / len(group), len(group)) for group in groups]


def combine(fragments):
    if not fragments:
        return ""
    groups = []
    for fragment in sorted(fragments, key=lambda item: (-item["y"], item["x"])):
        if not groups or abs(groups[-1][0]["y"] - fragment["y"]) > 3:
            groups.append([fragment])
        else:
            groups[-1].append(fragment)
    return "\n".join(
        "".join(
            fragment["text"] for fragment in sorted(group, key=lambda item: item["x"])
        )
        for group in groups
    )


def page_rows(fragments, university, short, document, number):
    code_fragments = [
        fragment for fragment in fragments if CODE_START.match(fragment["text"])
    ]
    if not code_fragments:
        return []
    code_columns = clusters([fragment["x"] for fragment in code_fragments], 6)
    code_x = max(code_columns, key=lambda group: group[1])[0]
    code_fragments = [
        fragment for fragment in code_fragments if abs(fragment["x"] - code_x) <= 6
    ]
    code_fragments.sort(key=lambda fragment: -fragment["y"])
    subject_clusters = clusters(
        [
            fragment["x"]
            for fragment in fragments
            if fragment["x"] > code_x + 6 and SUBJECT.search(fragment["text"])
        ],
        6,
    )
    exams = [x for x, count in subject_clusters if count >= 2]
    if not exams and subject_clusters:
        exams = [x for x, _ in subject_clusters]
    exam_x = min(exams, default=float("inf"))
    rows = []
    for index, code_fragment in enumerate(code_fragments):
        y = code_fragment["y"]
        above = (code_fragments[index - 1]["y"] + y) / 2 if index else y + 32
        below = (
            (y + code_fragments[index + 1]["y"]) / 2
            if index + 1 < len(code_fragments)
            else y - 32
        )
        region = [fragment for fragment in fragments if below < fragment["y"] <= above]
        inline = CODE_START.sub("", code_fragment["text"], count=1)
        same_line = [
            fragment
            for fragment in region
            if abs(fragment["y"] - y) <= 3
            and code_x + 6 < fragment["x"] < exam_x - 6
            and fragment["text"].strip()
            and not fragment["text"].strip().isdigit()
        ]
        direction_x = min((fragment["x"] for fragment in same_line), default=code_x)
        direction_parts = [
            fragment
            for fragment in region
            if abs(fragment["x"] - direction_x) <= 6 and fragment is not code_fragment
        ]
        direction = inline + combine(direction_parts)
        profile_x = next(
            (
                fragment["x"]
                for fragment in sorted(same_line, key=lambda item: item["x"])
                if fragment["x"] > direction_x + 6
            ),
            None,
        )
        profile_parts = [
            fragment
            for fragment in region
            if profile_x is not None and abs(fragment["x"] - profile_x) <= 6
        ]
        exam_parts = [
            fragment
            for fragment in region
            if any(abs(fragment["x"] - x) <= 6 for x in exams)
        ]
        exam_text = combine(exam_parts)
        # В некоторых таблицах текст испытания центрирован внутри широкой колонки.
        if not exam_text.strip() and short == "РГПУ имени Герцена" and exams:
            exam_parts = [
                fragment
                for fragment in region
                if fragment["x"] >= exam_x - 6
                and not fragment["text"].strip().isdigit()
            ]
            exam_text = combine(exam_parts)
        numbers = [
            fragment
            for fragment in region
            if fragment["text"].strip().isdigit()
            and any(abs(fragment["x"] - x) <= 6 for x in exams)
        ]
        rows.append(
            {
                "university": university,
                "short": short,
                "document": document,
                "page": number,
                "code": CODE_START.match(code_fragment["text"])[1],
                "direction_raw": direction,
                "profile_raw": combine(profile_parts) or None,
                "exams_raw": exam_text,
                "min_scores_raw": combine(numbers) or None,
                "quality": "partial",
            }
        )
    # Объединённая ячейка может находиться ниже первой строки своей группы.
    # Это предположение оставляем partial и показываем в отчёте как эвристику.
    if short == "НИУ МЭИ":
        for index, row in enumerate(rows[:-1]):
            following = rows[index + 1]
            if not row["exams_raw"].strip() and following["exams_raw"].strip():
                row["exams_raw"] = following["exams_raw"]
    return rows


def main():
    aliases = json.loads((CATALOG / "university_aliases.json").read_bytes())
    scores = json.loads((CATALOG / "passing_scores.json").read_bytes())
    OUTPUT.mkdir(parents=True, exist_ok=True)
    report = ["# Координатный разбор таблиц", ""]
    for short in PILOTS:
        alias = next(entry for entry in aliases if entry["short"] == short)
        path = RAW / f"{alias['chunk']} — Правила приёма 2026.pdf"
        reader = PdfReader(path)
        document = path.relative_to(ROOT).as_posix()
        catalog = {
            row["program_code"]
            for row in scores
            if row["university"] == alias["university"]
        }
        grouped = {code for code in catalog if code.endswith(".00.00")}
        directions = catalog - grouped
        strict_pages = []
        wide_pages = []
        strict_codes = set()
        wide_codes = set()
        all_codes = set()
        rows = []
        for page_number, page in enumerate(reader.pages, 1):
            text, fragments = page_fragments(page)
            folded = text.casefold()
            page_codes = set(CODE.findall(text))
            all_codes.update(page_codes)
            strict = (
                "математика" in folded
                and "русский язык" in folded
                and ("направлен" in folded or "специальност" in folded)
            )
            wide = bool(page_codes and SUBJECT.search(text))
            if strict:
                strict_pages.append(page_number)
                strict_codes.update(page_codes)
            if wide:
                wide_pages.append(page_number)
                wide_codes.update(page_codes)
                first, last = TABLE_SECTIONS[short]
                if first <= page_number <= last:
                    rows.extend(
                        page_rows(
                            fragments, alias["university"], short, document, page_number
                        )
                    )
        rows.sort(key=lambda row: (row["page"], row["code"], row["direction_raw"]))
        (OUTPUT / f"{short}.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        found = {row["code"] for row in rows}
        with_exams = {row["code"] for row in rows if row["exams_raw"].strip()}
        matched = with_exams & directions
        complete = sum(
            bool(
                row["code"]
                and row["direction_raw"].strip()
                and row["exams_raw"].strip()
            )
            for row in rows
        )
        recall = len(matched) / len(directions) if directions else 0
        absent_filter = (directions & all_codes) - wide_codes
        missing_rows = (directions & wide_codes) - found
        missing_exams = (directions & found) - with_exams
        print(
            f"{short}: страниц strict/wide {len(strict_pages)}/{len(wide_pages)}, "
            f"кодов strict/wide {len(strict_codes & directions)}/"
            f"{len(wide_codes & directions)}, "
            f"строк {len(rows)}, полных {complete}, кодов {len(found)}, "
            f"совпало {len(matched)}/{len(directions)}, recall {recall:.1%}."
        )
        report += [
            f"## {short}",
            "",
            f"- Страниц strict/wide: {len(strict_pages)}/{len(wide_pages)}.",
            f"- Кодов каталога strict/wide: "
            f"{len(strict_codes & directions)}/{len(wide_codes & directions)}.",
            f"- Строк: {len(rows)}, структурно полных: {complete}, "
            f"уникальных кодов: {len(found)}.",
            f"- Групповых кодов xx.00.00 в каталоге: {len(grouped)}; "
            f"совпало направлений: {len(matched)}/{len(directions)}, "
            f"recall без групп: {recall:.1%}.",
            f"- Не попали в широкий фильтр: "
            f"{', '.join(sorted(absent_filter)) or 'нет'}.",
            f"- Код найден широким фильтром, но строка не собрана: "
            f"{', '.join(sorted(missing_rows)) or 'нет'}.",
            f"- Код собран, но испытания не отделились ни в одной строке: "
            f"{', '.join(sorted(missing_exams)) or 'нет'}.",
            f"- Кодов каталога нет в тексте документа: "
            f"{', '.join(sorted(directions - all_codes)) or 'нет'}.",
            "",
            "### Строкам нужна ручная проверка",
            "",
        ]
        for row in rows[:15]:
            layout = (
                reader.pages[row["page"] - 1].extract_text(extraction_mode="layout")
                or ""
            )
            lines = layout.splitlines()
            line_number = next(
                (i for i, line in enumerate(lines) if row["code"] in line), None
            )
            excerpt = (
                "\n".join(lines[max(0, line_number - 2) : line_number + 4])
                if line_number is not None
                else ""
            )
            report += [
                f"**{row['page']} | {row['code']}**",
                "",
                f"Направление: {row['direction_raw'].strip()}",
                f"Испытания: {row['exams_raw'].strip()}",
                "",
                "```text",
                excerpt,
                "```",
                "",
            ]
    report += [
        "## Методика",
        "",
        "Фрагменты и координаты получены через pypdf visitor_text. "
        "Кластеры x строятся с допуском 6 пунктов, строки текста — с допуском "
        "3 пункта по y. Границы строк оцениваются по соседним кодам. "
        "Strict требует математику, русский язык и направление или специальность. "
        "Wide требует код и хотя бы один предмет из списка. Подсчёт фильтров "
        "охватывает весь документ; извлечение ограничено разделами перечней "
        "испытаний: МЭИ 38–60, Герцен 58–146, СПбПУ 45–72. "
        "Recall учитывает только коды строк с непустой колонкой испытаний.",
        "Поворот текста, объединённые ячейки, совпадение координат и границы "
        "страниц могут смешать колонки и соседние строки. Все сохранённые "
        "строки помечены partial до ручной проверки. Для пустой ячейки МЭИ "
        "испытания эвристически берутся из следующей строки; у Герцена "
        "учитывается центрированный текст справа от начала колонки. "
        "Эти предположения требуют сверки. Совпадение кода не "
        "подтверждает принадлежность испытаний направлению.",
        "",
    ]
    REPORT.write_text("\n".join(report), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
