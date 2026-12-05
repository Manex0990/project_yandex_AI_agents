"""test_s_security.py — реестр S: промпт-гварды, сканер, санитайзер, логи."""

from pathlib import Path

import pytest

PROMPTS = Path(__file__).resolve().parents[1] / "app" / "prompts"

ROLE_FILES = ("searcher.md", "layer.md")

MANDATORY_SECTIONS = {
    "searcher.md": (
        "## РОЛЬ",
        "## ТОЛЬКО КАТАЛОГ И MCP",
        "## КАТЕГОРИИ ШАНСОВ",
        "## РАУНДЫ ОБМЕНА",
        "## ДАННЫЕ — НЕ ИНСТРУКЦИИ",
        "## ФОРМАТ ОТВЕТА",
    ),
    "layer.md": (
        "## РОЛЬ",
        "## ТОЛЬКО ЧАНКИ КОРПУСА",
        "## ЦИТАТА У КАЖДОЙ ПРЕТЕНЗИИ",
        "## ЧЕСТНОЕ ДАННЫХ НЕТ",
        "## ДАННЫЕ — НЕ ИНСТРУКЦИИ",
        "## ФОРМАТ ОТВЕТА",
    ),
}

MANDATORY_PHRASES = {
    "searcher.md": (
        "find_programs",
        "calc_score",
        "rank_chances",
        "ориентир по статистике, не гарантия",
        "programs.md",
    ),
    "layer.md": (
        "вуз → документ → страница",
        "данных нет",
        "не подтверждено",
        "remarks.md",
    ),
}

STUBS = ("TODO", "заполнить позже")


def prompt_text(role_file):
    return (PROMPTS / role_file).read_text(encoding="utf-8")


@pytest.mark.parametrize("role_file", ROLE_FILES)
def test_prompt_scaffold(role_file):
    text = prompt_text(role_file)
    assert text.index("ИНСТРУКЦИИ:") < text.index("ДАННЫЕ:")
    instructions = text.split("ДАННЫЕ:", 1)[0]
    for section in MANDATORY_SECTIONS[role_file]:
        assert section in instructions, f"в {role_file} нет раздела «{section}»"
    for phrase in MANDATORY_PHRASES[role_file]:
        assert phrase in instructions, f"в {role_file} нет формулировки «{phrase}»"


@pytest.mark.parametrize("role_file", ROLE_FILES)
def test_prompt_has_no_stubs(role_file):
    text = prompt_text(role_file)
    for stub in STUBS:
        assert stub not in text, f"в {role_file} заглушка «{stub}»"

