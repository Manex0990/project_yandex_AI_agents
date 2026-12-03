import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_raw_corpus_matches_sources():
    sources = (ROOT / "docs/SOURCES.md").read_text(encoding="utf-8")
    raw = ROOT / "data/corpus/raw"
    records = {}
    for line in sources.splitlines():
        if not line.startswith("| `") or not line.split("|")[1].strip().endswith(".pdf`"):
            continue
        columns = [column.strip() for column in line.split("|")[1:-1]]
        filename = columns[0].strip("`")
        pages = int(columns[2])
        text_pages = int(columns[3])
        assert filename not in records
        assert 0 < text_pages <= pages
        records[filename] = (pages, columns[-1].strip("`"))

    assert set(records) == {path.name for path in raw.glob("*.pdf")}
    document_count = len(records)
    page_count = sum(pages for pages, _ in records.values())
    assert document_count >= 10
    assert page_count >= 50
    assert f"{document_count} PDF, {page_count} физических страниц" in sources

    for name, (_, digest) in records.items():
        assert not re.search(r"(?<!\d)1076(?!\d)", name)
        assert hashlib.sha256((raw / name).read_bytes()).hexdigest() == digest, name


def test_extracted_text_matches_sources():
    sources = (ROOT / "docs/SOURCES.md").read_text(encoding="utf-8")
    extracts = ROOT / "data/corpus/text"
    records = {}
    for line in sources.splitlines():
        if not line.startswith("| `") or not line.split("|")[1].strip().endswith(".txt`"):
            continue
        columns = [column.strip() for column in line.split("|")[1:-1]]
        filename = columns[0].strip("`")
        assert filename not in records
        records[filename] = columns[-1].strip("`")

    assert records
    assert set(records) == {path.name for path in extracts.glob("*.txt")}
    for name, digest in records.items():
        path = extracts / name
        assert "Источник: https://" in path.read_text(encoding="utf-8"), name
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, name
