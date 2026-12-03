import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from shutil import copyfile

from pypdf import PdfReader

from scripts.split_pages import LONG_PAGE, split_corpus, split_page

ROOT = Path(__file__).resolve().parents[1]


def raw_records(sources):
    records = {}
    for line in sources.splitlines():
        if not line.startswith("| `") or not line.split("|")[1].strip().endswith(
            ".pdf`"
        ):
            continue
        columns = [column.strip() for column in line.split("|")[1:-1]]
        filename = columns[0].strip("`")
        pages = int(columns[2])
        text_pages = int(columns[3])
        assert filename not in records
        assert 0 < text_pages <= pages
        records[filename] = (pages, columns[-1].strip("`"))
    return records


def test_raw_corpus_matches_sources():
    sources = (ROOT / "docs/SOURCES.md").read_text(encoding="utf-8")
    raw = ROOT / "data/corpus/raw"
    records = raw_records(sources)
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
        if not line.startswith("| `") or not line.split("|")[1].strip().endswith(
            ".txt`"
        ):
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


def test_chunks_cover_registered_pages():
    sources = (ROOT / "docs/SOURCES.md").read_text(encoding="utf-8")
    records = raw_records(sources)
    output = ROOT / "data/corpus/chunks/chunks.json"
    pages = defaultdict(list)
    for chunk in json.loads(output.read_text(encoding="utf-8")):
        document = Path(chunk["document"])
        assert chunk["doc_id"] == document.stem
        assert chunk["university"] == document.stem.split(" — ", 1)[0]
        assert chunk["university"]
        assert isinstance(chunk["text"], str)
        pages[document.name, chunk["page"]].append(chunk)

    assert set(pages) == {
        (name, page)
        for name, (count, _) in records.items()
        for page in range(1, count + 1)
    }
    for chunks in pages.values():
        text = "".join(chunk["text"] for chunk in chunks)
        assert [chunk["part"] for chunk in chunks] == list(range(1, len(chunks) + 1))
        assert len(chunks) == (2 if len(text) > LONG_PAGE else 1)


def test_split_preserves_text_and_repeated_run(tmp_path):
    long_page = "  текст страницы\n" * 500
    parts = split_page(long_page)
    assert len(parts) == 2
    assert "".join(parts) == long_page
    assert split_page("") == ("",)

    raw = tmp_path / "raw"
    raw.mkdir()
    document = raw / "ТУСУР — Итоги приёма 2025.pdf"
    copyfile(ROOT / "data/corpus/raw" / document.name, document)
    output = tmp_path / "chunks/chunks.json"
    split_corpus(raw, output)
    original = output.read_bytes()
    modified = output.stat().st_mtime_ns
    split_corpus(raw, output)
    assert output.read_bytes() == original
    assert output.stat().st_mtime_ns == modified

    chunks = json.loads(original)
    for number, page in enumerate(PdfReader(document).pages, 1):
        assert "".join(
            chunk["text"] for chunk in chunks if chunk["page"] == number
        ) == (page.extract_text() or "")
