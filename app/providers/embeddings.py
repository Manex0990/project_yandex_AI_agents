import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dotenv import load_dotenv

ENDPOINT = "https://ai.api.cloud.yandex.net/foundationModels/v1/textEmbedding"
DIMENSIONS = 256


class EmbeddingError(RuntimeError):
    pass


class RetryableEmbeddingError(EmbeddingError):
    pass


def embedding_settings(kind, require_key=True):
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    api_key = os.getenv("YANDEX_API_KEY")
    variable = f"YANDEX_EMBED_{kind.upper()}_URI"
    model = os.getenv(variable, "")
    if not model.startswith("emb://") or model.split("/")[3:4] != [
        f"text-embeddings-v2-{kind}"
    ]:
        raise EmbeddingError(f"Укажите URI модели v2-{kind} в {variable}")
    if require_key and not api_key:
        raise EmbeddingError("Заполните переменную YANDEX_API_KEY")
    return api_key, model


def embedding_payload(model, text):
    return json.dumps(
        {"modelUri": model, "text": text}, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")


def embed(api_key, payload):
    request = Request(
        ENDPOINT,
        data=payload,
        headers={
            "Authorization": f"Api-Key {api_key}",
            "Content-Type": "application/json",
            "x-data-logging-enabled": "false",
        },
    )
    try:
        with urlopen(request, timeout=30) as response:
            result = json.load(response)
    except HTTPError as error:
        if error.code in (429, 500, 502, 503, 504):
            msg = f"Yandex AI Studio вернул HTTP {error.code}"
            raise RetryableEmbeddingError(msg) from None
        msg = f"Yandex AI Studio вернул HTTP {error.code}"
        raise EmbeddingError(msg) from None
    except (URLError, TimeoutError, OSError) as error:
        reason = error.reason if isinstance(error, URLError) else error
        raise RetryableEmbeddingError(
            f"Сбой соединения с Yandex AI Studio ({type(reason).__name__})"
        ) from None
    if len(result.get("embedding", ())) != DIMENSIONS:
        raise EmbeddingError("Yandex AI Studio вернул неверный размер вектора")
    return result["embedding"]
