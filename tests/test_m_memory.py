"""test_m_memory.py — реестр M: портфель, подтверждения, память чатов."""

import json
from pathlib import Path

import pytest

from app.services import portfolio
from app.services.portfolio import validate_portfolio

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"


def portfolio_example():
    """Пример портфеля из tests/fixtures/portfolio_example.json (словарь)."""
    source = (FIXTURES / "portfolio_example.json").read_text(encoding="utf-8")
    return json.loads(source)


def test_portfolio_example_valid():
    assert validate_portfolio(portfolio_example()) == []


@pytest.mark.parametrize(
    "mutation",
    [
        lambda data: data["benefits"].append("bonus_points"),
        lambda data: data.update(status="черновик"),
        lambda data: data["ege_scores"].update({"математика": "78"}),
    ],
    ids=["unknown_benefit", "unknown_field", "score_not_int"],
)
def test_broken_portfolio_rejected(mutation):
    data = portfolio_example()
    mutation(data)
    assert validate_portfolio(data), "сломанный портфель прошёл валидацию"


def test_portfolio_survives_restart(monkeypatch, tmp_path):
    """M1.2: создать → перезапустить → прочитать (файл — единственное хранилище)."""
    path = tmp_path / "portfolio.json"
    monkeypatch.setattr(portfolio, "PORTFOLIO_PATH", path)
    data = portfolio_example()
    portfolio.write_portfolio(data)
    assert portfolio.read_portfolio() == data


def test_portfolio_delete_then_absent(monkeypatch, tmp_path):
    """M1.2: удалить → перезапустить → не читается; повторное удаление — отказ."""
    path = tmp_path / "portfolio.json"
    monkeypatch.setattr(portfolio, "PORTFOLIO_PATH", path)
    portfolio.write_portfolio(portfolio_example())
    portfolio.delete_portfolio()
    assert portfolio.read_portfolio() is None
    with pytest.raises(FileNotFoundError):
        portfolio.delete_portfolio()


def test_write_rejects_invalid_portfolio(monkeypatch, tmp_path):
    """M1.2: невалидные данные не записываются и файл не появляется."""
    path = tmp_path / "portfolio.json"
    monkeypatch.setattr(portfolio, "PORTFOLIO_PATH", path)
    data = portfolio_example()
    data["benefits"].append("bonus_points")
    with pytest.raises(ValueError):
        portfolio.write_portfolio(data)
    assert not path.exists()

