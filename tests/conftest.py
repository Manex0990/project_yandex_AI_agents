"""Общие фикстуры для pytest."""

import os
import sys

# Добавляем корень репозитория в sys.path для импорта app
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import create_app


def pytest_configure():
    """Глобальная настройка pytest."""


def get_client():
    """Создаёт тестовый клиент Flask."""
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()
