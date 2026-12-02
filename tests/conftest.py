"""Общие фикстуры для pytest."""

import sys
import os

# Добавляем корень репозитория в sys.path для импорта app
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import create_app


def pytest_configure():
    """Глобальная настройка pytest."""
    pass


def get_client():
    """Создаёт тестовый клиент Flask."""
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()
