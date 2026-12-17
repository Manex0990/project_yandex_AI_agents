"""test_providers.py — клиенты Yandex AI Studio: юнит-проверки без сети (D-02)."""

import pytest

from app.providers import embeddings, yandex


@pytest.mark.parametrize(
    "model, expected",
    [
        ("glm-5.4", {"reasoning_effort": "low"}),
        ("glm-5.4/latest", {"reasoning_effort": "low"}),
        ("deepseek-v4.1-flash", {}),
        ("yandexgpt-lite", {}),
    ],
)
def test_reasoning_only_for_glm(model, expected):
    assert yandex._reasoning_options(f"gpt://folder/{model}") == expected


def test_ask_role_requires_env(monkeypatch, tmp_path):
    """Без ключей и base_url в окружении — понятный RuntimeError, не падение openai."""
    monkeypatch.setattr(yandex, "REPO_ROOT", tmp_path)
    for key in (
        "YANDEX_API_KEY",
        "YANDEX_BASE_URL",
        "YANDEX_MODEL_MAIN",
        "YANDEX_MODEL_DRAFT",
    ):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(RuntimeError, match="нет подключения"):
        yandex.ask_role("layer.md", "данные")


def test_embedding_settings_requires_model_uri(monkeypatch):
    """Чужой или отсутствующий URI модели v2 — EmbeddingError с именем переменной."""
    monkeypatch.setattr(embeddings, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("YANDEX_EMBED_DOC_URI", raising=False)
    monkeypatch.setenv("YANDEX_API_KEY", "key")
    with pytest.raises(embeddings.EmbeddingError, match="YANDEX_EMBED_DOC_URI"):
        embeddings.embedding_settings("doc")


def test_embedding_settings_requires_key(monkeypatch):
    """Модель v2 задана, ключа нет — EmbeddingError (ключ только в .env)."""
    monkeypatch.setattr(embeddings, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("YANDEX_API_KEY", raising=False)
    monkeypatch.setenv(
        "YANDEX_EMBED_DOC_URI", "emb://folder/text-embeddings-v2-doc/latest"
    )
    with pytest.raises(embeddings.EmbeddingError, match="YANDEX_API_KEY"):
        embeddings.embedding_settings("doc")


def test_embedding_settings_accepts_release_uri(monkeypatch):
    """Корректный URI v2-doc и ключ возвращаются парой."""
    monkeypatch.setattr(embeddings, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("YANDEX_API_KEY", "key")
    monkeypatch.setenv(
        "YANDEX_EMBED_DOC_URI", "emb://folder/text-embeddings-v2-doc/latest"
    )
    api_key, model = embeddings.embedding_settings("doc")
    assert api_key == "key" and model.endswith("text-embeddings-v2-doc/latest")


def test_embed_retries_on_connection_error(monkeypatch):
    """Сбой соединения — RetryableEmbeddingError (ретраи допустимы)."""
    from urllib.error import URLError

    def fail(*args, **kwargs):
        raise URLError("соединение сброшено")

    monkeypatch.setattr(embeddings, "urlopen", fail)
    with pytest.raises(embeddings.RetryableEmbeddingError, match="Сбой соединения"):
        embeddings.embed("key", b"payload")


def test_embed_marks_http_429_as_retryable(monkeypatch):
    """HTTP 429 (лимит запросов) — RetryableEmbeddingError."""
    from urllib.error import HTTPError

    def fail(*args, **kwargs):
        raise HTTPError("url", 429, "too many", None, None)

    monkeypatch.setattr(embeddings, "urlopen", fail)
    with pytest.raises(embeddings.RetryableEmbeddingError, match="429"):
        embeddings.embed("key", b"payload")


def test_embed_marks_http_403_as_fatal(monkeypatch):
    """HTTP 403 (неверный ключ) — не ретраится."""
    from urllib.error import HTTPError

    def fail(*args, **kwargs):
        raise HTTPError("url", 403, "forbidden", None, None)

    monkeypatch.setattr(embeddings, "urlopen", fail)
    with pytest.raises(embeddings.EmbeddingError) as error_info:
        embeddings.embed("key", b"payload")
    assert not isinstance(error_info.value, embeddings.RetryableEmbeddingError)


def test_embed_rejects_wrong_vector_size(monkeypatch):
    """Ответ API с вектором не той размерности — EmbeddingError, без записи в кэш."""
    import json as json_module

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json_module.dumps({"embedding": [0.0] * 5}).encode("utf-8")

    monkeypatch.setattr(embeddings, "urlopen", lambda *a, **k: FakeResponse())
    with pytest.raises(embeddings.EmbeddingError, match="размер"):
        embeddings.embed("key", b"payload")
