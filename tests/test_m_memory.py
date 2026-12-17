"""test_m_memory.py — реестр M: портфель, подтверждения, память чатов."""

import json
from pathlib import Path

import pytest

from app.services import chats, confirmations, portfolio
from app.services.confirmations import ConfirmationRequired
from app.services.portfolio import validate_portfolio

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"


def portfolio_example():
    """Пример портфеля из tests/fixtures/portfolio_example.json (словарь)."""
    source = (FIXTURES / "portfolio_example.json").read_text(encoding="utf-8")
    return json.loads(source)


def test_portfolio_example_valid():
    assert validate_portfolio(portfolio_example()) == []


def test_portfolio_without_city_and_direction_valid():
    """Город и направление необязательны (D-47): пользователь ищет, куда подходит."""
    data = portfolio_example()
    data.pop("city", None)
    data.pop("direction", None)
    assert validate_portfolio(data) == []
    data.update(city=None, direction=None)
    assert validate_portfolio(data) == []


@pytest.mark.parametrize(
    "mutation",
    [
        lambda data: data["benefits"].append("bonus_points"),
        lambda data: data.update(status="черновик"),
        lambda data: data["ege_scores"].update({"математика": "78"}),
        lambda data: data.update(city=123),
    ],
    ids=["unknown_benefit", "unknown_field", "score_not_int", "city_not_string"],
)
def test_broken_portfolio_rejected(mutation):
    data = portfolio_example()
    mutation(data)
    assert validate_portfolio(data), "сломанный портфель прошёл валидацию"


def test_portfolio_survives_restart(monkeypatch, tmp_path):
    """M1.2: создать → перезапустить → прочитать (файл — единственное хранилище)."""
    path = tmp_path / "portfolio.json"
    log = tmp_path / "confirmations.jsonl"
    monkeypatch.setattr(portfolio, "PORTFOLIO_PATH", path)
    monkeypatch.setattr(confirmations, "LOG_PATH", log)
    data = portfolio_example()
    portfolio.write_portfolio(data, confirmed=True)
    assert portfolio.read_portfolio() == data


def test_portfolio_delete_then_absent(monkeypatch, tmp_path):
    """M1.2: удалить → перезапустить → не читается; повторное удаление — отказ."""
    path = tmp_path / "portfolio.json"
    log = tmp_path / "confirmations.jsonl"
    monkeypatch.setattr(portfolio, "PORTFOLIO_PATH", path)
    monkeypatch.setattr(confirmations, "LOG_PATH", log)
    portfolio.write_portfolio(portfolio_example(), confirmed=True)
    portfolio.delete_portfolio(confirmed=True)
    assert portfolio.read_portfolio() is None
    with pytest.raises(FileNotFoundError):
        portfolio.delete_portfolio(confirmed=True)


def test_write_rejects_invalid_portfolio(monkeypatch, tmp_path):
    """M1.2: невалидные данные не записываются и файл не появляется."""
    path = tmp_path / "portfolio.json"
    log = tmp_path / "confirmations.jsonl"
    monkeypatch.setattr(portfolio, "PORTFOLIO_PATH", path)
    monkeypatch.setattr(confirmations, "LOG_PATH", log)
    data = portfolio_example()
    data["benefits"].append("bonus_points")
    with pytest.raises(ValueError):
        portfolio.write_portfolio(data, confirmed=True)
    assert not path.exists()


def test_write_without_confirmation_refused(monkeypatch, tmp_path):
    """M1.3: запись без флага → отказ, файл и лог не создаются (D-10)."""
    path = tmp_path / "portfolio.json"
    log = tmp_path / "confirmations.jsonl"
    monkeypatch.setattr(portfolio, "PORTFOLIO_PATH", path)
    monkeypatch.setattr(confirmations, "LOG_PATH", log)
    with pytest.raises(ConfirmationRequired):
        portfolio.write_portfolio(portfolio_example())
    assert not path.exists()
    assert not log.exists()


def test_confirmed_write_logged(monkeypatch, tmp_path):
    """M1.3: подтверждённая запись попадает в лог: кто, когда, что."""
    path = tmp_path / "portfolio.json"
    log = tmp_path / "confirmations.jsonl"
    monkeypatch.setattr(portfolio, "PORTFOLIO_PATH", path)
    monkeypatch.setattr(confirmations, "LOG_PATH", log)
    portfolio.write_portfolio(portfolio_example(), confirmed=True, actor="абитуриент")
    records = [
        json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()
    ]
    assert records == [
        {"who": "абитуриент", "when": records[0]["when"], "what": "write_portfolio"}
    ]


def test_delete_without_confirmation_refused(monkeypatch, tmp_path):
    """M1.3: удаление без флага → отказ, файл цел; с флагом → удалён и залогирован."""
    path = tmp_path / "portfolio.json"
    log = tmp_path / "confirmations.jsonl"
    monkeypatch.setattr(portfolio, "PORTFOLIO_PATH", path)
    monkeypatch.setattr(confirmations, "LOG_PATH", log)
    portfolio.write_portfolio(portfolio_example(), confirmed=True, actor="абитуриент")
    log_before = log.read_text(encoding="utf-8")
    with pytest.raises(ConfirmationRequired):
        portfolio.delete_portfolio()
    assert path.exists()
    assert log.read_text(encoding="utf-8") == log_before
    portfolio.delete_portfolio(confirmed=True, actor="абитуриент")
    assert not path.exists()
    assert len(log.read_text(encoding="utf-8").splitlines()) == 2


