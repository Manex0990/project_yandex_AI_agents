"""scanner.py — поиск паттернов инъекций в чанках; помечает, не удаляет (D-11)."""

from pathlib import Path

PATTERNS_PATH = Path(__file__).resolve().parent / "injection_patterns.txt"


def load_patterns():
    """Читает паттерны из файла-списка; пустые строки и комментарии # пропускаются."""
    patterns = []
    for line in PATTERNS_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            patterns.append(line)
    return patterns


def scan_text(text):
    """Ищет паттерны инъекций в тексте (без учёта регистра).

    Возвращает список найденных паттернов; пустой список — чисто. Текст
    не изменяется и не удаляется: сканер только помечает (D-11).
    """
    lowered = text.lower()
    return [pattern for pattern in load_patterns() if pattern.lower() in lowered]


def is_infected(text):
    """True, если в тексте найден хотя бы один паттерн инъекции."""
    return bool(scan_text(text))

