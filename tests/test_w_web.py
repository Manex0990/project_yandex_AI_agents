"""Тесты веб-слоя: чат (ТЗ 2-1) и экран программ с предупреждениями (ТЗ 2-2, 3-1)."""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import app.routes.programs as programs_module
from app import create_app


@pytest.fixture
def client():
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def test_chat_page_has_form_and_elements(client):
    """GET /chat возвращает 200, форму, кнопку «Новый диалог», блок источников."""
    response = client.get("/chat")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'id="chat-form"' in html
    assert 'id="message-input"' in html
    assert 'id="new-chat-btn"' in html
    assert 'id="sources"' in html
    assert "История диалогов" in html
    assert "Новый диалог" in html


def test_chat_has_confirmation_dialog(client):
    """W1.4 (UI): диалог подтверждения важных действий присутствует на странице."""
    response = client.get("/chat")
    html = response.get_data(as_text=True)
    assert 'id="confirm-modal"' in html
    assert "Подтвердите действие" in html
    assert "Отмена" in html
    assert "Подтвердить" in html


def test_chat_send_valid(client):
    """POST /chat/send возвращает 200 и ключи reply, sources, session_id."""
    response = client.post(
        "/chat/send",
        json={"message": "Проверка теста", "session_id": None},
    )
    assert response.status_code == 200
    data = response.get_json()
    assert "reply" in data
    assert "sources" in data
    assert "session_id" in data
    assert isinstance(data["sources"], list)


def test_chat_send_empty_returns_400(client):
    """POST /chat/send с пустым сообщением возвращает 400 и непустое поле error."""
    response = client.post(
        "/chat/send",
        json={"message": "   ", "session_id": None},
    )
    assert response.status_code == 400
    data = response.get_json()
    assert "error" in data
    assert isinstance(data["error"], str)
    assert len(data["error"]) > 0


def test_sources_rendered_format(client):
    """Каждый источник в ответе имеет ключи university, document, page, url."""
    response = client.post(
        "/chat/send",
        json={"message": "test", "session_id": None},
    )
    data = response.get_json()
    assert isinstance(data["sources"], list)
    for src in data["sources"]:
        assert "university" in src
        assert "document" in src
        assert "page" in src
        assert "url" in src


def test_xss_escaped_in_response(client):
    """HTML/скрипты в сообщении не исполняются в ответе."""
    response = client.post(
        "/chat/send",
        json={"message": "<script>alert(1)</script>", "session_id": None},
    )
    assert response.status_code == 200
    data = response.get_json()
    assert "<script>" not in data["reply"]


def test_programs_page_renders_catalog_and_filters(client):
    """GET /programs рендерит реальный каталог без плашки демо-данных и с фильтрами."""
    response = client.get("/programs")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Демо-данные" not in html
    assert 'id="program-filters"' in html
    assert 'id="program-counter"' in html
    assert 'id="programs-list"' in html
    assert "Все" in html
    assert "Надёжные" in html
    assert "Средние" in html
    assert "Амбициозные" in html
    assert "Данных нет" in html


def test_programs_empty_catalog_shows_data_missing(client, monkeypatch, tmp_path):
    """При отсутствии файла каталога GET /programs выводит «Данных нет»."""
    monkeypatch.setattr(programs_module, "_CATALOG_PATH", tmp_path / "missing.json")

    response = client.get("/programs")
    assert response.status_code == 200
    assert "Данных нет" in response.get_data(as_text=True)


