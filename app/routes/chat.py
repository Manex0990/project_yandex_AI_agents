"""Эндпоинты чата: GET /chat, GET /chat/sessions и POST /chat/send."""

import uuid
from datetime import datetime, timezone

from flask import Blueprint, jsonify, render_template, request

chat_bp = Blueprint("chat", __name__)

# In-memory хранилище сессий (chats.py пуст — стоп-условие ТЗ 2-1)
_sessions: dict[str, list[dict]] = {}


def _list_sessions() -> list[dict]:
    """Список сессий для боковой панели."""
    now = datetime.now(timezone.utc)
    result = []
    for sid, messages in _sessions.items():
        first_user_text = ""
        for m in messages:
            if m["role"] == "user":
                first_user_text = m["text"][:60]
                break
        result.append({
            "id": sid,
            "title": first_user_text or "Новый диалог",
            "updated": now.isoformat(),
        })
    return result


@chat_bp.route("/chat")
def chat():
    """Страница чата."""
    session_id = request.args.get("session_id")
    messages = []
    sources = []
    if session_id and session_id in _sessions:
        messages = _sessions[session_id]
        for msg in reversed(messages):
            if msg["role"] == "assistant":
                sources = msg.get("sources", [])
                break

    return render_template(
        "chat.html",
        messages=messages,
        sources=sources,
        session_id=session_id,
        sessions=_list_sessions(),
    )


@chat_bp.route("/chat/sessions")
def chat_sessions():
    """Список сессий для JS."""
    return jsonify({"sessions": _list_sessions()})


@chat_bp.route("/chat/send", methods=["POST"])
def chat_send():
    """Отправка сообщения в чат (заглушка до подключения оркестратора)."""
    data = request.get_json(silent=True) or {}
    message = str(data.get("message", "")).strip()
    if not message:
        return jsonify({"error": "Сообщение не может быть пустым"}), 400

    session_id = data.get("session_id")
    if not session_id:
        session_id = str(uuid.uuid4())

    if session_id not in _sessions:
        _sessions[session_id] = []

    _sessions[session_id].append({"role": "user", "text": message})

    reply = "Это заглушка. Ответ будет доступен в следующих версиях."
    sources: list[dict] = []

    _sessions[session_id].append({
        "role": "assistant",
        "text": reply,
        "sources": sources,
    })

    return jsonify({
        "reply": reply,
        "sources": sources,
        "session_id": session_id,
    })
