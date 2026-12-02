"""Эндпоинт портфеля абитуриента: GET /portfolio."""

from flask import Blueprint, render_template

portfolio_bp = Blueprint("portfolio", __name__)


@portfolio_bp.route("/portfolio")
def portfolio():
    """Страница портфеля — заглушка."""
    portfolio_data = {
        "ege_scores": None,
        "city": None,
        "budget": None,
        "achievements": []
    }
    return render_template("portfolio.html", portfolio=portfolio_data)
