"""Эндпоинты чата: GET /chat, GET /chat/sessions и POST /chat/send."""

import uuid

from flask import Blueprint, jsonify, render_template, request

from app.services import chats as chat_store

chat_bp = Blueprint("chat", __name__)


def _get_or_create_session(session_id):
    """Возвращает session_id — существующий или новый."""
    if session_id and chat_store.list_sessions():
        for s in chat_store.list_sessions():
            if s["id"] == session_id:
                return session_id
    return chat_store.create_session()


@chat_bp.route("/chat")
def chat():
    """Страница чата."""
    session_id = request.args.get("session_id")
    messages = []
    sources = []
    if session_id:
        messages = chat_store.get_session_history(session_id)
        for msg in reversed(messages):
            if msg["role"] == "assistant":
                sources = msg.get("sources", [])
                break

    return render_template(
        "chat.html",
        messages=messages,
        sources=sources,
        session_id=session_id,
        sessions=chat_store.list_sessions(),
    )


@chat_bp.route("/chat/sessions")
def chat_sessions():
    """Список сессий для JS."""
    return jsonify({"sessions": chat_store.list_sessions()})


@chat_bp.route("/chat/send", methods=["POST"])
def chat_send():
    """Отправка сообщения: сохраняет в сессию, вызывает оркестратор."""
    data = request.get_json(silent=True) or {}
    message = str(data.get("message", "")).strip()
    if not message:
        return jsonify({"error": "Сообщение не может быть пустым"}), 400

    session_id = data.get("session_id")
    if not session_id:
        session_id = str(uuid.uuid4())

    session_id = _get_or_create_session(session_id)

    # Сохраняем сообщение пользователя
    chat_store.add_message(session_id, "user", message)

    # Вызываем оркестратор
    try:
        from app.orchestrator import run_cycle

        result = run_cycle(message)
        reply = (
            result.get("stop_reason", "цикл завершён")
            + f" ({result.get('rounds_used', 0)} раундов)"
        )
        sources: list[dict] = []
    except Exception as exc:
        reply = f"Ошибка оркестратора: {exc}"
        sources = []

    # Сохраняем ответ ассистента
    chat_store.add_message(session_id, "assistant", reply, sources)

    return jsonify({
        "reply": reply,
        "sources": sources,
        "session_id": session_id,
    })