def test_programs_warning_badges_rendered_only_when_true(client, monkeypatch, tmp_path):
    """Бейджи предупреждений и пояснения выводятся только при истинных флагах."""
    catalog_file = tmp_path / "programs.json"
    catalog_file.write_text(
        json.dumps(
            [
                {
                    "university": "Вуз с предупреждениями",
                    "program": "Программа 1",
                    "category": "reliable",
                    "conditions_unverified": True,
                    "id_coeff_unverified": True,
                },
                {
                    "university": "Проверенный вуз",
                    "program": "Программа 2",
                    "category": "medium",
                    "conditions_unverified": False,
                    "id_coeff_unverified": False,
                },
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(programs_module, "_CATALOG_PATH", catalog_file)

    response = client.get("/programs")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert html.count("Условия не проверены") == 1
    assert html.count("Коэффициент ИД не подтверждён") == 1
    assert html.count("На что обратить внимание") == 1


def test_programs_custom_warnings_and_distinct_sources(client, monkeypatch, tmp_path):
    """Пояснения warnings и раздельные источники бюджета/платного рендерятся."""
    b_url = "https://" + "ege.hse.ru/rating/2025/1/all/"
    p_url = "https://" + "ege.hse.ru/rating/2025/2/all/"
    catalog_file = tmp_path / "programs.json"
    catalog_file.write_text(
        json.dumps(
            [
                {
                    "university": "Тестовый университет",
                    "program": "Прикладная математика",
                    "category": "ambitious",
                    "score_basis": "ege_per_subject",
                    "conditions_unverified": True,
                    "warnings": ["Требуется проверка минимального балла по физике"],
                    "admissions": {
                        "2025": {
                            "budget": {
                                "average_score": 88.5,
                                "enrolled": 40,
                                "source": b_url,
                            },
                            "paid": {
                                "average_score": 75.0,
                                "enrolled": 20,
                                "source": p_url,
                            },
                        }
                    },
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(programs_module, "_CATALOG_PATH", catalog_file)

    response = client.get("/programs")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "На что обратить внимание" in html
    assert "Требуется проверка минимального балла по физике" in html
    assert "Мониторинг качества приёма ЕГЭ (2025, бюджет)" in html
    assert "Мониторинг качества приёма ЕГЭ (2025, платное)" in html


def test_normalize_program_category_none_when_missing():
    """_normalize_program ставит None когда category нет в данных."""
    from app.routes.programs import _normalize_program

    raw = {
        "university": "Тестовый вуз",
        "program": "Программа",
        "category": None,
    }
    normalized = _normalize_program(raw)
    assert normalized["category"] is None


def test_program_card_template_shows_no_data_for_unknown_category():
    """Шаблон рендерит «Данных нет» когда category=None."""
    from pathlib import Path

    from flask import Flask, render_template_string

    card_path = (
        Path(__file__).resolve().parents[1]
        / "app" / "templates" / "program_card.html"
    )
    template_text = card_path.read_text(encoding="utf-8")

    program = {
        "university": "Тестовый вуз",
        "name": "Программа без категории",
        "category": None,
        "chance": None,
        "cost": None,
        "conditions": [],
        "sources": [],
        "url": "",
        "conditions_unverified": False,
        "id_coeff_unverified": False,
    }

    app = Flask(__name__)
    with app.app_context():
        html = render_template_string(
            template_text, program=program, index=1
        )
    assert "Данных нет" in html
    assert "Амбициозная" not in html
    assert "Надёжная" not in html
    assert "Средняя" not in html


# ---------- ТЗ 3-1: сервис чатов и вызов оркестратора ----------


def test_chat_service_create_dialog(monkeypatch, tmp_path):
    """Сервис диалогов создаёт диалог и возвращает его id (SCHEMA.md, р. 4)."""
    from app.services import chats as chat_store

    monkeypatch.setattr(chat_store, "CHATS_DIR", tmp_path / "chats")
    dialog_id = chat_store.create_dialog()
    assert isinstance(dialog_id, str)
    assert len(dialog_id) > 0
    dialogs = chat_store.list_dialogs()
    assert any(d["id"] == dialog_id for d in dialogs)


def test_chat_service_add_and_get_messages(monkeypatch, tmp_path):
    """Сервис диалогов сохраняет и возвращает историю сообщений."""
    from app.services import chats as chat_store

    monkeypatch.setattr(chat_store, "CHATS_DIR", tmp_path / "chats")
    citation = "СПбГУ → Правила приёма СПбГУ → с. 12"
    dialog_id = chat_store.create_dialog()
    chat_store.append_message(dialog_id, "user", "Привет")
    chat_store.append_message(dialog_id, "assistant", "Здравствуйте", [citation])

    messages = chat_store.read_dialog(dialog_id)["messages"]
    assert len(messages) == 2
    assert messages[0]["role"] == "user"
    assert messages[0]["text"] == "Привет"
    assert messages[1]["role"] == "assistant"
    assert messages[1]["sources"] == [citation]


def test_chat_send_calls_orchestrator(client):
    """POST /chat/send вызывает run_cycle и возвращает ответ оркестратора."""
    import sys

    mock_result = {
        "rounds_used": 2,
        "stop_reason": "no_claims",
        "total_tokens": 1234,
    }

    def mock_run_cycle(request_text):
        return mock_result

    orchestrator = sys.modules.get("app.orchestrator")
    if orchestrator is not None:
        orchestrator.run_cycle = mock_run_cycle

    response = client.post(
        "/chat/send",
        json={"message": "test orchestrator call", "session_id": None},
    )
    assert response.status_code == 200
    data = response.get_json()
    assert "reply" in data
    assert "session_id" in data
    assert "замечаний" in data["reply"]


def test_chat_send_handles_orchestrator_error(client):
    """POST /chat/send возвращает понятное сообщение при сбое оркестратора."""
    import sys

    def mock_run_cycle_fail(request_text):
        raise RuntimeError("API недоступен")

    orchestrator = sys.modules.get("app.orchestrator")
    if orchestrator is not None:
        orchestrator.run_cycle = mock_run_cycle_fail

    response = client.post(
        "/chat/send",
        json={"message": "test error", "session_id": None},
    )
    assert response.status_code == 200
    data = response.get_json()
    assert "reply" in data
    assert "Модель недоступна" in data["reply"] or "Ошибка" in data["reply"]


def test_chat_sessions_endpoint(client, monkeypatch):
    """GET /chat/sessions возвращает список диалогов из сервиса чатов."""
    from app.services import chats as chat_store

    monkeypatch.setattr(chat_store, "list_dialogs", lambda: [
        {
            "id": "sess_1",
            "name": "Тест",
            "created_at": "2026-12-07T00:00:00+00:00",
            "updated_at": "2026-12-07T00:00:00+00:00",
        },
    ])

    response = client.get("/chat/sessions")
    assert response.status_code == 200
    data = response.get_json()
    assert "sessions" in data
    assert len(data["sessions"]) == 1
    assert data["sessions"][0]["id"] == "sess_1"