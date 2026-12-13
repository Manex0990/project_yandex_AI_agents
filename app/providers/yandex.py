"""yandex.py — клиент Yandex AI Studio: чатные модели через OpenAI-совместимый API (D-02)."""

import os
from pathlib import Path

from openai import OpenAI

from app import config

REPO_ROOT = Path(__file__).resolve().parents[2]
PROMPTS = Path(__file__).resolve().parents[1] / "prompts"


def _settings():
    """Подключение и модели — только из .env (шаблон .env.example); читается на вызов."""
    from dotenv import load_dotenv

    load_dotenv(REPO_ROOT / ".env")
    return {
        "api_key": os.environ.get("YANDEX_API_KEY"),
        "base_url": os.environ.get("YANDEX_BASE_URL"),
        "main": os.environ.get("YANDEX_MODEL_MAIN"),
        "draft": os.environ.get("YANDEX_MODEL_DRAFT"),
    }


def ask_role(role_file, data_block, draft=False):
    """Ответ роли: промпт из app/prompts/, данные — блок ДАННЫЕ (модель недоверия).

    Таймаут и ретраи берутся из app/config.py (D-19). Возвращает (текст, токены).
    """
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
    prompt = (PROMPTS / role_file).read_text(encoding="utf-8")
    response = client.chat.completions.create(
        model=model_uri,
        max_tokens=config.MAX_TOKENS,
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": data_block},
        ],
    )
    usage = response.usage
    tokens = usage.prompt_tokens + usage.completion_tokens if usage else 0
    return response.choices[0].message.content or "", tokens

