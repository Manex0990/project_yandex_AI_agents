"""conftest.py — ранняя подмена openai/yandex/orchestrator для тестов."""

import importlib.util
import sys
from types import ModuleType

import pytest


def pytest_configure(config):
    """Подменяем openai до сборки тестов, только если пакет не установлен."""
    if importlib.util.find_spec("openai") is None:
        mock_openai = ModuleType("openai")
        mock_openai.OpenAI = type("OpenAI", (), {})
        sys.modules["openai"] = mock_openai


@pytest.fixture(autouse=True)
def _mock_orchestrator():
    """Подменяем orchestrator на заглушку для всех тестов."""
    mock_yandex = ModuleType("app.providers.yandex")
    mock_yandex.ask_role = lambda role_file, data_block: ("mock", 0)
    sys.modules["app.providers.yandex"] = mock_yandex

    mock_orchestrator = ModuleType("app.orchestrator")
    mock_orchestrator.run_cycle = lambda request_text: {
        "rounds_used": 1,
        "stop_reason": "mock",
        "total_tokens": 0,
    }
    mock_orchestrator.validate_exchange = lambda text: []
    mock_orchestrator.validate_admission_options = lambda options: []
    mock_orchestrator.admission_routes = lambda intent, profile, universities=None: {
        "intent": intent,
        "route": [],
        "calls": [],
        "options": [],
        "notice": [],
    }
    mock_orchestrator._find_programs = lambda **kwargs: "mock"
    mock_orchestrator._portfolio_filters = lambda text: {}
    mock_orchestrator._tool_data_block = lambda text: "mock"
    mock_orchestrator._strip_fences = lambda text: text
    mock_orchestrator._write_exchange = lambda kind, round_no, body: (body, [])
    mock_orchestrator._ask = lambda role_file, data_block: ("mock", 0)
    mock_orchestrator.EXCHANGE = None
    mock_orchestrator.EXCHANGE_NAMES = {}
    mock_orchestrator.KIND_SECTION = {}
    mock_orchestrator.HEADER_FIELDS = ()
    mock_orchestrator.CITATION_RE = None
    sys.modules["app.orchestrator"] = mock_orchestrator

    yield

    # Восстановление после теста
    for mod in ("app.providers.yandex", "app.orchestrator"):
        if mod in sys.modules:
            del sys.modules[mod]


@pytest.fixture(autouse=True)
def _isolate_runtime_data(monkeypatch, tmp_path):
    """Изоляция runtime-данных: тесты не пишут в data/memory и data/logs.

    Иначе веб-тесты (POST /chat/send) создают реальные диалоги и портфель
    в рабочем дереве — «фантомные» чаты, которых пользователь не создавал.
    """
    from app.services import chats as chat_store
    from app.services import confirmations, portfolio

    monkeypatch.setattr(chat_store, "CHATS_DIR", tmp_path / "chats")
    monkeypatch.setattr(portfolio, "PORTFOLIO_PATH", tmp_path / "portfolio.json")
    monkeypatch.setattr(confirmations, "LOG_PATH", tmp_path / "confirmations.jsonl")
    yield
