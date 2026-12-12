import json
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
RULES_PATH = ROOT / "data/catalog/olympiad_rights.json"


def normalize(text):
    return " ".join(text.casefold().replace("ё", "е").split())


def main():
    rules = json.loads(RULES_PATH.read_bytes())
    readers = {}
    errors = []
    checked = 0
    catalog_text = {}
    source_text = {}
    for rule in rules:
        label = f"{rule['short']} {rule['program_code']} {rule['program']}"
        for option in rule["options"]:
            for source in option.get("sources", []):
                if source["page"] is not None:
                    continue
                path = ROOT / source["document"]
                if path not in catalog_text:
                    catalog_text[path] = {
                        (fields[0], fields[1], fields[3], fields[5])
                        for line in path.read_text(encoding="utf-8").splitlines()
                        if len(
                            fields := [normalize(field) for field in line.split("|")]
                        )
                        == 6
                    }
                position = source["section"].removeprefix("позиция ")
                found = (
                    position,
                    normalize(option["olympiad"]),
                    normalize(option["profile"]),
                    normalize(option["level"]),
                ) in catalog_text[path]
                if not found:
                    errors.append(
                        f"{label}: олимпиады и уровня нет в позиции {position}"
                    )
        sources = rule["sources"] + [
            source for option in rule["options"] for source in option.get("sources", [])
        ]
        for source in sources:
            path = ROOT / source["document"]
            key = (path, source["page"])
            if key not in source_text:
                if source["page"] is None:
                    text = path.read_text(encoding="utf-8")
                else:
                    if path not in readers:
                        readers[path] = PdfReader(path)
                    text = readers[path].pages[source["page"] - 1].extract_text() or ""
                source_text[key] = normalize(text)
            quote = normalize(source["quote"] or "")
            if not quote or quote not in source_text[key]:
                errors.append(
                    f"{label}: цитата не найдена: {source['document']}, "
                    f"страница {source['page']}"
                )
            checked += 1
    quota_rules = json.loads((ROOT / "data/catalog/quota_rights.json").read_bytes())
    for rule in quota_rules:
        for source in rule["sources"]:
            path = ROOT / source["document"]
            key = (path, source["page"])
            if key not in source_text:
                if path not in readers:
                    readers[path] = PdfReader(path)
                source_text[key] = normalize(
                    readers[path].pages[source["page"] - 1].extract_text() or ""
                )
            quote = normalize(source["quote"] or "")
            if not quote or quote not in source_text[key]:
                errors.append(
                    f"{rule['university']} {rule['quota']} {rule['basis']}: "
                    f"цитата не найдена на странице {source['page']}"
                )
            checked += 1
    for error in errors:
        print(error)
    print(
        f"Проверено олимпиадных записей: {len(rules)}; квотных: {len(quota_rules)}; "
        f"цитат: {checked}; расхождений: {len(errors)}."
    )
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
