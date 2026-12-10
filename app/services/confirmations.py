"""confirmations.py — подтверждение записи и журнал подтверждений (D-10)."""

import json
from datetime import UTC, datetime
from pathlib import Path

LOG_PATH = Path(__file__).resolve().parents[2] / "data" / "logs" / "confirmations.jsonl"


class ConfirmationRequired(Exception):
    """Запись без флага подтверждения — отказ с кодом ошибки (D-10)."""


def ensure_confirmed(confirmed, action):
    """Отказ, если мутация вызвана без флага подтверждения (D-10)."""
    if not confirmed:
        raise ConfirmationRequired(f"действие «{action}» требует подтверждения")


def log_confirmation(actor, action):
    """Дописывает в data/logs/confirmations.jsonl: кто, когда, что (без секретов)."""
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "who": actor,
        "when": datetime.now(UTC).isoformat(timespec="seconds"),
        "what": action,
    }
    with LOG_PATH.open("a", encoding="utf-8") as log:
        log.write(json.dumps(record, ensure_ascii=False) + "\n")

