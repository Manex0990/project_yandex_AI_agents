"""test_a_agents.py — реестр A: контракт обмена, промпты и цикл агентов."""

import re
from pathlib import Path

from app.orchestrator import validate_exchange

REPO_ROOT = Path(__file__).resolve().parents[1]


def schema_exchange_examples():
    """Примеры файлов обмена из блоков кода SCHEMA.md (блоки с полем kind)."""
    schema = (REPO_ROOT / "docs" / "SCHEMA.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```[a-z]*\n(.*?)```", schema, flags=re.DOTALL)
    return [block for block in blocks if "kind:" in block]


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

