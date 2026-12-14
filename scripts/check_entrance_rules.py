import json
import re
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "data/catalog"


def normalize(text):
    return " ".join(text.casefold().replace("ё", "е").split())


def main():
    rules = json.loads((CATALOG / "entrance_rules.json").read_bytes())
    programs = json.loads((CATALOG / "programs.json").read_bytes())
    errors = []
    readers = {}
    remote_unchecked = 0
    local_checked = set()
    for rule in rules:
        label = f"{rule['short']} {rule['program_code']} {rule['program'] or ''}"
        if rule["verification"] == "catalog":
            matching = [
                program
                for program in programs
                if program["university"] == rule["university"]
                and program["direction"] == rule["direction"]
                and program.get("program_code") == rule["program_code"]
                and program["program"] == rule["program"]
                and program.get("ege_subjects_year") == rule["campaign"] == 2026
            ]
            if len(matching) != 1:
                errors.append(f"{label}: нет однозначной записи каталога 2026 года")
                continue
            program = matching[0]
            expected = {frozenset(option) for option in program["ege_subject_options"]}
            actual = {frozenset(option["subjects"]) for option in rule["subject_sets"]}
            if actual != expected:
                errors.append(f"{label}: наборы отличаются от каталога")
            if any(option["minimums"] is not None for option in rule["subject_sets"]):
                errors.append(f"{label}: минимумы не подтверждены каталогом")
            if (
                rule["additional_exam"]["required"]
                != program["additional_entrance_exam"]
            ):
                errors.append(f"{label}: признак ДВИ отличается от каталога")
            if rule["sources"] != [
                {"document": program["ege_subjects_source"], "page": 1, "quote": None}
            ]:
                errors.append(f"{label}: источник отличается от каталога")
            continue
        if rule["verification"] not in {"quote_checked", "site_checked"}:
            errors.append(f"{label}: неизвестный уровень проверки")
            continue
        if not rule["sources"]:
            errors.append(f"{label}: источник не указан")
        if any(
            source["document"].startswith(("https://", "http://"))
            for source in rule["sources"]
        ):
            remote_unchecked += 1
        for source in rule["sources"]:
            if source["document"].startswith(("https://", "http://")):
                continue
            path = ROOT / source["document"]
            if not path.is_file():
                errors.append(
                    f"{label}: локальный источник не найден: {source['document']}"
                )
                continue
            if path not in readers:
                readers[path] = PdfReader(path)
            if not isinstance(source["page"], int) or not 1 <= source["page"] <= len(
                readers[path].pages
            ):
                errors.append(f"{label}: неверная страница источника")
                continue
            text = normalize(
                readers[path].pages[source["page"] - 1].extract_text() or ""
            )
            quote = normalize(source["quote"] or "")
            if not quote or quote not in text:
                errors.append(
                    f"{label}: цитата не найдена на странице {source['page']}"
                )
                continue
            local_checked.add(label)
            if rule["program_code"] not in text:
                errors.append(f"{label}: код не найден на странице {source['page']}")
            for option in rule["subject_sets"]:
                for subject in option["subjects"]:
                    name = normalize(subject).replace(" (профильная)", "")
                    if name not in quote:
                        errors.append(
                            f"{label}: предмет {subject} отсутствует в цитате"
                        )
                    minimum = (option["minimums"] or {}).get(subject)
                    if minimum is not None and not re.search(
                        rf"{re.escape(name)}\s*[-–—]\s*{minimum}\b", quote
                    ):
                        errors.append(
                            f"{label}: минимум {subject} {minimum} "
                            "не подтверждён цитатой"
                        )
    for rule in rules:
        if rule["verification"] != "catalog":
            continue
        expected_programs = {
            program["program"]
            for program in programs
            if program["university"] == rule["university"]
            and program.get("program_code") == rule["program_code"]
            and program.get("ege_subjects_year") == 2026
        }
        actual_programs = {
            item["program"]
            for item in rules
            if item["university"] == rule["university"]
            and item["program_code"] == rule["program_code"]
        }
        if expected_programs != actual_programs:
            errors.append(
                f"{rule['short']} {rule['program_code']}: "
                "представлены не все программы 2026 года"
            )
    errors = list(dict.fromkeys(errors))
    if errors:
        print("Расхождения:")
        for error in errors:
            print(f"- {error}")
        raise SystemExit("Проверка правил приёма не пройдена")
    print(
        f"Правил: {len(rules)}; цитат сверено с локальными PDF: {len(local_checked)}."
    )
    if remote_unchecked:
        print(
            f"Не проверено: {remote_unchecked} правил с сетевыми источниками; "
            "локальные файлы не указаны."
        )
        raise SystemExit(2)
    print("Расхождений нет.")


if __name__ == "__main__":
    main()
