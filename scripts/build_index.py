import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha512
from itertools import islice
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import Lock
from time import monotonic, sleep

import numpy as np

from app.providers.embeddings import (
    DIMENSIONS,
    EmbeddingError,
    RetryableEmbeddingError,
    embed,
    embedding_settings,
)
from app.search import (
    EMBEDDINGS_PATH,
    INDEX_PATH,
    RELEASE_EMBEDDINGS_PATH,
    ROOT,
    VECTOR_DTYPE,
    BM25Index,
    CorpusSearch,
    VectorIndex,
    build_bm25,
    embedding_inputs,
    embedding_manifest,
    read_chunks,
    read_embedding_batches,
    read_embedding_manifest,
    sha512_json,
)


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


def save_embedding_batch(path, results):
    results = sorted(results)
    batch = np.asarray([vector for _, vector in results], dtype=VECTOR_DTYPE)
    if (
        batch.shape != (len(results), DIMENSIONS)
        or not np.isfinite(batch).all()
        or not np.any(batch, axis=1).all()
    ):
        raise EmbeddingError("Yandex AI Studio вернул некорректный вектор")
    rows = [
        {"input_sha512": key, "vector_sha512": sha512(vector.tobytes()).hexdigest()}
        for (key, _), vector in zip(results, batch)
    ]
    stem = f"batch-{sha512_json(rows)}"
    path.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path, delete=False) as file:
        pending = Path(file.name)
        try:
            np.save(file, batch, allow_pickle=False)
            file.close()
            pending.replace(path / f"{stem}.npy")
        finally:
            pending.unlink(missing_ok=True)
    save_index(path / f"{stem}.json", rows)
    return stem


def build_embeddings(path, missing, api_key, limit):
    pending = iter(missing.items())
    if limit is not None:
        pending = islice(pending, limit)
    lock = Lock()
    last_request = 0.0

    def request(payload):
        nonlocal last_request
        for cooldown in (1, 2, 4, 8, 0):
            with lock:
                sleep(max(0, last_request + 0.125 - monotonic()))
                last_request = monotonic()
            try:
                return embed(api_key, payload)
            except RetryableEmbeddingError:
                if cooldown == 0:
                    raise
                with lock:
                    last_request = max(last_request, monotonic() + cooldown)

    saved = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        while batch := list(islice(pending, 64)):
            futures = {pool.submit(request, payload): key for key, payload in batch}
            results = []
            error = None
            for future in as_completed(futures):
                if future.cancelled():
                    continue
                try:
                    results.append((futures[future], future.result()))
                except EmbeddingError as failure:
                    error = failure
                    for pending_future in futures:
                        pending_future.cancel()
            if results:
                save_embedding_batch(path, results)
                saved += len(results)
                print(f"Новых векторов сохранено за запуск: {saved}", flush=True)
            if error is not None:
                raise error


def check_embeddings(path, chunks, model, build, api_key=None, limit=None):
    inputs = list(embedding_inputs(chunks, model))
    payloads = dict(inputs)
    vectors, errors = read_embedding_batches(path)
    missing = {key: payload for key, payload in payloads.items() if key not in vectors}
    print(
        f"Чанков: {len(chunks)}; уникальных входов: {len(payloads)}; "
        f"сверено: {len(payloads) - len(missing)}; отсутствует: {len(missing)}; "
        f"повреждённых порций: {len(errors)}",
        flush=True,
    )
    for error in errors:
        print(error)
    if errors:
        return 1
    if build and missing:
        build_embeddings(path, missing, api_key, limit)
        vectors, errors = read_embedding_batches(path)
        if errors:
            raise EmbeddingError(f"Ошибка сверки: {errors[0]}")
        missing = payloads.keys() - vectors.keys()
    if missing:
        return 0 if build and limit is not None else 1
    manifest_path = path / "manifest.json"
    expected = embedding_manifest(chunks, model, [key for key, _ in inputs], vectors)
    if build:
        save_index(manifest_path, expected)
    try:
        recorded = json.loads(manifest_path.read_bytes())
    except (OSError, ValueError):
        recorded = None
    if recorded != expected:
        print("Манифест отсутствует, повреждён или не совпадает с текущим корпусом")
        return 1
    print(f"SHA-512 манифеста подтверждён: {expected['vectors_sha512']}")
    return 0


