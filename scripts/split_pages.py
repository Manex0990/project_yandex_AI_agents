import json
import re
from bisect import bisect_right
from collections import defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile

from pypdf import PdfReader
from pypdf.errors import PdfReadError

CORPUS = Path(__file__).resolve().parents[1] / "data/corpus"
SECTION = re.compile(
    r"(?m)^[^\S\n]*(?:(?P<number>[1-9]\d{0,2}\.(?:\d{1,3}(?:\.\d{1,3})*\.?)?"
    r"|[а-яё]\))[^\S\n]+(?=[А-Яа-яЁё«\(])"
    r"|[IVXLCDM]+\.[^\S\n]+(?=[А-ЯЁ])|(?:Статья|Глава|Раздел)[^\S\n]+\d+)"
)
PARAGRAPH = re.compile(r"\n[^\S\n]*\n+(?=[^\S\n]*\S)")
PROGRAM_CODE = re.compile(r"\d{2}\.\d{2}\.\d{2}")
MAX_CHUNK = 6000


def chunk_end(text, start, end):
    if end - start <= MAX_CHUNK:
        return end
    limit = start + MAX_CHUNK
    for separator in ("\n\n", "\n", " "):
        boundary = text.rfind(separator, start + MAX_CHUNK // 2, limit)
        if boundary != -1:
            return boundary + len(separator)
    return limit


def split_document(page_texts):
    starts = []
    sections = []
    offset = 0
    for text in page_texts:
        starts.append(offset)
        sections.extend(
            (offset + match.start(), match["number"])
            for match in SECTION.finditer(text)
            if not PROGRAM_CODE.fullmatch((match["number"] or "").rstrip("."))
        )
        offset += len(text)

    text = "".join(page_texts)
    if not text:
        return
    if not sections:
        sections = [(match.end(), None) for match in PARAGRAPH.finditer(text)]
    if not sections or sections[0][0] != 0:
        sections.insert(0, (0, None))

    ends = [start for start, _ in sections[1:]] + [len(text)]
    for (start, section), end in zip(sections, ends):
        while start < end:
            boundary = chunk_end(text, start, end)
            yield {
                "section": section.rstrip(".)") if section else None,
                "page_start": bisect_right(starts, start),
                "page_end": bisect_right(starts, boundary - 1),
                "text": text[start:boundary],
            }
            start = boundary


def split_corpus(raw, output):
    documents = sorted(raw.glob("*.pdf"))
    if not documents:
        raise ValueError(f"В {raw} нет PDF")

    universities = defaultdict(list)
    for document in documents:
        university = document.stem.split(" — ", 1)[0]
        try:
            with document.open("rb") as source:
                page_texts = [
                    page.extract_text() or "" for page in PdfReader(source).pages
                ]
                if not any(text.strip() for text in page_texts):
                    raise ValueError(f"В PDF «{document.name}» нет извлекаемого текста")
                universities[university].extend(
                    {
                        "doc_id": document.stem,
                        "university": university,
                        "document": document.name,
                        **chunk,
                    }
                    for chunk in split_document(page_texts)
                )
        except (OSError, PdfReadError, NotImplementedError) as error:
            raise ValueError(
                f"Не удалось прочитать PDF «{document.name}»: {error}"
            ) from error

    output.mkdir(parents=True, exist_ok=True)
    for university, chunks in universities.items():
        write_chunks(output / f"{university}.json", chunks)


def write_chunks(output, chunks):
    content = (json.dumps(chunks, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if output.is_file() and output.read_bytes() == content:
        return

    with NamedTemporaryFile(dir=output.parent, delete=False) as pending:
        temporary = Path(pending.name)
        try:
            pending.write(content)
            pending.close()
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        split_corpus(CORPUS / "raw", CORPUS / "chunks")
    except ValueError as error:
        raise SystemExit(str(error)) from error
