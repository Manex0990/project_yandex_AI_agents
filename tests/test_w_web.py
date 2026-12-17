"""Тесты веб-слоя: чат (ТЗ 2-1) и экран программ с предупреждениями (ТЗ 2-2, 3-1)."""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import create_app


@pytest.fixture(autouse=True)
def no_live_chat(monkeypatch, tmp_path):
    from app.services import chats as chat_store

    def fake_chat(message, history):
        yield {
            "event": "final",
            "reply": "Ответ консультанта [1].",
            "sources": ["СПбГУ → Правила приёма → с. 12"],
        }

    monkeypatch.setattr("app.orchestrator.chat_events", fake_chat)
    monkeypatch.setattr(chat_store, "CHATS_DIR", tmp_path / "chats")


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


# ---------- ТЗ 3-1: карточки /programs из живого ответа оркестратора (W1.3) ----------


def _live_response(options, notice=None):
    """Подмена ответа admission_routes для страницы /programs."""
    return {
        "intent": "full_match",
        "route": [],
        "calls": [],
        "options": options,
        "notice": notice or [],
    }


def _use_admission_routes(monkeypatch, options, notice=None):
    import sys

    orchestrator = sys.modules["app.orchestrator"]
    monkeypatch.setattr(
        orchestrator,
        "admission_routes",
        lambda *args, **kwargs: _live_response(options, notice),
    )


def _option(**overrides):
    """Вариант ответа admission_routes (SCHEMA.md, раздел 9) для тестов."""
    base = {
        "program": "Прикладная информатика",
        "university": "Вуз из корпуса",
        "competition": "общий",
        "conditions": "расчёт по баллам ЕГЭ и ИД; условия проверит Юрист",
        "confirmation": "confirmed",
        "sources": ["https://example.org/program.pdf#page=12"],
        "score": {"total": 245, "breakdown": []},
        "ranking": None,
        "cost": None,
    }
    base.update(overrides)
    return base


def test_programs_page_renders_live_cards(client, monkeypatch):
    """W1.3: карточки /programs собираются из живого ответа admission_routes."""
    _use_admission_routes(monkeypatch, [_option()])
    response = client.get("/programs")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Прикладная информатика" in html
    assert "Вуз из корпуса" in html
    assert "Расчёт баллов (ЕГЭ и ИД): 245" in html
    assert 'id="program-filters"' in html
    assert "Демо-данные" not in html


def test_programs_vuz_in_corpus_has_no_badge(client, monkeypatch):
    """W1.3: вуз из корпуса — бейджей предупреждений нет."""
    _use_admission_routes(monkeypatch, [_option()])
    html = client.get("/programs").get_data(as_text=True)
    assert "Условия не проверены" not in html
    assert "Коэффициент ИД не подтверждён" not in html


def test_programs_vuz_outside_corpus_shows_coefficient_badge(client, monkeypatch):
    """W1.3: вуз вне корпуса — бейдж «коэффициент не подтверждён»."""
    option = _option(
        university="Вуз вне корпуса",
        confirmation="unknown",
        conditions="коэффициент не подтверждён; расчёт по баллам ЕГЭ и ИД",
    )
    _use_admission_routes(monkeypatch, [option])
    html = client.get("/programs").get_data(as_text=True)
    toggle = html.split('<input id="show-conditions"', 1)[1].split(">", 1)[0]
    assert 'type="checkbox"' in toggle and "checked" not in toggle
    assert "Предупреждения" in html
    assert "коэффициент не подтверждён; расчёт" not in html
    assert "Коэффициент ИД не подтверждён" in html
    assert "Условия не проверены" in html


def test_programs_empty_live_response_shows_data_missing(client, monkeypatch):
    """Пустой живой ответ → «Данных нет», без пустых блоков."""
    _use_admission_routes(monkeypatch, [])
    response = client.get("/programs")
    assert response.status_code == 200
    assert "Данных нет" in response.get_data(as_text=True)


