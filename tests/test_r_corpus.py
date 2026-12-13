import hashlib
import json
import re
from collections import defaultdict
from itertools import pairwise
from pathlib import Path
from shutil import copyfile

import numpy as np
from pypdf import PdfReader

from app.providers.embeddings import DIMENSIONS
from app.search import BM25Index, VectorIndex, build_bm25, embedding_inputs, load_search
from scripts.build_index import check_embeddings, prepare_release, save_embedding_batch
from scripts.split_pages import MAX_CHUNK, split_corpus, split_document

ROOT = Path(__file__).resolve().parents[1]


def test_bm25_returns_expected_chunk_first():
    relevant = {
        "university": "МГУ",
        "document": "МГУ — Правила приёма.pdf",
        "section": "7",
        "page_start": 4,
        "page_end": 5,
        "text": "Заявление можно направить через оператора почтовой связи.",
    }
    unrelated = dict(relevant, section="9", text="Зачисление производится по конкурсу.")
    index = BM25Index(build_bm25([unrelated, relevant]))
    first = index.search("Можно ли в МГУ отправить заявление почтой?", top_k=1)[0]
    assert first["text"] == relevant["text"]
    assert (first["page_start"], first["page_end"]) == (4, 5)
    assert first["score"] > 0
    assert index.search(" ") == []


def test_embedding_verification_and_reuse(tmp_path):
    model = "emb://folder/text-embeddings-v2-doc/latest"
    chunk = {"text": "Индивидуальные достижения", "page_start": 3}
    chunks = [chunk, dict(chunk, page_start=4)]
    input_hashes = [key for key, _ in embedding_inputs(chunks, model)]
    assert input_hashes[0] == input_hashes[1]
    assert (
        input_hashes[0]
        != next(embedding_inputs(chunks, model.replace("latest", "rc")))[0]
    )
    save_embedding_batch(tmp_path, [(input_hashes[0], np.ones(DIMENSIONS))])

    assert check_embeddings(tmp_path, chunks, model, build=True) == 0
    assert check_embeddings(tmp_path, chunks, model, build=False) == 0
    assert check_embeddings(tmp_path, chunks[::-1], model, build=False) == 1
    assert (
        check_embeddings(
            tmp_path, [dict(chunk, text="Другой текст")], model, build=False
        )
        == 1
    )

    release_path = tmp_path / "release"
    assert prepare_release(tmp_path, chunks, release_path) == 0
    assert check_embeddings(release_path, chunks, model, build=False) == 0
    assert len(list(release_path.glob("batch-*"))) == 2

    batch = next(tmp_path.glob("*.npy"))
    np.save(batch, np.zeros((1, DIMENSIONS), dtype="<f4"), allow_pickle=False)
    assert check_embeddings(tmp_path, chunks, model, build=False) == 1


def test_vector_index_returns_matching_chunk_and_citation():
    relevant = {"university": "МГУ", "document": "Правила приёма.pdf", "page_start": 3}
    unrelated = dict(relevant, page_start=8)
    matrix = np.eye(2, DIMENSIONS, dtype="<f4")
    index = VectorIndex([unrelated, relevant], matrix, None, None)

    assert index.search_vector(matrix[1], 1) == [dict(relevant, score=1.0)]


def test_lookup_refuses_questions_outside_corpus_and_returns_citation():
    search = load_search(use_embeddings=False)
    evaluation = (ROOT / "docs/EVAL.md").read_text(encoding="utf-8")
    cases = re.findall(r"(?m)^\| (N\d+) \| (.+?) \| «данных нет» \|$", evaluation)
    universities = {
        "N1": "Массачусетский технологический институт",
        "N5": "Осакский университет",
        "N8": "Осакский университет",
    }
    assert len(cases) == 8
    for number, question in cases:
        assert search.lookup(question, university=universities.get(number)) == {
            "status": "no_data",
            "message": "Данных нет",
        }, number

    question = (
        "Когда МГУ начинает принимать документы "
        "на первый курс бакалавриата в 2026 году?"
    )
    result = search.lookup(question)
    assert result["status"] == "ok"
    assert all(row["university"] == "МГУ" for row in result["chunks"])
    assert any(
        row["document"] == "МГУ — Правила приёма 2026.pdf"
        and row["page_start"] <= 18 <= row["page_end"]
        for row in result["chunks"]
    )
    assert search.lookup(question, year=2030)["status"] == "no_data"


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
        text = path.read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(text).hexdigest() == digest, name


