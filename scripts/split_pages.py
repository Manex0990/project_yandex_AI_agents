import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from pypdf import PdfReader
from pypdf.errors import PdfReadError

CORPUS = Path(__file__).resolve().parents[1] / "data/corpus"
LONG_PAGE = 6000


def split_page(text):
    if len(text) <= LONG_PAGE:
        return (text,)

    middle = len(text) // 2
    boundary = min(
        (space.end() for space in re.finditer(r"\s", text) if space.end() < len(text)),
        key=lambda index: abs(index - middle),
        default=middle,
    )
    return text[:boundary], text[boundary:]


def split_corpus(raw, output):
    documents = sorted(raw.glob("*.pdf"))
    if not documents:
        raise ValueError(f"В {raw} нет PDF")

    chunks = []
    for document in documents:
        university = document.stem.split(" — ", 1)[0]
        try:
            with document.open("rb") as source:
                for page_ref, page in enumerate(PdfReader(source).pages, 1):
                    for part, text in enumerate(
                        split_page(page.extract_text() or ""), 1
                    ):
                        chunks.append(
                            {
                                "doc_id": document.stem,
                                "university": university,
                                "document": document.name,
                                "page": page_ref,
                                "part": part,
                                "text": text,
                            }
                        )
        except (OSError, PdfReadError, NotImplementedError) as error:
            raise ValueError(
                f"Не удалось прочитать PDF «{document.name}»: {error}"
            ) from error

    content = (json.dumps(chunks, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if output.is_file() and output.read_bytes() == content:
        return

    output.parent.mkdir(parents=True, exist_ok=True)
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
        split_corpus(CORPUS / "raw", CORPUS / "chunks/chunks.json")
    except ValueError as error:
        raise SystemExit(str(error)) from error
