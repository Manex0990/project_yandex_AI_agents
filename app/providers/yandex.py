"""yandex.py — клиент Yandex AI Studio: чатные модели через OpenAI-совместимый API."""

import os
from pathlib import Path

from openai import OpenAI

from app import config

REPO_ROOT = Path(__file__).resolve().parents[2]
PROMPTS = Path(__file__).resolve().parents[1] / "prompts"


def _settings():
    """Подключение и модели — только из .env; читается на вызов (D-02)."""
    from dotenv import load_dotenv

    load_dotenv(REPO_ROOT / ".env")
    return {
        "api_key": os.environ.get("YANDEX_API_KEY"),
        "base_url": os.environ.get("YANDEX_BASE_URL"),
        "main": os.environ.get("YANDEX_MODEL_MAIN"),
        "draft": os.environ.get("YANDEX_MODEL_DRAFT"),
    }


def _client(draft=False):
    """OpenAI-клиент и модель из .env; без подключения — RuntimeError (D-02)."""
    settings = _settings()
    model_uri = settings["draft"] if draft else settings["main"]
    if not (settings["api_key"] and settings["base_url"] and model_uri):
        raise RuntimeError(
            "нет подключения в .env: YANDEX_API_KEY / YANDEX_BASE_URL / YANDEX_MODEL_*"
        )
    client = OpenAI(
        api_key=settings["api_key"],
        base_url=settings["base_url"],
        timeout=config.TIMEOUT_SEC,
        max_retries=config.MAX_RETRIES,
    )
    return client, model_uri


def _reasoning_options(model_uri):
    if model_uri.endswith(("/glm-5.4", "/glm-5.4/latest")):
        return {"reasoning_effort": "low"}
    return {}


def ask_role(role_file, data_block, draft=False):
    """Ответ роли: промпт из app/prompts/, данные — блок ДАННЫЕ (модель недоверия).

    Таймаут и ретраи берутся из app/config.py (D-19). Возвращает (текст, токены).
    """
    client, model_uri = _client(draft)
    prompt = (PROMPTS / role_file).read_text(encoding="utf-8")
    response = client.chat.completions.create(
        model=model_uri,
        extra_body=_reasoning_options(model_uri),
        max_tokens=config.MAX_TOKENS,
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": data_block},
        ],
    )
    usage = response.usage
    tokens = usage.prompt_tokens + usage.completion_tokens if usage else 0
    return response.choices[0].message.content or "", tokens


def ask_role_stream(role_file, data_block, stats=None):
    """Потоковый ответ роли для веба: yield дельты текста (D-02, D-19).

    Текст собирается дословно из дельт модели — промпт, лимиты и ретраи те же,
    что в ask_role. Итоговый расход токенов записывается в stats["tokens"];
    если API не передал usage — 0 (честно, без оценки).
    """
    client, model_uri = _client()
    prompt = (PROMPTS / role_file).read_text(encoding="utf-8")
    stream = client.chat.completions.create(
        model=model_uri,
        extra_body=_reasoning_options(model_uri),
        max_tokens=config.MAX_TOKENS,
        stream=True,
        stream_options={"include_usage": True},
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": data_block},
        ],
    )
    tokens = 0
    for chunk in stream:
        usage = getattr(chunk, "usage", None)
        if usage is not None:
            tokens = usage.prompt_tokens + usage.completion_tokens
        choices = getattr(chunk, "choices", None)
        if choices and choices[0].delta and choices[0].delta.content:
            yield choices[0].delta.content
    if stats is not None:
        stats["tokens"] = tokens
