# PROGRESS.md — прогресс выполнения проекта

## 2026-12-02

### ТЗ 1-1. Скелет веб-приложения (B4.1)

Создан скелет веб-приложения и выполнен современный UI/UX редизайн с безопасным рендерингом:

- **Backend:** Flask-приложение с фабрикой `create_app()` и 4 blueprint'ами:
  - `GET /health` — JSON со статусом и версией
  - `GET /chat` — страница чата (заглушка с формой и блоком источников)
  - `POST /chat/send` — отправка сообщения (JSON по контракту `docs/SCHEMA.md`)
  - `GET /portfolio` — портфель абитуриента (заглушка)
  - `GET /programs` — каталог программ (демо-данные в порядке `reliable` → `medium` → `ambitious`)
- **Frontend (`app/templates/`):** Jinja2-шаблоны на базе общего layout'а `base.html` (`chat.html`, `portfolio.html`, `programs.html`, `health.html`) с активной навигацией и адаптивной вёрсткой.
- **Статика (`app/static/`):**
  - `css/style.css` — CSS Variables, светлая и тёмная темы (`[data-theme="dark"]`), липкая шапка, адаптивность (`@media (max-width: 768px)`)
  - `js/main.js` — безопасная работа с DOM через `document.createElement` и `textContent` (без `innerHTML`), переключение темы с сохранением в `localStorage`, индикатор загрузки, кнопка «Новый диалог»
- **Инфраструктура и документация:**
  - `Makefile` (`install`, `run`, `check`, `test`), `requirements.txt`, `.env.example`, `.gitignore`
  - `docs/SCHEMA.md` — замороженный контракт эндпоинтов
  - `docs/DECISIONS.md` — архитектурные решения по стеку
  - `docs/GLOSSARY.md` — глоссарий сущностей проекта
  - `README.md` — runbook быстрого старта

**Критерии готовности и проверки:**
1. ✅ Приложение стартует одной командой (`make run` / `python -m flask --app app run --debug`)
2. ✅ Все эндпоинты (`/health`, `/chat`, `/portfolio`, `/programs`) отвечают по контракту `docs/SCHEMA.md`
3. ✅ Проверка стиля: `python -m ruff check app tests` — `All checks passed!`
4. ✅ Smoke-тесты (W1.1): `python -m pytest -q` — 5/5 прошли
5. ✅ Ручная проверка в браузере: проверены отправка сообщений, защита от XSS (`<script>alert(1)</script>` отображается как обычный текст), кнопка «Новый диалог», переключение светлой/тёмной темы и мобильная адаптивность
6. ⏳ **Проверка README «свежими руками»:** ожидает тестового клонирования и запуска от Александра или Арсения по инструкции из `README.md`
