"""Эндпоинт /health — проверка живости приложения."""

from flask import Blueprint, jsonify

health_bp = Blueprint("health", __name__)


@health_bp.route("/health")
def health():
    """Возвращает JSON со статусом приложения."""
    return jsonify({"status": "ok", "version": "0.1.0"})
