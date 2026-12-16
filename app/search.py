import json
import math
import re
from collections import Counter, defaultdict
from hashlib import sha512
from pathlib import Path

import numpy as np

from app.providers.embeddings import (
    DIMENSIONS,
    EmbeddingError,
    embed,
    embedding_payload,
    embedding_settings,
)

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "data/corpus"
INDEX_PATH = ROOT / "data/index/bm25.json"
EMBEDDINGS_PATH = INDEX_PATH.parent / "embeddings"
RELEASE_EMBEDDINGS_PATH = INDEX_PATH.parent / "embeddings-release"
VECTOR_DTYPE = np.dtype("<f4")
WORDS = re.compile(r"[а-яa-z]+|\d+(?:\.\d+)*")
QUERY_YEAR = re.compile(r"\b(20\d{2})\s+(?:году|год)\b")
DOCUMENT_YEAR = re.compile(r"(?<!\d)20\d{2}(?!\d)")
MIN_BM25_SCORE = 30.0
STOP_WORDS = {
    "а",
    "в",
    "во",
    "для",
    "до",
    "за",
    "и",
    "из",
    "или",
    "как",
    "к",
    "ли",
    "на",
    "над",
    "не",
    "о",
    "об",
    "от",
    "по",
    "под",
    "при",
    "с",
    "со",
    "у",
    "что",
}
ALIASES = {
    "кфу": "Казанский федеральный университет",
    "итмо": "Университет ИТМО",
    "нэти": "НГТУ НЭТИ",
    "вшэ": "НИУ ВШЭ",
    "ннгу": "ННГУ имени Лобачевского",
    "мифи": "НИЯУ МИФИ",
    "мэи": "НИУ МЭИ",
    "мисис": "НИТУ МИСИС",
    "тпу": "Томский политехнический университет",
}


def read_chunks(corpus=CORPUS):
    for path in sorted((corpus / "chunks").glob("*.json"), key=lambda path: path.name):
        yield from (row for row in json.loads(path.read_bytes()) if row["text"].strip())
    for path in sorted((corpus / "text").glob("*.txt"), key=lambda path: path.name):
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


