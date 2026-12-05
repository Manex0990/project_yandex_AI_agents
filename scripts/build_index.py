import argparse
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from app.search import INDEX_PATH, BM25Index, build_bm25

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "data/corpus"


def read_chunks(corpus):
    for path in sorted((corpus / "chunks").glob("*.json")):
        yield from (row for row in json.loads(path.read_bytes()) if row["text"].strip())
    for path in sorted((corpus / "text").glob("*.txt")):
        if (corpus / "raw" / path.with_suffix(".pdf").name).exists():
            continue
        if any(marker in path.name for marker in ("архивная редакция", "№ 1088")):
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        source = next(
            line.removeprefix("Источник: ")
            for line in lines
            if line.startswith("Источник: ")
        )
        body_start = lines.index("") + 1
        for number, line in enumerate(lines[body_start:], body_start + 1):
            if not line.strip():
                continue
            section = re.match(r"^([\d.]+)[ .|]", line)
            yield {
                "doc_id": path.stem,
                "university": path.stem.split(" — ", 1)[0],
                "document": path.name,
                "section": section[1].rstrip(".") if section else None,
                "page_start": None,
                "page_end": None,
                "line": number,
                "source": source,
                "text": line,
            }


def save_index(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        dir=path.parent, delete=False, mode="w", encoding="utf-8"
    ) as file:
        pending = Path(file.name)
        try:
            json.dump(data, file, ensure_ascii=False, separators=(",", ":"))
            file.close()
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def evaluate(index, eval_path):
    table = eval_path.read_text(encoding="utf-8").split("## 3.")[1].split("## 4.")[0]
    cases = re.findall(
        r"(?m)^\| (\d+) \| (.+?) \| `(.+?)` · (стр\.|строка) (\d+) \| да \|$", table
    )
    if len(cases) != 20:
        raise ValueError(
            f"В EVAL.md ожидалось 20 контрольных вопросов, найдено {len(cases)}"
        )
    hits = 0
    for number, question, document, locator, value in cases:
        position = int(value)
        results = index.search(question)
        found = any(
            row["document"] == document
            and (
                row.get("line") == position
                if locator == "строка"
                else (row["page_start"] or 0) <= position <= (row["page_end"] or 0)
            )
            for row in results
        )
        hits += found
        print(f"{number}: {'попадание' if found else 'промах'}")
    print(f"recall@5 = {hits}/{len(cases)} = {hits / len(cases):.2f}")
    return hits / len(cases)


def main():
    parser = argparse.ArgumentParser(
        description="Сборка BM25 и проверка качества поиска"
    )
    parser.add_argument(
        "--eval", action="store_true", help="проверить готовый индекс по EVAL.md"
    )
    args = parser.parse_args()
    if args.eval:
        return 0 if evaluate(BM25Index.load(), ROOT / "docs/EVAL.md") >= 0.70 else 1
    chunks = list(read_chunks(CORPUS))
    if not chunks:
        raise ValueError("В корпусе нет чанков для поиска")
    save_index(INDEX_PATH, build_bm25(chunks))
    print(f"BM25: {len(chunks)} чанков → {INDEX_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
