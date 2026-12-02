"""Эндпоинт программ: GET /programs."""

from flask import Blueprint, render_template

programs_bp = Blueprint("programs", __name__)


@programs_bp.route("/programs")
def programs():
    """Страница программ — заглушка с демо-данными."""
    programs_data = [
        {
            "name": "Информатика и вычислительная техника",
            "university": "МГУ им. М.В. Ломоносова",
            "category": "reliable",
            "chance": "Высокий",
            "cost": 350000,
            "url": "#"
        },
        {
            "name": "Программная инженерия",
            "university": "НИУ ВШЭ",
            "category": "medium",
            "chance": "Средний",
            "cost": 420000,
            "url": "#"
        },
        {
            "name": "Искусственный интеллект",
            "university": "МФТИ",
            "category": "ambitious",
            "chance": "Низкий",
            "cost": 500000,
            "url": "#"
        }
    ]
    return render_template("programs.html", programs=programs_data)