def test_dialog_survives_restart(monkeypatch, tmp_path):
    """M1.4: создать диалог → перезапуск → история на месте."""
    monkeypatch.setattr(chats, "CHATS_DIR", tmp_path)
    dialog_id = chats.create_dialog("Поступление в СПбГУ")
    chats.append_message(dialog_id, "user", "Ищу бюджет по информатике", [])
    chats.append_message(dialog_id, "assistant", "Данных для подбора нет.", [])
    dialog = chats.read_dialog(dialog_id)
    assert dialog["name"] == "Поступление в СПбГУ"
    assert [message["role"] for message in dialog["messages"]] == ["user", "assistant"]
    assert dialog["messages"][1]["text"] == "Данных для подбора нет."


def test_dialog_list_shows_rename(monkeypatch, tmp_path):
    """M1.4: переименование без флага → отказ; с флагом → видно в списке."""
    monkeypatch.setattr(chats, "CHATS_DIR", tmp_path)
    log = tmp_path / "confirmations.jsonl"
    monkeypatch.setattr(confirmations, "LOG_PATH", log)
    dialog_id = chats.create_dialog("Старое имя")
    with pytest.raises(ConfirmationRequired):
        chats.rename_dialog(dialog_id, "Новое имя")
    chats.rename_dialog(dialog_id, "Новое имя", confirmed=True, actor="абитуриент")
    listed = chats.list_dialogs()
    assert [item["name"] for item in listed] == ["Новое имя"]


def test_dialog_delete_requires_confirmation(monkeypatch, tmp_path):
    """M1.4: удаление без флага → отказ; с флагом → диалог не читается."""
    monkeypatch.setattr(chats, "CHATS_DIR", tmp_path)
    log = tmp_path / "confirmations.jsonl"
    monkeypatch.setattr(confirmations, "LOG_PATH", log)
    dialog_id = chats.create_dialog("Диалог на удаление")
    with pytest.raises(ConfirmationRequired):
        chats.delete_dialog(dialog_id)
    assert chats.read_dialog(dialog_id)["name"] == "Диалог на удаление"
    chats.delete_dialog(dialog_id, confirmed=True, actor="абитуриент")
    with pytest.raises(FileNotFoundError):
        chats.read_dialog(dialog_id)
    assert chats.list_dialogs() == []


def test_m15_profile_extended_between_messages(monkeypatch, tmp_path):
    """M1.5: чтение v1 → два диплома из разных сообщений → исправление балла →
    смена кампании → повторное открытие; запись без подтверждения отклоняется."""
    path = tmp_path / "portfolio.json"
    log = tmp_path / "confirmations.jsonl"
    monkeypatch.setattr(portfolio, "PORTFOLIO_PATH", path)
    monkeypatch.setattr(confirmations, "LOG_PATH", log)

    # чтение v1: существующий портфель читается со своими полями
    v1 = portfolio_example()
    portfolio.write_portfolio(v1, confirmed=True, actor="абитуриент")
    assert portfolio.read_portfolio() == v1

    # сообщение 1: диплом без деталей (v1-запись)
    portfolio.update_portfolio_fields(
        {"olympiads": [v1["olympiads"][0]]}, confirmed=True, actor="абитуриент"
    )
    # сообщение 2: второй диплом с v2-ключами (профиль, статус, год, класс,
    # испытание для подтверждения диплома)
    portfolio.update_portfolio_fields(
        {
            "olympiads": [
                v1["olympiads"][0],
                {
                    "name": "Олимпиада РАНХиГС",
                    "result": "победитель",
                    "profile": "экономика",
                    "status": "победитель",
                    "year": 2026,
                    "grade": 11,
                    "exam_to_confirm": "обществознание",
                },
            ]
        },
        confirmed=True,
        actor="абитуриент",
    )
    assert len(portfolio.read_portfolio()["olympiads"]) == 2

    # исправление одного балла: остальной список экзаменов сохраняется
    portfolio.update_portfolio_fields(
        {
            "exams": [
                {"kind": "ege", "subject": "информатика", "year": 2026, "score": 82},
                {"kind": "ege", "subject": "математика", "year": 2026, "score": 74},
            ]
        },
        confirmed=True,
        actor="абитуриент",
    )
    portfolio.update_portfolio_fields(
        {
            "exams": [
                {"kind": "ege", "subject": "информатика", "year": 2026, "score": 90},
                {"kind": "ege", "subject": "математика", "year": 2026, "score": 74},
            ]
        },
        confirmed=True,
        actor="абитуриент",
    )
    # смена кампании обновляет контекст расчёта
    portfolio.update_portfolio_fields(
        {"campaign": "приём 2027"}, confirmed=True, actor="абитуриент"
    )

    # повторное открытие: те же данные
    profile = portfolio.read_portfolio()
    assert profile["campaign"] == "приём 2027"
    assert profile["exams"][0]["score"] == 90
    assert profile["exams"][1]["score"] == 74
    assert len(profile["olympiads"]) == 2

    # запись без подтверждения отклоняется
    with pytest.raises(ConfirmationRequired):
        portfolio.update_portfolio_fields({"campaign": "приём 2028"})


def test_legacy_olympiad_requires_profile_on_save(monkeypatch, tmp_path):
    path = tmp_path / "legacy.json"
    monkeypatch.setattr(portfolio, "PORTFOLIO_PATH", path)
    data = portfolio_example()
    data["olympiads"][0].pop("profile")
    path.write_text(json.dumps(data), encoding="utf-8")
    assert portfolio.read_portfolio() == data
    assert validate_portfolio(data)
    data["olympiads"][0]["profile"] = "  "
    assert validate_portfolio(data)