def test_option_to_card_maps_fields_without_guessing():
    """_option_to_card переносит поля варианта; нет данных — None, не догадка."""
    from app.routes.programs import _option_to_card

    card = _option_to_card(
        _option(
            competition="платное",
            conditions="коэффициент не подтверждён; платное обучение",
            confirmation="unknown",
            sources=["https://ege.hse.ru/rating/2025/2/all/"],
            score={"total": None, "breakdown": []},
            cost={"year": "2026", "rub": 300000},
        )
    )
    assert card["name"] == "Прикладная информатика"
    assert card["category"] is None
    assert card["chance"] is None
    assert card["cost"] == 300000
    assert card["conditions_unverified"] is True
    assert card["id_coeff_unverified"] is True
    assert card["sources"][0]["url"].startswith("https://ege.hse.ru")


def test_program_card_template_shows_no_data_for_unknown_category():
    """Шаблон рендерит «Данных нет» когда category=None."""
    from pathlib import Path

    from flask import Flask, render_template_string

    card_path = (
        Path(__file__).resolve().parents[1] / "app" / "templates" / "program_card.html"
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
        html = render_template_string(template_text, program=program, index=1)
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


def test_chat_send_handles_orchestrator_error(client, monkeypatch):
    """POST /chat/send возвращает понятное сообщение при сбое оркестратора."""

    def fail(message, history):
        raise RuntimeError("API недоступен")

    monkeypatch.setattr("app.orchestrator.chat_events", fail)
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

    monkeypatch.setattr(
        chat_store,
        "list_dialogs",
        lambda: [
            {
                "id": "sess_1",
                "name": "Тест",
                "created_at": "2026-12-07T00:00:00+00:00",
                "updated_at": "2026-12-07T00:00:00+00:00",
            },
        ],
    )

    response = client.get("/chat/sessions")
    assert response.status_code == 200
    data = response.get_json()
    assert "sessions" in data
    assert len(data["sessions"]) == 1
    assert data["sessions"][0]["id"] == "sess_1"


# ---------- ТЗ 3-2: кнопки подтверждения (W1.4) ----------


def _valid_portfolio():
    """Пример валидного портфеля из fixtures (SCHEMA.md, раздел 3)."""
    import json
    from pathlib import Path

    path = (
        Path(__file__).resolve().parents[1]
        / "tests"
        / "fixtures"
        / "portfolio_example.json"
    )
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def isolated_memory(monkeypatch, tmp_path):
    """Изолирует портфель, журнал подтверждений и диалоги в tmp_path."""
    from app.services import chats as chat_store
    from app.services import confirmations, portfolio

    monkeypatch.setattr(portfolio, "PORTFOLIO_PATH", tmp_path / "portfolio.json")
    monkeypatch.setattr(confirmations, "LOG_PATH", tmp_path / "confirmations.jsonl")
    monkeypatch.setattr(chat_store, "CHATS_DIR", tmp_path / "chats")
    return tmp_path


def test_portfolio_page_has_confirmation_buttons(client):
    """W1.4 (UI): на странице портфеля — кнопки сохранения и удаления с эндпоинтами."""
    html = client.get("/portfolio").get_data(as_text=True)
    assert 'id="save-portfolio-btn"' in html
    assert 'id="delete-portfolio-btn"' in html
    assert 'data-endpoint="/portfolio"' in html
    assert 'data-endpoint="/portfolio/delete"' in html
    assert 'id="portfolio-data"' in html


def test_portfolio_switches_from_first_edit_to_overview(client, isolated_memory):
    html = client.get("/portfolio").get_data(as_text=True)
    assert 'id="portfolio-editor" data-mode="edit"' in html
    assert 'id="edit-portfolio-btn"' not in html
    profile = _valid_portfolio()
    profile["direction"] = "Прикладная информатика"
    profile["cities"] = ["Москва", "Казань"]
    profile["city"] = "Москва"
    profile["olympiads"] = [{"name": "Олимпиада по физике", "result": "Призёр"}]
    response = client.post("/portfolio", json={"portfolio": profile, "confirmed": True})
    assert response.status_code == 400
    profile["olympiads"][0]["profile"] = "физика"
    response = client.post("/portfolio", json={"portfolio": profile, "confirmed": True})
    assert response.status_code == 200
    html = client.get("/portfolio").get_data(as_text=True)
    assert 'id="portfolio-editor" data-mode="view"' in html
    assert 'id="edit-portfolio-btn"' in html and 'id="cancel-portfolio-btn"' in html
    assert html.count('class="portfolio-title"') == 4
    assert "<dd>Прикладная информатика</dd>" in html
    assert "<dd>Москва, Казань</dd>" in html
    assert html.count('class="city-choice"') == 2
    assert "<span>Олимпиада по физике · физика</span>" in html
    assert "Заполните профиль" not in html


def test_chat_page_has_clear_dialog_button(client):
    """W1.4 (UI): на странице чата — кнопка очистки диалога."""
    html = client.get("/chat").get_data(as_text=True)
    assert 'id="clear-dialog-btn"' in html
    assert 'data-endpoint="/chat/dialog/delete"' in html


def test_save_portfolio_without_flag_rejected(client, isolated_memory):
    """W1.4: запрос без флага подтверждения отклоняется (428), файл не создаётся."""
    response = client.post("/portfolio", json={"portfolio": _valid_portfolio()})
    assert response.status_code == 428
    assert response.get_json()["error"] == "confirmation_required"
    assert not (isolated_memory / "portfolio.json").exists()


def test_save_portfolio_string_flag_rejected(client, isolated_memory):
    """W1.4: флаг-строка «true» не является подтверждением — отклоняется (428)."""
    response = client.post(
        "/portfolio",
        json={"portfolio": _valid_portfolio(), "confirmed": "true"},
    )
    assert response.status_code == 428
    assert not (isolated_memory / "portfolio.json").exists()


def test_save_portfolio_with_flag_succeeds(client, isolated_memory):
    """W1.4: запрос с confirmed=true сохраняет портфель."""
    response = client.post(
        "/portfolio",
        json={"portfolio": _valid_portfolio(), "confirmed": True},
    )
    assert response.status_code == 200
    assert response.get_json()["status"] == "saved"
    assert (isolated_memory / "portfolio.json").exists()


def test_delete_portfolio_without_flag_rejected(client, isolated_memory):
    """W1.4: удаление без флага отклоняется, сохранённый файл остаётся."""
    from app.services import portfolio

    portfolio.write_portfolio(_valid_portfolio(), confirmed=True)
    response = client.post("/portfolio/delete", json={})
    assert response.status_code == 428
    assert (isolated_memory / "portfolio.json").exists()


def test_delete_portfolio_with_flag_succeeds(client, isolated_memory):
    """W1.4: удаление с confirmed=true выполняется, файл исчезает."""
    from app.services import portfolio

    portfolio.write_portfolio(_valid_portfolio(), confirmed=True)
    response = client.post("/portfolio/delete", json={"confirmed": True})
    assert response.status_code == 200
    assert not (isolated_memory / "portfolio.json").exists()


def test_delete_dialog_without_flag_rejected(client, isolated_memory):
    """W1.4: очистка диалога без флага отклоняется, диалог остаётся."""
    from app.services import chats as chat_store

    dialog_id = chat_store.create_dialog()
    response = client.post("/chat/dialog/delete", json={"session_id": dialog_id})
    assert response.status_code == 428
    assert chat_store.read_dialog(dialog_id)["id"] == dialog_id


def test_delete_dialog_with_flag_succeeds(client, isolated_memory):
    """W1.4: очистка диалога с confirmed=true выполняется, диалог исчезает."""
    from app.services import chats as chat_store

    dialog_id = chat_store.create_dialog()
    response = client.post(
        "/chat/dialog/delete",
        json={"session_id": dialog_id, "confirmed": True},
    )
    assert response.status_code == 200
    with pytest.raises(FileNotFoundError):
        chat_store.read_dialog(dialog_id)


def test_forged_flag_via_direct_http_rejected(client, isolated_memory):
    """W1.4: подделка флага прямым HTTP (confirmed=1) отклоняется."""
    response = client.post(
        "/portfolio",
        json={"portfolio": _valid_portfolio(), "confirmed": 1},
    )
    assert response.status_code == 428
    assert not (isolated_memory / "portfolio.json").exists()


def test_portfolio_page_has_input_form(client):
    """ТЗ 3-4: на странице портфеля есть форма ввода данных профиля."""
    html = client.get("/portfolio").get_data(as_text=True)
    assert 'id="portfolio-editor"' in html
    assert 'id="portfolio-city"' in html
    assert 'id="portfolio-direction"' in html
    assert 'id="portfolio-budget"' in html
    assert 'id="achievement-rows"' in html
    assert 'id="add-achievement-row"' in html
    assert 'id="add-ege-row"' in html
    assert 'id="add-olympiad-row"' in html
    assert 'id="ege-subject-options"' in html


def test_chat_dialog_named_from_first_message(client):
    """Диалог получает имя из первого сообщения — чаты различимы в списке."""
    response = client.post(
        "/chat/send",
        json={"message": "Хочу на бюджет по информатике в СПбГУ", "session_id": None},
    )
    assert response.status_code == 200
    session_id = response.get_json()["session_id"]
    sessions = client.get("/chat/sessions").get_json()["sessions"]
    titles = {item["id"]: item["title"] for item in sessions}
    assert titles[session_id] == "Хочу на бюджет по информатике в СПбГУ"


def test_chat_sources_are_object_views_of_citation_strings(client):
    """API отдаёт источники объектами для чипов, в диалоге — строки (SCHEMA §4)."""
    from app.services import chats as chat_store

    data = client.post(
        "/chat/send", json={"message": "Источники", "session_id": None}
    ).get_json()
    source = data["sources"][0]
    assert source["university"] == "СПбГУ"
    assert source["page"] == "с. 12"
    session_id = data["session_id"]
    stored = chat_store.read_dialog(session_id)["messages"][-1]["sources"]
    assert stored == ["СПбГУ → Правила приёма → с. 12"], "в диалоге строка-цитата"


def test_chat_page_renders_history_with_source_chips(client):
    """GET /chat?session_id= показывает историю и чипы источников."""
    session_id = client.post(
        "/chat/send", json={"message": "Сохранить историю", "session_id": None}
    ).get_json()["session_id"]
    html = client.get(f"/chat?session_id={session_id}").get_data(as_text=True)
    assert "Сохранить историю" in html
    assert 'data-university="СПбГУ"' in html
    assert 'data-page="с. 12"' in html


def test_chat_send_unknown_session_starts_new_dialog(client):
    """Незнакомый session_id не подставляется: создаётся новый диалог."""
    response = client.post(
        "/chat/send",
        json={"message": "Новая сессия", "session_id": "несуществующий"},
    )
    session_id = response.get_json()["session_id"]
    assert session_id != "несуществующий"
    ids = {item["id"] for item in client.get("/chat/sessions").get_json()["sessions"]}
    assert session_id in ids


def test_chat_title_truncated_for_long_message(client):
    """Длинное сообщение обрезается в имени диалога до ~48 символов с многоточием."""
    message = (
        "Очень длинное сообщение абитуриента про поступление "
        "и подбор программ на бюджет"
    )
    session_id = client.post(
        "/chat/send", json={"message": message, "session_id": None}
    ).get_json()["session_id"]
    sessions = client.get("/chat/sessions").get_json()["sessions"]
    title = next(item["title"] for item in sessions if item["id"] == session_id)
    assert len(title) < len(message)
    assert title.endswith("…")


def test_delete_dialog_missing_returns_404(client, monkeypatch):
    """Удаление несуществующего диалога с флагом — 404 dialog_not_found."""
    response = client.post(
        "/chat/dialog/delete", json={"session_id": "нет такого", "confirmed": True}
    )
    assert response.status_code == 404
    assert response.get_json()["error"] == "dialog_not_found"


def test_save_portfolio_invalid_data_returns_400(client, isolated_memory):
    """W1.4: невалидный портфель с флагом — 400 и текст ошибки валидатора."""
    response = client.post(
        "/portfolio",
        json={"portfolio": {"ege_scores": "не объект"}, "confirmed": True},
    )
    assert response.status_code == 400
    assert "ege_scores" in response.get_json()["error"]


def test_portfolio_page_shows_saved_profile(client, isolated_memory):
    """GET /portfolio после сохранения показывает сохранённые значения."""
    from app.services import portfolio

    saved = _valid_portfolio()
    saved["city"] = "Казань"
    portfolio.write_portfolio(saved, confirmed=True)
    html = client.get("/portfolio").get_data(as_text=True)
    assert "Казань" in html


def test_programs_filtered_note_when_profile_matches_nothing(client, monkeypatch):
    """W1.3: пустой подбор по фильтрам профиля — повтор без фильтров и пометка."""
    import sys

    orchestrator = sys.modules["app.orchestrator"]
    calls = []

    def fake_routes(intent, profile, universities=None):
        calls.append(dict(profile))
        if profile:
            return _live_response([])
        return _live_response([_option()])

    monkeypatch.setattr(orchestrator, "admission_routes", fake_routes)
    monkeypatch.setattr(
        "app.services.portfolio.read_portfolio",
        lambda: {"city": "Осака", "direction": "информатика"},
    )
    html = client.get("/programs").get_data(as_text=True)
    assert "совпадений не нашлось" in html
    assert len(calls) == 2 and calls[0] and not calls[1]


def test_programs_deduplicates_same_program_cards(client, monkeypatch):
    """W1.3: дубли варианта (вуз, программа, конкурс) — одна карточка."""
    import sys

    orchestrator = sys.modules["app.orchestrator"]
    option = _option()
    monkeypatch.setattr(
        orchestrator,
        "admission_routes",
        lambda *args, **kwargs: _live_response([option, dict(option)]),
    )
    html = client.get("/programs").get_data(as_text=True)
    assert html.count("Прикладная информатика") == 1


def test_programs_show_tuition_from_catalog(client, monkeypatch):
    """W1.3: цена платного обучения — тариф 2026 или историческая (D-44/D-22)."""
    import sys

    orchestrator = sys.modules["app.orchestrator"]
    current = _option(
        program="Тариф 2026",
        cost={"year": 2026, "rub": 350000, "basis": "current"},
    )
    historical = _option(
        program="Историческая цена",
        cost={"year": 2024, "rub": 210000, "basis": "historical"},
    )
    monkeypatch.setattr(
        orchestrator,
        "admission_routes",
        lambda *args, **kwargs: _live_response([current, historical]),
    )
    html = client.get("/programs").get_data(as_text=True)
    assert "350000 ₽" in html and "официальный тариф 2026 года" in html
    assert "210000 ₽" in html and "архивная цена 2024 года" in html


def test_chat_send_stream_sse(client, monkeypatch):
    """JSON и SSE сохраняют один и тот же ответ, без таблиц."""
    from app.services import chats

    def stream(message, history):
        yield {"event": "status", "agent": "Юрист", "text": "сверяет документы…"}
        yield {"event": "delta", "agent": "Подборщик", "text": "Условие"}
        yield {
            "event": "final",
            "reply": "Условие уточнено [1].",
            "sources": ["СПбГУ → Правила → стр. 1"],
        }

    monkeypatch.setattr("app.orchestrator.chat_events", stream)
    response = client.post("/chat/send", json={"message": "Вопрос", "stream": True})
    assert response.mimetype == "text/event-stream"
    events = [
        json.loads(line[6:])
        for line in response.get_data(as_text=True).splitlines()
        if line.startswith("data: ")
    ]
    assert [event["event"] for event in events] == [
        "session",
        "status",
        "delta",
        "final",
    ]
    final = events[-1]
    assert set(final) == {"event", "session_id", "reply", "sources"}
    assert final["session_id"] == events[0]["session_id"]
    assert final["reply"] == "Условие уточнено."
    assert final["sources"][0]["page"] == "стр. 1"
    dialog = chats.read_dialog(final["session_id"])
    assert [m["text"] for m in dialog["messages"]] == ["Вопрос", final["reply"]]
    assert dialog["messages"][-1]["sources"] == ["СПбГУ → Правила → стр. 1"]


def test_chat_history_is_local_to_session(client, monkeypatch):
    histories = []

    def respond(message, history):
        histories.append([item["text"] for item in history])
        yield {"event": "final", "reply": "Ответ", "sources": []}

    monkeypatch.setattr("app.orchestrator.chat_events", respond)
    first = client.post("/chat/send", json={"message": "ГТО в СПбГУ?"}).get_json()
    client.post(
        "/chat/send",
        json={"message": "А в МЭИ?", "session_id": first["session_id"]},
    )
    client.post("/chat/send", json={"message": "Привет"})
    assert histories == [[], ["ГТО в СПбГУ?", "Ответ"], []]


def test_chat_stream_failure_does_not_expose_provider_error(client, monkeypatch):
    def fail(message, history):
        raise RuntimeError("private-provider-details")

    monkeypatch.setattr("app.orchestrator.chat_events", fail)
    response = client.post("/chat/send", json={"message": "Привет", "stream": True})
    body = response.get_data(as_text=True)
    assert '"event": "final"' in body and "Модель недоступна" in body
    assert "private-provider-details" not in body


def test_programs_show_tariff_range_and_missing_price(client, monkeypatch):
    tariffs = [
        dict(
            code="03.03.02",
            name=name,
            rub=amount,
            url="https://example.org/fees.pdf#page=3",
        )
        for name, amount in [("Оптика", 310000), ("Астрофизика", 330000)]
    ]
    _use_admission_routes(
        monkeypatch,
        [
            _option(
                program="Физика",
                cost=dict(year=2026, basis="current", rub=None, tariffs=tariffs),
            ),
            _option(program="Нет цены"),
        ],
    )
    html = client.get("/programs").get_data(as_text=True)
    assert "310000–330000 ₽" in html and "тарифы 2026 года" in html
    assert "Оптика" in html and "Астрофизика" in html and "fees.pdf#page=3" in html
    assert "undefined" not in html and "None ₽" not in html
    assert 'metric-value empty">Данных нет' in html


def test_programs_reuse_selection_until_profile_changes(client, monkeypatch):
    profile = {"city": "Москва"}
    calls = []

    def select(intent, current):
        calls.append(current["city"])
        return _live_response([_option(program=current["city"])])

    monkeypatch.setattr("app.services.portfolio.read_portfolio", lambda: dict(profile))
    monkeypatch.setattr("app.orchestrator.admission_routes", select)
    first = client.get("/programs").get_data(as_text=True)
    second = client.get("/programs").get_data(as_text=True)
    assert 'id="programs-loading"' in first and 'id="programs-loading"' not in second
    assert "Москва" in second and calls == ["Москва"]
    profile["city"] = "Казань"
    assert "Казань" in client.get("/programs").get_data(as_text=True)
    assert calls == ["Москва", "Казань"]


def test_plain_chat_reply_keeps_sources_scores_and_codes(client, monkeypatch):
    from app.services import chats

    def stream(message, history):
        yield {
            "event": "final",
            "reply": (
                "### **Поступление**\n\n1. *Физика* — 80 [1].\n"
                "2) Код 09.03.01.\n[1] [2]"
            ),
            "sources": ["Вуз → Правила → с. 2", "Вуз → Приказ → с. 5"],
        }

    monkeypatch.setattr("app.orchestrator.chat_events", stream)
    question = "**Мой вопрос** [1]"
    data = client.post("/chat/send", json={"message": question}).get_json()
    assert data["reply"] == "Поступление\n\nФизика — 80.\nКод 09.03.01."
    assert len(data["sources"]) == 2
    messages = chats.read_dialog(data["session_id"])["messages"]
    assert messages[0]["text"] == question
    assert messages[1]["text"] == data["reply"]


def test_history_formats_only_assistant_text(client):
    from app.services import chats

    dialog = chats.create_dialog()
    chats.append_message(dialog, "user", "**ЕГЭ** [1]")
    old = "Баллы за _ГТО_ [2] — 5. Стоимость 2 * 300 000 ₽."
    chats.append_message(dialog, "assistant", old, ["Вуз → Правила → с. 2"])
    html = client.get(f"/chat?session_id={dialog}").get_data(as_text=True)
    assert "**ЕГЭ** [1]" in html
    assert "Баллы за ГТО — 5. Стоимость 2 * 300 000 ₽." in html
    assert 'data-page="с. 2"' in html
    assert chats.read_dialog(dialog)["messages"][-1]["text"] == old


def test_chat_table_survives_reload_and_keeps_first_row(client, monkeypatch):
    def stream(message, history):
        yield {
            "event": "final",
            "reply": (
                "kind: programs\nround: 1\n\n## СПИСОК\n"
                "Физика | Вуз А | 85 | надёжные\n"
                "Химия | Вуз Б | 86 | средние\n\n"
                "## ТАКЖЕ РАССМОТРИТЕ\n"
                "| **Программа** | Вуз | Цена | Год |\n"
                "| --- | --- | --- | --- |\n"
                "| Дизайн | Вуз В | 300 000 ₽ | 2026 |\n\n"
                "Ориентир по статистике [1]."
            ),
            "sources": ["Вуз → Правила → с. 2"],
        }

    monkeypatch.setattr("app.orchestrator.chat_events", stream)
    data = client.post("/chat/send", json={"message": "Сравни"}).get_json()
    assert data["blocks"][0]["rows"][0][0] == "Физика"
    assert data["blocks"][2]["columns"] == ["Программа", "Вуз", "Цена", "Год"]
    html = client.get(f"/chat?session_id={data['session_id']}").get_data(as_text=True)
    assert html.count('class="chat-programs"') == 2
    assert "<td>Физика</td>" in html and "<td>300 000 ₽</td>" in html
    assert "Ориентир по статистике." in html and 'data-page="с. 2"' in html
    assert "kind: programs" not in html and "**Программа**" not in html


def test_bvi_note_does_not_change_general_chance(monkeypatch):
    from app import orchestrator
    from app.routes import programs

    option = {
        "university": 'Национальный исследовательский университет "МЭИ"',
        "program": "Информатика и вычислительная техника",
        "competition": "общий",
        "ranking": {"category": "амбициозные"},
    }
    monkeypatch.setattr(
        orchestrator, "admission_routes", lambda *_: {"options": [option]}
    )
    profile = {"olympiads": [{"name": "Шаг в Будущее", "result": "Призер"}]}
    assert not programs._bvi_notes(profile)
    profile["olympiads"][0]["profile"] = "история"
    assert not programs._bvi_notes(profile)
    profile["olympiads"][0]["profile"] = "математика"
    card = programs._selection(profile)["programs"][0]
    assert card["category"] == "bvi_possible"
    assert card["chance"] == "амбициозные"
    assert "75 баллов" in card["bvi_notes"][0]["text"]
    assert any(url.endswith("#page=87") for url in card["bvi_notes"][0]["links"])
    for name in ("Олимпиада школьников «Шаг в будущее»", '"Шаг в будущее"'):
        diploma = {"name": name, "profile": "математика", "result": "Призёр"}
        assert programs._bvi_notes({"olympiads": [diploma]}) == programs._bvi_notes(
            profile
        )
    for name, result in [("Шаг", "Призёр"), ("Шаг в будущее", "Участник")]:
        other = {
            "olympiads": [{"name": name, "profile": "математика", "result": result}]
        }
        assert programs._selection(other)["programs"][0]["category"] == "ambitious"
    assert not programs._bvi_notes({**profile, "campaign": 2025})
    assert not programs._selection({})["programs"][0]["bvi_notes"]


def test_possible_bvi_priority_and_badge():
    from flask import render_template

    from app import create_app
    from app.routes.programs import _sort_cards

    ambitious = {"category": "ambitious"}
    bvi = {
        "category": "bvi_possible",
        "chance": "амбициозные",
        "bvi_notes": [{"text": "Условия", "links": []}],
    }
    medium = {"category": "medium"}
    reliable = {"category": "reliable"}
    unknown = {"category": None}
    cards = _sort_cards([unknown, ambitious, bvi, medium, reliable])
    assert cards == [bvi, reliable, medium, ambitious, unknown]
    with create_app().app_context():
        html = render_template("program_card.html", program=bvi, index=3)
        ordinary = render_template("program_card.html", program=ambitious, index=4)
    assert "Возможно БВИ" in html and "Амбициозная" not in html
    assert html.index("<details") < html.index("амбициозные")
    assert 'data-category="bvi_possible"' in html
    assert 'data-category="ambitious"' in ordinary
    assert "badge-bvi" not in ordinary
