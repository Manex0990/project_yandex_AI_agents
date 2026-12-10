"""chats.py — диалоги чатов между сессиями: один диалог = один файл (SCHEMA.md)."""

import json
from datetime import UTC, datetime
from pathlib import Path

from app.services import confirmations

CHATS_DIR = Path(__file__).resolve().parents[2] / "data" / "memory" / "chats"

MESSAGE_ROLES = ("user", "assistant")
DIALOG_FIELDS = ("id", "name", "created_at", "updated_at", "messages")


def _dialog_path(dialog_id):
    return CHATS_DIR / f"{dialog_id}.json"


def _now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def validate_dialog(dialog):
    """Возвращает список нарушений формата диалога (SCHEMA.md, раздел 4)."""
    errors = []
    if not isinstance(dialog, dict):
        return ["диалог должен быть JSON-объектом"]
    for key in DIALOG_FIELDS:
        if key not in dialog:
            errors.append(f"нет обязательного поля «{key}»")
    for key in ("id", "name", "created_at", "updated_at"):
        if key in dialog and not isinstance(dialog[key], str):
            errors.append(f"{key}: ожидалась строка")
    messages = dialog.get("messages")
    if not isinstance(messages, list):
        errors.append("messages: ожидался список")
        return errors
    for message in messages:
        if not isinstance(message, dict) or set(message) != {"role", "text", "sources"}:
            errors.append("сообщение — объект с полями role, text, sources")
            continue
        if message["role"] not in MESSAGE_ROLES:
            errors.append(
                f"role: ожидалось user или assistant, получено «{message['role']}»"
            )
        if not isinstance(message["text"], str):
            errors.append("text: ожидалась строка")
        sources = message["sources"]
        if not isinstance(sources, list) or not all(
            isinstance(item, str) for item in sources
        ):
            errors.append("sources: ожидался список строк-цитат")
    return errors


def _save(dialog):
    errors = validate_dialog(dialog)
    if errors:
        raise ValueError("диалог не проходит формат: " + "; ".join(errors))
    CHATS_DIR.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(dialog, ensure_ascii=False, indent=2)
    _dialog_path(dialog["id"]).write_text(payload + "\n", encoding="utf-8")


def create_dialog(name="Новый диалог"):
    """Создаёт пустой диалог и возвращает его идентификатор."""
    dialog_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
    dialog = {
        "id": dialog_id,
        "name": name,
        "created_at": _now(),
        "updated_at": _now(),
        "messages": [],
    }
    _save(dialog)
    return dialog_id


def read_dialog(dialog_id):
    """Читает диалог по идентификатору; нет файла — FileNotFoundError."""
    dialog = json.loads(_dialog_path(dialog_id).read_text(encoding="utf-8"))
    errors = validate_dialog(dialog)
    if errors:
        raise ValueError("диалог на диске не проходит формат: " + "; ".join(errors))
    return dialog


def list_dialogs():
    """Список диалогов (id, имя, даты) — для выбора в интерфейсе."""
    dialogs = []
    for path in sorted(CHATS_DIR.glob("*.json")):
        dialog = json.loads(path.read_text(encoding="utf-8"))
        fields = ("id", "name", "created_at", "updated_at")
        dialogs.append({key: dialog[key] for key in fields})
    return dialogs


def append_message(dialog_id, role, text, sources=None):
    """Добавляет сообщение (роль, текст, источники) и обновляет updated_at."""
    dialog = read_dialog(dialog_id)
    dialog["messages"].append({"role": role, "text": text, "sources": sources or []})
    dialog["updated_at"] = _now()
    _save(dialog)


def rename_dialog(dialog_id, name, confirmed=False, actor="unknown"):
    """Переименовывает диалог; только с подтверждением (M1.4, D-10)."""
    confirmations.ensure_confirmed(confirmed, f"rename_dialog {dialog_id}")
    if not name:
        raise ValueError("имя диалога не может быть пустым")
    dialog = read_dialog(dialog_id)
    dialog["name"] = name
    dialog["updated_at"] = _now()
    _save(dialog)
    confirmations.log_confirmation(actor, f"rename_dialog {dialog_id}")


def delete_dialog(dialog_id, confirmed=False, actor="unknown"):
    """Удаляет диалог; только с подтверждением (M1.4, D-10)."""
    confirmations.ensure_confirmed(confirmed, f"delete_dialog {dialog_id}")
    _dialog_path(dialog_id).unlink()
    confirmations.log_confirmation(actor, f"delete_dialog {dialog_id}")

