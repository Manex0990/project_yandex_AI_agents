import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

INDEX_PATH = Path(__file__).resolve().parents[1] / "data/index/bm25.json"
WORDS = re.compile(r"[а-яa-z]+|\d+(?:\.\d+)*")
STOP_WORDS = set(
    "а в во для до за и из или как к ли на над не о об от по под при с со у что".split()
)
ALIASES = {
    "кфу": "Казанский федеральный университет",
    "итмо": "Университет ИТМО",
    "нэти": "НГТУ НЭТИ",
    "вшэ": "НИУ ВШЭ",
    "ннгу": "ННГУ имени Лобачевского",
    "мифи": "НИЯУ МИФИ",
    "мисис": "НИТУ МИСИС",
    "тпу": "Томский политехнический университет",
}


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

    def search(self, query, top_k=5):
        if top_k <= 0 or not self.chunks:
            return []
        organizations = {
            self.organizations[match]
            for match in self.organization_pattern.findall(normalize(query))
        }
        scores = defaultdict(float)
        for term in sorted(set(terms(query))):
            posting = self.postings.get(term, [])
            weight = math.log1p(
                (len(self.chunks) - len(posting) + 0.5) / (len(posting) + 0.5)
            )
            if term.startswith("~"):
                weight *= 0.5
            for index, frequency in posting:
                norm = 1.2 * (0.25 + 0.75 * self.lengths[index] / self.average_length)
                scores[index] += weight * 2.2 * frequency / (frequency + norm)
        for index in scores:
            if self.chunks[index]["university"] in organizations:
                scores[index] *= 2.5
        best = sorted(scores, key=lambda index: (-scores[index], index))[:top_k]
        return [dict(self.chunks[index], score=scores[index]) for index in best]
