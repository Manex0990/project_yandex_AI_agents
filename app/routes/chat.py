"""Эндпоинты чата: GET /chat, GET /chat/sessions и POST /chat/send.

Стык с файловым сервисом диалогов app/services/chats.py (SCHEMA.md, раздел 4):
create_dialog / list_dialogs / read_dialog / append_message.
"""

import json

from flask import (
    Blueprint,
    Response,
    jsonify,
    redirect,
    render_template,
    request,
    stream_with_context,
)

from app.services import chats as chat_store

chat_bp = Blueprint("chat", __name__)

# сообщения пользователю по причине остановки цикла (stop_reason оркестратора)
_STOP_MESSAGES = {
    "no_claims": "Подбор завершён, замечаний по условиям нет.",
    "max_rounds": "Достигнут предел раундов подбора.",
    "max_steps": "Достигнут предел шагов подбора.",
}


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

@chat_bp.route("/")
def default_path():
    return redirect("/chat", code=302)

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
    """Отправка сообщения: JSON-ответ или SSE-стрим процесса (stream=true)."""
    data = request.get_json(silent=True) or {}
    message = str(data.get("message", "")).strip()
    if not message:
        return jsonify({"error": "Сообщение не может быть пустым"}), 400
    if data.get("stream"):
        return Response(
            stream_with_context(_chat_send_stream(data, message)),
            mimetype="text/event-stream",
        )

    session_id = _get_or_create_session(data.get("session_id"), _title_from(message))

    # Сохраняем сообщение пользователя
    chat_store.append_message(session_id, "user", message)

    reply, sources = _run_orchestrator(message)

    # Сохраняем ответ ассистента (источники — строки цитат, SCHEMA.md, раздел 4)
    chat_store.append_message(session_id, "assistant", reply, sources)

    return jsonify(
        {
            "reply": reply,
            "sources": _citation_items(sources),
            "session_id": session_id,
        }
    )


def _finalize_reply(result):
    """Reply и источники из итога цикла; сбой или невалидный ответ — понятный текст."""
    stop = result.get("stop_reason", "")
    reply = result.get("reply") or ""
    if not reply:
        if stop.startswith("invalid_"):
            reply = "Не удалось обработать запрос. Попробуйте переформулировать."
        else:
            reply = _STOP_MESSAGES.get(stop, "Подбор завершён.")
    return reply, result.get("sources") or []


def _run_orchestrator(message):
    """Синхронный вызов цикла; сбой деградирует в понятный текст, а не 500."""
    try:
        from app.orchestrator import run_cycle
        from app.services import portfolio as portfolio_store

        result = run_cycle(message, portfolio=portfolio_store.read_portfolio())
        return _finalize_reply(result)
    except RuntimeError as exc:
        reply = f"Модель недоступна: {exc}. Настройте YANDEX_API_KEY в .env для работы."
        return reply, []
    except Exception as exc:
        return f"Ошибка оркестратора: {exc}", []


def _sse(event):
    """Строка Server-Sent Events для одного события стрима."""
    return "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"


def _chat_send_stream(data, message):
    """SSE-генератор: статусы и дельты агентов, финал с таблицей программ."""
    session_id = _get_or_create_session(data.get("session_id"), _title_from(message))
    yield _sse({"event": "session", "session_id": session_id})
    chat_store.append_message(session_id, "user", message)
    try:
        from app.orchestrator import _parse_program_rows, run_cycle_stream
        from app.services import portfolio as portfolio_store

        result = {}
        for event in run_cycle_stream(
            message, portfolio=portfolio_store.read_portfolio()
        ):
            if event.get("event") == "final":
                result = event
                continue
            yield _sse(event)
        reply, sources = _finalize_reply(result)
    except Exception as exc:
        reply, sources = f"Ошибка оркестратора: {exc}", []
    chat_store.append_message(session_id, "assistant", reply, sources)
    columns, rows = _parse_program_rows(reply)
    also_columns, also_rows = _parse_program_rows(reply, "ТАКЖЕ РАССМОТРИТЕ")
    if also_rows is None or not also_rows:
        # Рубрику модель может не дать — собирает оркестратор из rank_chances (D-42)
        fallback = result.get("also_considered") or []
        if fallback:
            also_columns = ["Программа", "Вуз", "Средний балл зачисленных", "Шанс"]
            also_rows = fallback
    ranking = result.get("ranking") or {}
    if columns is None and rows:
        by_program = {}
        for key, entry in ranking.items():
            university, program, direction = key
            by_program.setdefault((university, program), entry)
            if direction:
                by_program.setdefault((university, direction), entry)
        enriched = []
        for row in rows:
            values = list(row[:2]) + [row[2] or "", "", row[3] or ""]
            entry = by_program.get((row[1], row[0]))
            if entry and entry.get("average_score") is not None:
                year_note = (
                    f" (зачислены {entry['year']} г.)" if entry.get("year") else ""
                )
                values[3] = f"{entry['average_score']}{year_note}"
            enriched.append(values)
        columns = [
            "Программа",
            "Вуз",
            "Балл абитуриента",
            "Средний балл зачисленных",
            "Шанс",
        ]
        rows = enriched
    final_event = {
        "event": "final",
        "reply": reply,
        "sources": _citation_items(sources),
        "programs": {"columns": columns, "rows": rows},
        "answer_text": result.get("answer_text") or "",
        "session_id": session_id,
    }
    if also_rows:
        final_event["also_considered"] = {"columns": also_columns, "rows": also_rows}
    yield _sse(final_event)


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
