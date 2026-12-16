"""Эндпоинты чата: GET /chat, GET /chat/sessions и POST /chat/send.

Стык с файловым сервисом диалогов app/services/chats.py (SCHEMA.md, раздел 4):
create_dialog / list_dialogs / read_dialog / append_message.
"""

import json

from flask import (
    Blueprint,
    Response,
    current_app,
    jsonify,
    render_template,
    request,
    stream_with_context,
)

from app.services import chats as chat_store

chat_bp = Blueprint("chat", __name__)


def _citation_items(citations):
    """Цитаты «вуз → документ → страница» для UI: объекты источников.

    В диалогах цитаты хранятся строками (SCHEMA.md, раздел 4), фронтенд
    рендерит чипы из полей university / document / page.
    """
    items = []
    for citation in citations or ():
        head = str(citation).split(": ", 1)[0]
        parts = [part.strip() for part in head.split("→")]
        items.append(
            {
                "university": parts[0] if parts else "",
                "document": parts[1] if len(parts) > 1 else "",
                "page": parts[2] if len(parts) > 2 else "",
                "snippet": str(citation),
                "url": "",
            }
        )
    return items


def _sessions():
    """Диалоги для боковой панели: id и имя (SCHEMA.md, раздел 4)."""
    return [
        {"id": dialog["id"], "title": dialog["name"]}
        for dialog in chat_store.list_dialogs()
    ]


def _history(session_id):
    """История сообщений диалога; диалога нет — пустой список."""
    try:
        return chat_store.read_dialog(session_id)["messages"]
    except FileNotFoundError:
        return []


def _title_from(message, limit=48):
    """Имя нового диалога из первого сообщения пользователя (для различимости)."""
    title = " ".join(str(message).split())
    if len(title) > limit:
        title = title[: limit - 1].rstrip() + "…"
    return title or "Новый диалог"


def _get_or_create_session(session_id, title="Новый диалог"):
    """Возвращает session_id — существующий диалог или новый с осмысленным именем."""
    if session_id and any(item["id"] == session_id for item in _sessions()):
        return session_id
    return chat_store.create_dialog(name=title)


@chat_bp.route("/chat")
def chat():
    """Страница чата."""
    session_id = request.args.get("session_id")
    view_messages = []
    sources = []
    if session_id:
        messages = _history(session_id)
        for msg in reversed(messages):
            if msg["role"] == "assistant":
                sources = _citation_items(msg.get("sources") or [])
                break
        view_messages = [
            {**msg, "sources": _citation_items(msg.get("sources") or [])}
            for msg in messages
        ]

    return render_template(
        "chat.html",
        messages=view_messages,
        sources=sources,
        session_id=session_id,
        sessions=_sessions(),
    )


@chat_bp.route("/chat/sessions")
def chat_sessions():
    """Список диалогов для JS."""
    return jsonify({"sessions": _sessions()})


@chat_bp.route("/chat/send", methods=["POST"])
def chat_send():
    """Один и тот же ответ консультанта в JSON и в потоке SSE."""
    data = request.get_json(silent=True) or {}
    message = str(data.get("message", "")).strip()
    if not message:
        return jsonify({"error": "Сообщение не может быть пустым"}), 400
    session_id = _get_or_create_session(data.get("session_id"), _title_from(message))
    events = _chat_events(session_id, message)
    if data.get("stream"):
        return Response(
            stream_with_context(
                "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
                for event in events
            ),
            mimetype="text/event-stream",
        )
    final = next(event for event in events if event["event"] == "final")
    final.pop("event")
    return jsonify(final)


def _chat_events(session_id, message):
    from app.orchestrator import chat_events

    history = _history(session_id)
    chat_store.append_message(session_id, "user", message)
    yield {"event": "session", "session_id": session_id}
    reply, sources = "Не удалось получить ответ. Попробуйте ещё раз.", []
    try:
        for event in chat_events(message, history):
            if event["event"] == "final":
                reply = event["reply"]
                sources = event["sources"]
                break
            yield event
    except Exception as error:
        # Ответ провайдера может содержать секреты и текст запроса.
        current_app.logger.warning("Ошибка консультации: %s", type(error).__name__)
        reply = "Модель недоступна. Попробуйте ещё раз позже."
    chat_store.append_message(session_id, "assistant", reply, sources)
    yield {
        "event": "final",
        "reply": reply,
        "sources": _citation_items(sources),
        "session_id": session_id,
    }


@chat_bp.route("/chat/dialog/delete", methods=["POST"])
def delete_dialog():
    """Удаляет диалог только с флагом подтверждения (ТЗ 3-2, D-10)."""
    data = request.get_json(silent=True) or {}
    dialog_id = data.get("session_id")
    if not dialog_id:
        return jsonify({"error": "session_id_required"}), 400
    if data.get("confirmed") is not True:
        return jsonify({"error": "confirmation_required"}), 428
    try:
        chat_store.delete_dialog(
            dialog_id, confirmed=True, actor=str(data.get("actor") or "web")
        )
    except FileNotFoundError:
        return jsonify({"error": "dialog_not_found"}), 404
    return jsonify({"status": "deleted"})
