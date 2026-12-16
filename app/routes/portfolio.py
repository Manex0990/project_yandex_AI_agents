"""Эндпоинты портфеля: GET /portfolio и подтверждённая запись (ТЗ 3-2, D-10)."""

from flask import Blueprint, jsonify, render_template, request

from app.services import portfolio as portfolio_store

portfolio_bp = Blueprint("portfolio", __name__)

# стандартный перечень предметов ЕГЭ для выпадающего списка (без свободного ввода)
EGE_SUBJECTS = (
    "Математика (профильная)",
    "Математика (базовая)",
    "Русский язык",
    "Физика",
    "Химия",
    "Информатика",
    "Биология",
    "История",
    "Обществознание",
    "Иностранный язык",
    "География",
    "Литература",
)

# пустой профиль по схеме portfolio v1 (SCHEMA.md, раздел 3)
_EMPTY_PORTFOLIO = {
    "ege_scores": {},
    "individual_achievements": [],
    "olympiads": [],
    "benefits": [],
    "budget": True,
    "city": "",
    "direction": "",
}


def _confirmed(data):
    """Флаг подтверждения — строго булево true (D-10); иначе операция отклоняется."""
    return data.get("confirmed") is True


@portfolio_bp.route("/portfolio")
def portfolio():
    """Страница портфеля — сохранённый профиль или пустой по схеме."""
    from app.mcp_server import read_catalog

    saved = portfolio_store.read_portfolio()
    return render_template(
        "portfolio.html",
        portfolio=saved or _EMPTY_PORTFOLIO,
        has_portfolio=saved is not None,
        cities=portfolio_store.selected_cities(saved or {}),
        funding=portfolio_store.selected_funding(saved or {}),
        city_options=sorted({row["city"] for row in read_catalog() if row.get("city")}),
        ege_subjects=EGE_SUBJECTS,
    )


@portfolio_bp.route("/portfolio", methods=["POST"])
def save_portfolio():
    """Сохраняет портфель только с флагом подтверждения (D-10)."""
    data = request.get_json(silent=True) or {}
    if not _confirmed(data):
        return jsonify({"error": "confirmation_required"}), 428
    try:
        portfolio_store.write_portfolio(
            data.get("portfolio") or {},
            confirmed=True,
            actor=str(data.get("actor") or "web"),
        )
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    return jsonify({"status": "saved"})


@portfolio_bp.route("/portfolio/delete", methods=["POST"])
def delete_portfolio():
    """Удаляет портфель только с флагом подтверждения (D-10)."""
    data = request.get_json(silent=True) or {}
    if not _confirmed(data):
        return jsonify({"error": "confirmation_required"}), 428
    try:
        portfolio_store.delete_portfolio(
            confirmed=True, actor=str(data.get("actor") or "web")
        )
    except FileNotFoundError:
        return jsonify({"error": "portfolio_not_found"}), 404
    return jsonify({"status": "deleted"})
