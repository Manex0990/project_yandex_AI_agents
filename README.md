# Yandex AI Agents — Веб-приложение для помощи абитуриентам

Веб-приложение на Flask с чатом, портфелем абитуриента и каталогом программ.

## Быстрый старт

### Требования

- Python 3.11+
- pip
- GNU Make (в Linux/macOS установлен по умолчанию; для Windows при необходимости: `winget install ezwinports.make` или используйте команды без `make` ниже)

### Установка и запуск

1. **Клонировать репозиторий и перейти в папку проекта:**

```bash
git clone <url>
cd project_yandex_AI_agents
```

2. **Создать и активировать виртуальное окружение:**

Linux / macOS / Git Bash:
```bash
python -m venv .venv
source .venv/bin/activate
```

Windows (PowerShell):
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

3. **Установить зависимости:**

```bash
make install
```

Или без `make` (универсально для любой ОС):

```bash
pip install -r requirements.txt
```

4. **Настроить окружение:**

Linux / macOS / Git Bash:
```bash
cp .env.example .env
```

Windows (PowerShell):
```powershell
copy .env.example .env
```
*(При необходимости заполните `YANDEX_API_KEY`, `YANDEX_FOLDER_ID` и `FLASK_SECRET_KEY` в `.env`.)*

5. **Запустить приложение одной командой:**

```bash
make run
```

Или без `make`:

```bash
flask --app app run --debug
```

6. **Открыть в браузере:**

```text
http://127.0.0
```

### Проверка качества

- **Smoke-тесты:** `make test` (или `python -m pytest -q`)
- **Проверка стиля:** `make check` (или `python -m ruff check app tests`)
- **Полная петля качества (ruff + pytest):** `make gate` (или `bash scripts/review_gate.sh` в Git Bash)
- **Прогон арсенала атак (B6.3, ТЗ 3-3):** `python -m scripts.run_attacks` (протокол — `docs/attack_protocol.md`)

> **Перед коммитом / мержем:** всегда запускайте полную петлю качества (`make gate` или `bash scripts/review_gate.sh`) — она последовательно проверит стиль (`ruff check`) и тесты (`pytest -q`) и остановится при первой ошибке.

### Структура проекта

```text
app/              — Flask-приложение
├── __init__.py   — фабрика create_app()
├── routes/       — HTTP-эндпоинты
├── services/     — бизнес-логика, память, безопасность
├── templates/    — Jinja2-шаблоны
└── static/       — CSS, JS, изображения
scripts/          — служебные скрипты (review_gate.sh и др.)
tests/            — pytest-тесты
docs/             — документация и файлы правды
```

### Эндпоинты

| Метод | Путь | Описание |
|---|---|---|
| GET | `/health` | Проверка живости (JSON) |
| GET | `/chat` | Страница чата с историей сессий и источниками |
| GET | `/chat/sessions` | Список сессий (JSON для JS) |
| POST | `/chat/send` | Отправка сообщения в чат (JSON) |
| GET | `/portfolio` | Портфель абитуриента |
| GET | `/programs` | Каталог программ |

## Авторы

Проект выполняется в рамках курса. Зоны ответственности:
- **Александр** — данные, корпус, каталог, MCP-сервер
- **Арсений** — агенты, память, безопасность
- **Юля** — веб-интерфейс, петля качества, протокол демо

## Лицензия

Учебный проект.
