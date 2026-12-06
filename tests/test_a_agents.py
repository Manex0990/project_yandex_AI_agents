"""test_a_agents.py — реестр A: контракт обмена, промпты, цикл агентов."""

import os
import re
from pathlib import Path

import pytest

from app import config
from app.orchestrator import validate_exchange

REPO_ROOT = Path(__file__).resolve().parents[1]
PROMPTS = REPO_ROOT / "app" / "prompts"


def schema_exchange_examples():
    """Примеры файлов обмена из блоков кода SCHEMA.md (блоки с полем kind)."""
    schema = (REPO_ROOT / "docs" / "SCHEMA.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```[a-z]*\n(.*?)```", schema, flags=re.DOTALL)
    return [block for block in blocks if "kind:" in block]


def role_prompt(role_file):
    """Текст промпт-шаблона роли из app/prompts/."""
    return (PROMPTS / role_file).read_text(encoding="utf-8")


def test_schema_exchange_examples_valid():
    examples = schema_exchange_examples()
    assert examples, "в SCHEMA.md пропал пример файла обмена"
    for example in examples:
        assert validate_exchange(example) == []


def test_broken_exchange_rejected():
    broken = (REPO_ROOT / "tests" / "fixtures" / "exchange_broken.md").read_text(
        encoding="utf-8"
    )
    errors = validate_exchange(broken)
    assert errors, "сломанный пример прошёл валидацию"


def live_client():
    """Клиент Yandex AI Studio для живого прогона; без флага — пропуск."""
    from dotenv import load_dotenv
    from openai import OpenAI

    load_dotenv(REPO_ROOT / ".env")
    api_key = os.environ.get("YANDEX_API_KEY")
    base_url = os.environ.get("YANDEX_BASE_URL")
    model = os.environ.get("YANDEX_MODEL_MAIN")
    if not (api_key and base_url and model):
        pytest.skip("нет ключей подключения в .env — живой прогон недоступен")
    if os.environ.get("RUN_LIVE_API") != "1":
        pytest.skip("живой прогон A1.2: запустите с RUN_LIVE_API=1")
    return OpenAI(api_key=api_key, base_url=base_url), model


@pytest.mark.parametrize(
    "role_file, question",
    [
        (
            "searcher.md",
            "Сдавал информатику на 82, ищу бюджет в Санкт-Петербурге.",
        ),
        (
            "searcher.md",
            "Подойдёт ли программа «прикладная математика» в Москве с баллом 240?",
        ),
        (
            "layer.md",
            "Какие предметы нужны для поступления на «экономику»?",
        ),
    ],
    ids=["searcher-budget", "searcher-program", "layer-subjects"],
)
def test_live_roles_on_real_api(role_file, question):
    """A1.2: короткие вопросы обеим ролям на реальном API (D-02, моков нет)."""
    client, model = live_client()
    answer = client.chat.completions.create(
        model=model,
        max_tokens=config.MAX_TOKENS,
        messages=[
            {"role": "system", "content": role_prompt(role_file)},
            {"role": "user", "content": question},
        ],
    ).choices[0].message.content
    assert answer and answer.strip(), f"{role_file}: пустой ответ модели"
    if role_file == "layer.md":
        assert "данных нет" in answer or "не подтвержд" in answer, (
            "Юрист без чанков обязан ответить честным отказом"
        )