def test_chunks_reference_registered_documents():
    records = raw_records((ROOT / "docs/SOURCES.md").read_text(encoding="utf-8"))
    folder = ROOT / "data/corpus/chunks"
    documents = defaultdict(list)
    assert {file.stem for file in folder.glob("*.json")} == {
        name.split(" — ", 1)[0] for name in records
    }
    for file in folder.glob("*.json"):
        for chunk in json.loads(file.read_text(encoding="utf-8")):
            document = Path(chunk["document"])
            assert chunk["doc_id"] == document.stem
            assert chunk["university"] == file.stem == document.stem.split(" — ", 1)[0]
            assert (
                1
                <= chunk["page_start"]
                <= chunk["page_end"]
                <= records[document.name][0]
            )
            assert chunk["text"]
            assert len(chunk["text"]) <= MAX_CHUNK
            documents[document.name].append(chunk)

    assert set(documents) == set(records)
    for chunks in documents.values():
        for previous, current in pairwise(chunks):
            assert previous["page_end"] <= current["page_start"]


def test_numbered_section_continues_across_pages():
    texts = [
        "42.3. Условие применяется при наличии\n",
        "подтверждающего документа.\n42.4. Исключения перечислены отдельно.\n",
    ]
    chunks = list(split_document(texts))
    assert [(c["section"], c["page_start"], c["page_end"]) for c in chunks] == [
        ("42.3", 1, 2),
        ("42.4", 2, 2),
    ]
    assert "".join(c["text"] for c in chunks) == "".join(texts)


def test_unnumbered_paragraphs_preserve_text():
    texts = ["Первый абзац.\n\nВторой абзац\n", "", "продолжается.\n"]
    chunks = list(split_document(texts))
    assert [(c["section"], c["page_start"], c["page_end"]) for c in chunks] == [
        (None, 1, 1),
        (None, 1, 3),
    ]
    assert "".join(c["text"] for c in chunks) == "".join(texts)


def test_long_appendix_keeps_text_without_treating_program_code_as_section():
    text = "3. Приложение\n" + "09.03.01 Информатика\n" * 800
    chunks = list(split_document([text]))
    assert len(chunks) > 1
    assert {chunk["section"] for chunk in chunks} == {"3"}
    assert all(len(chunk["text"]) <= MAX_CHUNK for chunk in chunks)
    assert "".join(chunk["text"] for chunk in chunks) == text


def test_split_preserves_text_and_repeated_run(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    document = raw / "ТУСУР — Итоги приёма 2025.pdf"
    copyfile(ROOT / "data/corpus/raw" / document.name, document)
    output = tmp_path / "chunks"
    split_corpus(raw, output)
    file = output / "ТУСУР.json"
    original = file.read_bytes()
    modified = file.stat().st_mtime_ns
    split_corpus(raw, output)
    assert list(output.iterdir()) == [file]
    assert file.read_bytes() == original
    assert file.stat().st_mtime_ns == modified

    chunks = json.loads(original)
    pages = [page.extract_text() or "" for page in PdfReader(document).pages]
    assert "".join(chunk["text"] for chunk in chunks) == "".join(pages)
    for chunk in chunks:
        start, end = chunk["page_start"], chunk["page_end"]
        assert chunk["text"] in "".join(pages[start - 1 : end])
