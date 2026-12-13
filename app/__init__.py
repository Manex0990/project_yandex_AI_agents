"""Yandex AI Agents — веб-приложение для помощи абитуриентам."""

from flask import Flask


def create_app():
    """Фабрика приложения Flask."""
    app = Flask(__name__)

    # Загрузка конфигурации из .env
    from dotenv import load_dotenv

    load_dotenv()

    _default_key = "dev-secret-key"
    app.config["FLASK_SECRET_KEY"] = app.config.get("FLASK_SECRET_KEY", _default_key)

    # Регистрация blueprint'ов
    from app.routes.chat import chat_bp
    from app.routes.health import health_bp
    from app.routes.portfolio import portfolio_bp
    from app.routes.programs import programs_bp

    app.register_blueprint(health_bp)
    app.register_blueprint(chat_bp)
    app.register_blueprint(portfolio_bp)
    app.register_blueprint(programs_bp)

    return app
