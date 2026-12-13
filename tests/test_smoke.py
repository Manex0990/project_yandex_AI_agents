"""Smoke-тесты эндпоинтов (W1.1)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import create_app


@pytest.fixture(autouse=True)
def no_live_cycle(monkeypatch, tmp_path):
    """Юнит-тесты веба не гоняют живой цикл и не пишут в боевую память (D-19)."""
    from app.services import chats as chat_store

    def fake_run_cycle(request_text, portfolio=None):
        return {
            "rounds_used": 1,
            "stop_reason": "no_claims",
            "total_tokens": 42,
            "reply": "kind: programs\nround: 1\n\n## СПИСОК\n1. «Тест», Вуз — 227\n",
            "sources": [],
        }

    monkeypatch.setattr("app.orchestrator.run_cycle", fake_run_cycle)
    monkeypatch.setattr(chat_store, "CHATS_DIR", tmp_path / "chats")


def test_health():
    """GET /health возвращает 200 и JSON со статусом ok."""
    app = create_app()
    app.config["TESTING"] = True
    client = app.test_client()

    response = client.get("/health")
    assert response.status_code == 200
    data = response.get_json()
    assert data["status"] == "ok"
    assert "version" in data


def test_chat():
    """GET /chat возвращает 200 и HTML с заголовком чата."""
    app = create_app()
    app.config["TESTING"] = True
    client = app.test_client()

    response = client.get("/chat")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "<h1" in html
    assert "Чат" in html


def test_chat_send():
    """POST /chat/send возвращает 200 и JSON с reply."""
    app = create_app()
    app.config["TESTING"] = True
    client = app.test_client()

    response = client.post("/chat/send", json={"message": "Привет", "session_id": None})
    assert response.status_code == 200
    data = response.get_json()
    assert "reply" in data
    assert "session_id" in data


def test_portfolio():
    """GET /portfolio возвращает 200 и HTML с заголовком портфеля."""
    app = create_app()
    app.config["TESTING"] = True
    client = app.test_client()

    response = client.get("/portfolio")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "<h1" in html
    assert "Портфель" in html


def test_programs():
    """GET /programs возвращает 200 и HTML с заголовком программ."""
    app = create_app()
    app.config["TESTING"] = True
    client = app.test_client()

    response = client.get("/programs")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "<h1" in html
    assert "Подбор" in html