def prepare_release(path, chunks, release_path=RELEASE_EMBEDDINGS_PATH):
    if path.resolve() == release_path.resolve():
        raise EmbeddingError("Укажите отдельную папку рабочего кэша")
    manifest = read_embedding_manifest(path)
    model = manifest["model"]
    keys = [key for key, _ in embedding_inputs(chunks, model)]
    vectors, errors = read_embedding_batches(path)
    if errors or set(keys) - vectors.keys():
        raise EmbeddingError("Снимок требует полной сборки без повреждённых порций")
    if manifest != embedding_manifest(chunks, model, keys, vectors):
        raise EmbeddingError("SHA-512 рабочего кэша не совпадает с текущим корпусом")

    release_path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(
        dir=release_path.parent, prefix=".embeddings-"
    ) as directory:
        pending = Path(directory)
        ordered = iter(sorted(set(keys)))
        stems = set()
        while batch := list(islice(ordered, 1024)):
            results = [(key, vectors[key][1]) for key in batch]
            stems.add(save_embedding_batch(pending, results))
        save_index(pending / "manifest.json", manifest)
        if check_embeddings(pending, chunks, model, build=False):
            raise EmbeddingError("Подготовленный снимок не прошёл сверку")

        release_path.mkdir(exist_ok=True)
        for file in pending.glob("batch-*"):
            file.replace(release_path / file.name)
        (pending / "manifest.json").replace(release_path / "manifest.json")
        for file in release_path.iterdir():
            if (
                re.fullmatch(r"batch-[a-f0-9]{128}\.(npy|json)", file.name)
                and file.stem not in stems
            ):
                file.unlink()
    print(f"Готовый снимок: {release_path}")
    return 0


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
        description="Сборка индекса и проверка качества поиска"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--eval", action="store_true", help="проверить готовый индекс по EVAL.md"
    )
    mode.add_argument("--embeddings", action="store_true",
                      help="достроить кэш векторов")
    mode.add_argument("--verify-embeddings", action="store_true",
                      help="сверить кэш без запросов к API")
    mode.add_argument("--prepare-release", action="store_true",
                      help="подготовить полный снимок для Git")
    search_mode = parser.add_mutually_exclusive_group()
    search_mode.add_argument("--vector", action="store_true",
                             help="оценить векторный поиск")
    search_mode.add_argument("--hybrid", action="store_true",
                             help="оценить гибридный поиск")
    parser.add_argument("--embeddings-dir", type=Path)
    parser.add_argument("--limit", type=int, help="максимум новых векторов за запуск")
    args = parser.parse_args()
    if args.limit is not None and (not args.embeddings or args.limit <= 0):
        parser.error("--limit требует --embeddings и положительное число")
    if (args.vector or args.hybrid) and not args.eval:
        parser.error("--vector и --hybrid используются вместе с --eval")
    path = args.embeddings_dir or EMBEDDINGS_PATH
    if (
        args.embeddings_dir is None
        and (args.verify_embeddings or args.vector or args.hybrid)
        and (RELEASE_EMBEDDINGS_PATH / "manifest.json").is_file()
    ):
        path = RELEASE_EMBEDDINGS_PATH
    chunks = list(read_chunks())
    if not chunks:
        raise ValueError("В корпусе нет чанков для поиска")
    try:
        if args.eval:
            if args.vector or args.hybrid:
                index = VectorIndex.load(chunks, path)
                if args.hybrid:
                    index = CorpusSearch(chunks, index, fallback=False)
            else:
                index = BM25Index(build_bm25(chunks))
            return 0 if evaluate(index, ROOT / "docs/EVAL.md") >= 0.70 else 1
        if args.prepare_release:
            return prepare_release(path, chunks)
        if args.embeddings or args.verify_embeddings:
            if args.verify_embeddings and (path / "manifest.json").is_file():
                api_key, model = None, read_embedding_manifest(path)["model"]
            else:
                api_key, model = embedding_settings("doc", require_key=args.embeddings)
            return check_embeddings(
                path, chunks, model, args.embeddings, api_key, args.limit
            )
    except EmbeddingError as error:
        print(error)
        return 1
    save_index(INDEX_PATH, build_bm25(chunks))
    print(f"BM25: {len(chunks)} чанков → {INDEX_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
