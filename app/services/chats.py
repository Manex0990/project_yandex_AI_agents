"""chats.py — in-memory хранилище сессий чата (контракт для ТЗ 3-3, B5.4).

Формат диалога заморожен в SCHEMA.md раздел 4 (ТЗ 3-3 Арсения).
Пока диск не подключён — данные хранятся в памяти, сессии не переживают
перезапуск сервера. Владелец — Арсений; правки — только по ТЗ.
"""

from datetime import UTC, datetime

_sessions: dict[str, dict] = {}


def create_session() -> str:
    """Создаёт новую сессию, возвращает session_id."""
    session_id = f"sess_{len(_sessions) + 1}"
    _sessions[session_id] = {
        "id": session_id,
        "created": datetime.now(UTC).isoformat(),
        "updated": datetime.now(UTC).isoformat(),
        "messages": [],
    }
    return session_id


def add_message(
    session_id: str,
    role: str,
    text: str,
    sources: list | None = None,
) -> None:
    """Добавляет сообщение в сессию."""
    session = _sessions.get(session_id)
    if session is None:
        return
    msg = {
        "role": role,
        "text": text,
        "sources": sources or [],
    }
    session["messages"].append(msg)
    session["updated"] = datetime.now(UTC).isoformat()


def get_session_history(session_id: str) -> list[dict]:
    """Возвращает историю сообщений сессии."""
    session = _sessions.get(session_id)
    if session is None:
        return []
    return session["messages"]


def list_sessions() -> list[dict]:
    """Список сессий для боковой панели."""
    result = []
    for sid, session in _sessions.items():
        first_user_text = ""
        for m in session["messages"]:
            if m["role"] == "user":
                first_user_text = m["text"][:60]
                break
        result.append({
            "id": sid,
            "title": first_user_text or "Новый диалог",
            "updated": session["updated"],
        })
    return result
