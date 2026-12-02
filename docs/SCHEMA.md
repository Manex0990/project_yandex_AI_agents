# SCHEMA.md — контракт эндпоинтов веб-приложения

Заморожен: 2026-12-02. Изменения — только через средний синк.

## GET /health

Ответ (JSON):
```json
{
  "status": "ok",
  "version": "0.1.0"
}
```

## GET /chat

Рендерит шаблон `chat.html`. Передаваемые переменные:
- `messages`: `list[{role: "user"|"assistant", text: str}]`
- `sources`: `list[{university: str, document: str, page: int, url: str}]`

## POST /chat/send

Тело запроса (JSON):
```json
{"message": str, "session_id": str | null}
```

Ответ (JSON):
```json
{
  "reply": str,
  "sources": list[{university: str, document: str, page: int, url: str}],
  "session_id": str
}
```

## GET /portfolio

Рендерит шаблон `portfolio.html`. Передаваемые переменные:
- `portfolio`:
  ```json
  {
    "ege_scores": {subject: int, ...} | null,
    "city": str | null,
    "budget": bool | null,
    "achievements": list[str]
  }
  ```

## GET /programs

Рендерит шаблон `programs.html`. Передаваемые переменные:
- `programs`: `list[{
    name: str,
    university: str,
    category: "reliable" | "medium" | "ambitious",
    chance: str | null,
    cost: int | null,
    url: str
  }]`

Порядок: `reliable` → `medium` → `ambitious`.
