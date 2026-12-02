"""Эндпоинты чата: GET /chat и POST /chat/send."""

from flask import Blueprint, render_template, request, jsonify

chat_bp = Blueprint("chat", __name__)


@chat_bp.route("/chat")
def chat():
    """Страница чата — заглушка."""
    return render_template(
        "chat.html",
        messages=[],
        sources=[]
    )


@chat_bp.route("/chat/send", methods=["POST"])
def chat_send():
    """Отправка сообщения в чат — заглушка."""
    data = request.get_json()
    # Заглушка: message будет использован в будущем
    session_id = data.get("session_id") if data else None

    # Хардкод-заглушка; в будущем здесь будет вызов агента
    reply = "Это заглушка. Ответ будет доступен в следующих версиях."
    sources = []

    if session_id is None:
        import uuid
        session_id = str(uuid.uuid4())

    return jsonify({
        "reply": reply,
        "sources": sources,
        "session_id": session_id
    })
