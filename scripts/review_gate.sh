#!/usr/bin/env bash
set -euo pipefail

# review_gate.sh — механическая проверка качества перед мержем
# Запуск: bash scripts/review_gate.sh
# Запрещено: ruff --fix, black, любые автоправки кода

echo "=== Review Gate ==="
echo ""

# Определяем корень репозитория (родительская папка scripts/)
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

# Собираем список директорий с Python-кодом (без падения из-за отсутствующих)
DIRS=()
for d in app tests; do
    if [ -d "$ROOT/$d" ]; then
        DIRS+=("$d")
    fi
done
# scripts/ — если там есть .py файлы
if ls "$ROOT/scripts"/*.py >/dev/null 2>&1; then
    DIRS+=("scripts")
fi

if [ ${#DIRS[@]} -eq 0 ]; then
    echo "[SKIP] Python-директории не найдены"
    exit 0
fi

# ── Шаг 1: ruff check ──────────────────────────────────────────────
echo "Шаг 1/2: ruff check"
if ruff check app tests scripts; then
    echo "[OK] ruff check passed"
else
    echo ""
    echo "[FAIL] ruff check"
    echo "Исправьте ошибки линтера перед коммитом."
    exit 1
fi

echo ""

# ── Шаг 2: pytest -q ───────────────────────────────────────────────
echo "Шаг 2/2: pytest"
if pytest -q; then
    echo "[OK] pytest passed"
else
    echo ""
    echo "[FAIL] pytest"
    echo "Исправьте падающие тесты перед коммитом."
    exit 1
fi

echo ""
echo "[OK] Review gate passed"
