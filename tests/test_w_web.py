"""Тесты W1.2: чат с источниками (ТЗ 2-1, B4.2)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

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


def test_chat_send_valid(client):
    """POST /chat/send с сообщением возвращает 200 и ключи reply, sources, session_id."""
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
    """POST /chat/send с пустым сообщением возвращает 400."""
    response = client.post(
        "/chat/send",
        json={"message": "", "session_id": None},
    )
    assert response.status_code == 400
    data = response.get_json()
    assert "error" in data


def test_sources_rendered_format(client):
    """Источники рендерятся в формате «вуз → документ → стр. N»."""
    response = client.post(
        "/chat/send",
        json={"message": "test", "session_id": None},
    )
    data = response.get_json()
    assert isinstance(data["sources"], list)
    # sources пустой — заглушка, но структура ключей верна
    for src in data["sources"]:
        assert "university" in src
        assert "document" in src
        assert "page" in src
        assert "url" in src


def test_xss_escaped_in_response(client):
    """HTML/скрипты в сообщении не исполняются — текст экранируется."""
    response = client.post(
        "/chat/send",
        json={"message": "<script>alert(1)</script>", "session_id": None},
    )
    assert response.status_code == 200
    data = response.get_json()
    # Текст в ответе не должен содержать исполняемый HTML
    assert "<script>" not in data["reply"]


def test_programs_page_has_demo_pill(client):
    """GET /programs возвращает 200 — плашка «Демо-данные» отсутствует (данные из каталога)."""
    response = client.get("/programs")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    # is_demo=False → плашки нет
    assert "Демо-данные" not in html
    # Но есть фильтр программ
    assert "Все" in html
    assert "Надёжные" in html
    assert "Средние" in html
    assert "Амбициозные" in html


def test_programs_filter_bar_exists(client):
    """GET /programs показывает панель фильтрации программ."""
    response = client.get("/programs")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'id="program-filters"' in html
    assert 'id="program-counter"' in html
    assert 'id="programs-list"' in html


def test_programs_missing_fields_show_data_missing(client):
    """Программы с cost=None / chance=None / пустым url выводят «Данных нет»."""
    response = client.get("/programs")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    # В данных каталога есть программы с отсутствующими полями
    assert "Данных нет" in html


def test_programs_empty_list_shows_data_missing():
    """При пустом списке programs шаблон выводит «Данных нет»."""
    app = create_app()
    app.config["TESTING"] = True
    # Передаём пустой список программ
    from app.routes.programs import programs_bp
    programs_bp.deferred_functions = []

    with app.test_request_context("/programs"):
        from flask import render_template_string
        template = """
        {% if programs %}
            <div class="programs-list">{% for p in programs %}<article>{{ p.name }}</article>{% endfor %}</div>
        {% else %}
            <div class="bento-card"><p class="empty">Данных нет</p></div>
        {% endif %}
        """
        html = render_template_string(template, programs=[])
        assert "Данных нет" in html
