from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/corpus/raw"
REPORT = ROOT / "docs/rule_tables_inventory.md"
PATTERN = "*Правила приёма 2026*.pdf"


def scan_document(path):
    reader = PdfReader(path)
    candidates = []
    empty = []
    minimum = []
    for number, page in enumerate(reader.pages, 1):
        text = (page.extract_text() or "").casefold()
        if not text.strip():
            empty.append(number)
        if "минимальн" in text:
            minimum.append(number)
        if (
            "математика" in text
            and "русский язык" in text
            and ("направлен" in text or "специальност" in text)
        ):
            candidates.append(number)
    return {
        "document": path.name,
        "pages": len(reader.pages),
        "pages_without_text": empty,
        "candidates": candidates,
        "minimum": minimum,
    }


def main():
    files = sorted(RAW.glob(PATTERN), key=lambda path: path.name)
    others = sorted(set(RAW.glob("*.pdf")) - set(files), key=lambda path: path.name)
    inventory = [scan_document(path) for path in files]
    inventory.sort(key=lambda row: (-len(row["candidates"]), row["document"]))
    with_text = sum(len(row["pages_without_text"]) < row["pages"] for row in inventory)
    with_candidates = sum(bool(row["candidates"]) for row in inventory)
    summary = (
        f"PDF правил: {len(inventory)}; с текстовым слоем: {with_text}; "
        f"с страницами-кандидатами: {with_candidates}; прочих PDF: {len(others)}."
    )
    report = [
        "# Инвентарь таблиц в правилах приёма",
        "",
        summary,
        "",
        "| Документ | Страниц | Текстовый слой | Страниц-кандидатов | "
        "Страниц с минимумами | Первая | Последняя | pages_without_text |",
        "| --- | ---: | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in inventory:
        candidates = row["candidates"]
        has_text = len(row["pages_without_text"]) < row["pages"]
        pages = ", ".join(map(str, row["pages_without_text"])) or "—"
        report.append(
            f"| {row['document']} | {row['pages']} | {'есть' if has_text else 'нет'} | "
            f"{len(candidates)} | {len(row['minimum'])} | "
            f"{candidates[0] if candidates else '—'} | "
            f"{candidates[-1] if candidates else '—'} | {pages} |"
        )
    report += ["", "## Страницы без текстового слоя", ""]
    for row in inventory:
        if row["pages_without_text"]:
            pages = ", ".join(map(str, row["pages_without_text"]))
            note = " Текст страницы не извлекается; OCR не выполнялся."
            if row["document"].startswith("Казанский федеральный университет"):
                note = (
                    " На стр. 1 видимый текст не извлекается; "
                    "на разбор таблиц обложка не влияет, OCR не выполнялся."
                )
            if row["document"].startswith(("НИТУ МИСИС", "РУДН")):
                note += " По проверке автора страница находится внутри таблиц."
            report.append(f"- {row['document']}: {pages}.{note}")
    report += [
        "",
        "## Документы без страниц-кандидатов на таблицы направлений",
        "",
        *(f"- {row['document']}" for row in inventory if not row["candidates"]),
        "",
        "## Не являются правилами приёма",
        "",
        *(f"- {path.name}" for path in others),
        "",
        "## Методика",
        "",
        "Проверены PDF с буквальным шаблоном имени *Правила приёма 2026*.pdf. "
        "Кандидат содержит слова «математика», «русский язык» и основу "
        "«направлен» или «специальност». Страница с «минимальн» учитывается "
        "отдельно. Наличие слов не доказывает наличие или корректность таблицы.",
        "Страницы без извлекаемого текста перечислены по результату pypdf; "
        "их содержимое автоматически не проверено. OCR не выполнялся.",
        f"В корпусе {len(inventory) + len(others)} PDF: {len(inventory)} файла "
        f"правил и {len(others)} других документов. 45 вузов с файлами чанков "
        "включают ИТМО, для которого PDF правил приёма в корпусе отсутствует.",
        "",
    ]
    REPORT.write_text("\n".join(report), encoding="utf-8", newline="\n")
    print(summary)
    print("Кандидатов | Страниц | С минимумом | Первая | Последняя | Документ")
    for row in inventory:
        candidates = row["candidates"]
        print(
            f"{len(candidates):3} | {row['pages']:3} | "
            f"{len(row['minimum']):3} | "
            f"{candidates[0] if candidates else '—'} | "
            f"{candidates[-1] if candidates else '—'} | {row['document']}"
        )


if __name__ == "__main__":
    main()