def sha512_json(value):
    return sha512(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()


def embedding_inputs(chunks, model):
    for chunk in chunks:
        payload = embedding_payload(model, chunk["text"])
        yield sha512(payload).hexdigest(), payload


def read_embedding_batches(path):
    vectors = {}
    errors = []
    for manifest_path in sorted(path.glob("batch-*.json")):
        try:
            rows = json.loads(manifest_path.read_bytes())
            batch = np.load(manifest_path.with_suffix(".npy"), allow_pickle=False)
            if (
                manifest_path.stem != f"batch-{sha512_json(rows)}"
                or not isinstance(batch, np.ndarray)
                or batch.shape != (len(rows), DIMENSIONS)
                or batch.dtype != VECTOR_DTYPE
                or not np.isfinite(batch).all()
            ):
                raise ValueError("структура порции повреждена")
            for row, vector in zip(rows, batch):
                if not re.fullmatch(r"[a-f0-9]{128}", row["input_sha512"]):
                    raise ValueError("некорректный SHA-512 входа")
                if sha512(vector.tobytes()).hexdigest() != row["vector_sha512"]:
                    raise ValueError("SHA-512 вектора не совпадает")
        except (OSError, EOFError, ValueError, TypeError, KeyError) as error:
            errors.append(f"{manifest_path.name}: {error}")
            continue
        for row, vector in zip(rows, batch):
            vectors[row["input_sha512"]] = (row["vector_sha512"], vector)
    return vectors, errors


def embedding_manifest(chunks, model, input_hashes, vectors):
    return {
        "model": model,
        "chunk_count": len(chunks),
        "vector_count": len(set(input_hashes)),
        "corpus_sha512": sha512_json(chunks),
        "vectors_sha512": sha512_json([[key, vectors[key][0]] for key in input_hashes]),
    }


def read_embedding_manifest(path):
    try:
        manifest = json.loads((path / "manifest.json").read_bytes())
        if isinstance(manifest["model"], str) and manifest["model"]:
            return manifest
    except (OSError, ValueError, TypeError, KeyError):
        pass
    raise EmbeddingError("Манифест эмбеддингов отсутствует или повреждён")


class VectorIndex:
    def __init__(self, chunks, matrix, api_key, model):
        self.chunks = chunks
        norms = np.linalg.norm(matrix, axis=1)
        if not np.isfinite(norms).all() or np.any(norms == 0):
            raise EmbeddingError("Индекс содержит некорректный вектор")
        self.matrix = matrix / norms[:, None]
        self.api_key = api_key
        self.model = model

    @classmethod
    def load(cls, chunks, path):
        manifest = read_embedding_manifest(path)
        doc_model = manifest["model"]
        keys = [key for key, _ in embedding_inputs(chunks, doc_model)]
        if not keys:
            raise EmbeddingError("В корпусе нет чанков для поиска")
        vectors, errors = read_embedding_batches(path)
        if errors or set(keys) - vectors.keys():
            raise EmbeddingError("Векторный индекс повреждён или собран частично")
        if manifest != embedding_manifest(chunks, doc_model, keys, vectors):
            raise EmbeddingError("SHA-512 индекса не совпадает с текущим корпусом")
        api_key, query_model = embedding_settings("query")
        matrix = np.stack([vectors[key][1] for key in keys])
        return cls(chunks, matrix, api_key, query_model)

    def rank_vector(self, vector, top_k, eligible=None):
        vector = np.asarray(vector, dtype=VECTOR_DTYPE)
        norm = np.linalg.norm(vector)
        if not np.isfinite(norm) or norm == 0:
            raise EmbeddingError("Модель вернула некорректный вектор запроса")
        scores = self.matrix @ (vector / norm)
        candidates = (
            np.arange(len(scores))
            if eligible is None
            else np.asarray(sorted(eligible), dtype=np.intp)
        )
        best = candidates[np.argsort(-scores[candidates], kind="stable")[:top_k]]
        return [(int(index), float(scores[index])) for index in best]

    def search_vector(self, vector, top_k):
        return [
            dict(self.chunks[index], score=score)
            for index, score in self.rank_vector(vector, top_k)
        ]

    def rank(self, query, top_k, eligible=None):
        if top_k <= 0 or not query.strip():
            return []
        vector = embed(self.api_key, embedding_payload(self.model, query))
        return self.rank_vector(vector, top_k, eligible)

    def search(self, query, top_k=5):
        return [
            dict(self.chunks[index], score=score)
            for index, score in self.rank(query, top_k)
        ]


def normalize(text):
    return text.casefold().replace("ё", "е")


def terms(text):
    for word in WORDS.findall(normalize(text)):
        if word in STOP_WORDS:
            continue
        yield word
        if len(word) >= 5 and word.isalpha():
            yield "~" + word[:5]


def build_bm25(chunks):
    postings = defaultdict(list)
    lengths = []
    for index, chunk in enumerate(chunks):
        counts = Counter(terms(chunk["text"]))
        counts.update(set(terms(chunk["document"])))
        lengths.append(sum(counts.values()))
        for term, count in counts.items():
            postings[term].append([index, count])
    return {"chunks": chunks, "lengths": lengths, "postings": dict(postings)}


class BM25Index:
    def __init__(self, data):
        self.chunks = data["chunks"]
        self.lengths = data["lengths"]
        self.postings = data["postings"]
        self.average_length = sum(self.lengths) / max(len(self.chunks), 1) or 1
        self.organizations = {
            normalize(chunk["university"]): chunk["university"] for chunk in self.chunks
        }
        self.organizations.update(ALIASES)
        names = sorted(self.organizations, key=len, reverse=True)
        self.organization_pattern = re.compile(
            r"(?<!\w)(?:" + "|".join(map(re.escape, names)) + r")(?!\w)"
        )

    @classmethod
    def load(cls, path=INDEX_PATH):
        return cls(json.loads(Path(path).read_bytes()))

    def mentioned_organizations(self, query):
        return {
            self.organizations[match]
            for match in self.organization_pattern.findall(normalize(query))
        }

    def rank(self, query, top_k, eligible=None):
        if top_k <= 0 or not self.chunks:
            return []
        organizations = self.mentioned_organizations(query)
        scores = defaultdict(float)
        for term in sorted(set(terms(query))):
            posting = self.postings.get(term, [])
            weight = math.log1p(
                (len(self.chunks) - len(posting) + 0.5) / (len(posting) + 0.5)
            )
            if term.startswith("~"):
                weight *= 0.5
            for index, frequency in posting:
                if eligible is not None and index not in eligible:
                    continue
                norm = 1.2 * (0.25 + 0.75 * self.lengths[index] / self.average_length)
                scores[index] += weight * 2.2 * frequency / (frequency + norm)
        for index in scores:
            if self.chunks[index]["university"] in organizations:
                scores[index] *= 2.5
        best = sorted(scores, key=lambda index: (-scores[index], index))[:top_k]
        return [(index, scores[index]) for index in best]

    def search(self, query, top_k=5):
        return [
            dict(self.chunks[index], score=score)
            for index, score in self.rank(query, top_k)
        ]


class CorpusSearch:
    def __init__(self, chunks, vector_index, *, fallback=True):
        self.chunks = chunks
        self.vector_index = vector_index
        self.bm25 = None
        self.fallback = fallback

    def lexical_index(self):
        if self.bm25 is None:
            self.bm25 = BM25Index(build_bm25(self.chunks))
        return self.bm25

    def ranked_chunks(self, query, top_k, lexical, eligible=None):
        semantic = None
        if self.vector_index is not None:
            try:
                semantic = self.vector_index.rank(query, max(25, top_k), eligible)
            except EmbeddingError:
                if not self.fallback:
                    raise
        if semantic is None:
            return [
                dict(self.chunks[index], score=score)
                for index, score in lexical[:top_k]
            ]
        scores = defaultdict(float)
        # BM25 получает больший вес для номеров приказов и названий вузов.
        for weight, ranking in ((0.7, lexical), (0.3, semantic)):
            for rank, (index, _) in enumerate(ranking, start=1):
                scores[index] += weight / (10 + rank)
        best = sorted(scores, key=lambda index: (-scores[index], index))[:top_k]
        return [dict(self.chunks[index], score=scores[index]) for index in best]

    def search(self, query, top_k=5):
        if top_k <= 0 or not query.strip():
            return []
        lexical = self.lexical_index().rank(query, max(25, top_k))
        return self.ranked_chunks(query, top_k, lexical)

    def lookup(self, query, top_k=5, *, university=None, year=None):
        no_data = {"status": "no_data", "message": "Данных нет"}
        if top_k <= 0 or not query.strip():
            return no_data

        bm25 = self.lexical_index()
        organizations = bm25.mentioned_organizations(query)
        if university is not None:
            name = normalize(university.strip())
            organizations = {bm25.organizations.get(name, university.strip())}
        years = (
            {str(year)}
            if year is not None
            else set(QUERY_YEAR.findall(normalize(query)))
        )
        eligible = None
        if organizations or years:
            eligible = {
                index
                for index, chunk in enumerate(self.chunks)
                if (not organizations or chunk["university"] in organizations)
                and (
                    not years
                    or years.intersection(DOCUMENT_YEAR.findall(chunk["document"]))
                )
            }
            if not eligible:
                return no_data

        lexical = bm25.rank(query, max(25, top_k), eligible)
        if not lexical or lexical[0][1] < MIN_BM25_SCORE:
            return no_data
        return {
            "status": "ok",
            "chunks": self.ranked_chunks(query, top_k, lexical, eligible),
        }


def load_search(path=RELEASE_EMBEDDINGS_PATH, *, use_embeddings=True):
    chunks = list(read_chunks())
    vector_index = None
    if use_embeddings:
        try:
            vector_index = VectorIndex.load(chunks, path)
        except EmbeddingError:
            pass
    return CorpusSearch(chunks, vector_index)
