import asyncio
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCORE_CASE_EGE = {"Математика": 90, "Русский язык": 91, "Информатика": 89}


def test_university_aliases_cover_catalog():
    programs = json.loads((ROOT / "data/catalog/programs.json").read_bytes())
    aliases = json.loads((ROOT / "data/catalog/university_aliases.json").read_bytes())
    names = [entry["university"] for entry in aliases]
    chunks = [entry["chunk"] for entry in aliases if entry["chunk"] is not None]
    files = {path.stem for path in (ROOT / "data/corpus/chunks").glob("*.json")}
    assert len(names) == len(set(names)) == 60
    assert set(names) == {program["university"] for program in programs}
    assert len(chunks) == len(set(chunks))
    assert set(chunks) == files - {"Минобрнауки"}
    assert all(entry["short"] in entry["aliases"] for entry in aliases)


def test_coverage_report_covers_all_universities():
    programs = json.loads((ROOT / "data/catalog/programs.json").read_bytes())
    aliases = json.loads((ROOT / "data/catalog/university_aliases.json").read_bytes())
    report = (ROOT / "docs/coverage_report.md").read_text(encoding="utf-8")
    chunks = [entry["chunk"] for entry in aliases if entry["chunk"] is not None]
    count = sum(
        len(json.loads((ROOT / "data/corpus/chunks" / f"{name}.json").read_bytes()))
        for name in chunks
    )
    assert all(f"| {entry['short']} |" in report for entry in aliases)
    assert f"Вузов: {len(aliases)}; записей каталога: {len(programs)};" in report
    assert f"вузов с файлами чанков: {len(chunks)};" in report
    assert f"без файлов: {len(aliases) - len(chunks)}; чанков вузов: {count}." in report


def test_extracted_pilot_rows_have_sources():
    aliases = json.loads((ROOT / "data/catalog/university_aliases.json").read_bytes())
    names = {entry["university"] for entry in aliases}
    files = sorted((ROOT / "data/catalog/extracted").glob("*.json"))
    assert {path.stem for path in files} == {"НИУ МЭИ", "РГПУ имени Герцена", "СПбПУ"}
    for path in files:
        rows = json.loads(path.read_bytes())
        assert rows
        for row in rows:
            assert row["university"] in names
            assert (ROOT / row["document"]).is_file()
            assert row["page"] > 0
            assert re.fullmatch(r"\d{2}\.\d{2}\.\d{2}", row["code"])
            assert row["exams_raw"].strip()


def test_table_extraction_report_lists_pilots():
    report = (ROOT / "docs/table_extraction_report.md").read_text(encoding="utf-8")
    assert all(name in report for name in ("НИУ МЭИ", "РГПУ имени Герцена", "СПбПУ"))
    assert "## Пробелы корпуса" in report


def test_program_catalog_matches_control_totals():
    programs = json.loads((ROOT / "data/catalog/programs.json").read_bytes())
    datasets = (ROOT / "docs/DATASETS.md").read_text(encoding="utf-8")
    keys = set()
    universities = set()

    for program in programs:
        rank = program["raex_rank"]
        universities.add(rank)
        assert program["university"] and program["direction"]
        assert program["admissions"]
        assert urlsplit(program["source"]).hostname in {
            "ege.hse.ru",
            "abiturient.spbu.ru",
        }
        granularity = program["granularity"]
        assert granularity in {"program", "direction_group"}
        basis = program["score_basis"]
        if granularity == "program":
            assert program["program"]
            assert re.fullmatch(r"\d{2}\.\d{2}\.\d{2}", program["program_code"])
            assert basis == "entrance_exam_sum"
        else:
            assert program["program"] is None
            assert basis == "ege_per_subject"
        label = program["program"] or program["direction"]
        for year, funding in program["admissions"].items():
            assert 2011 <= int(year) <= 2025
            for kind, admission in funding.items():
                assert kind in {"budget", "paid"}
                key = (rank, granularity, program["direction"], label, year, kind)
                assert key not in keys
                keys.add(key)
                assert (
                    0
                    < admission["average_score"]
                    <= (100 if basis == "ege_per_subject" else 600)
                )
                assert urlsplit(admission["source"]).hostname in {
                    "ege.hse.ru",
                    "abiturient.spbu.ru",
                }

    for label, count in (
        ("Записи каталога с историей по годам", len(programs)),
        ("Число вузов в каталоге", len(universities)),
        ("Годовые наблюдения «вуз + запись + год + финансирование»", len(keys)),
    ):
        formatted = f"{count:,}".replace(",", " ")
        assert f"| {label} | {formatted} | {formatted} | да |" in datasets
    assert universities == set(range(1, 51)) | {56, 58, 59, 60, 63, 66, 67, 69, 78, 94}


def test_catalog_city_and_ege_have_separate_sources():
    programs = json.loads((ROOT / "data/catalog/programs.json").read_bytes())
    confirmed = 0
    for program in programs:
        assert program["city"]
        assert urlsplit(program["city_source"]).hostname == "raex-rr.com"
        if program["granularity"] == "direction_group":
            assert program["ege_subjects"] is None
            continue
        assert program["ege_subjects_year"] in {2024, 2025, 2026}
        source = urlsplit(program["ege_subjects_source"])
        assert source.hostname == "abiturient.spbu.ru" and source.fragment == "page=1"
        options = [set(option) for option in program["ege_subject_options"]]
        assert options and all(options)
        assert set(program["ege_subjects"]) == set.intersection(*options)
        assert isinstance(program["additional_entrance_exam"], bool)
        confirmed += 1
    assert confirmed == 79


def test_catalog_tools_over_stdio():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def check_catalog():
        server = StdioServerParameters(
            command=sys.executable, args=["-m", "app.mcp_server"], cwd=ROOT
        )
        async with (
            asyncio.timeout(20),
            stdio_client(server) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            tools = await session.list_tools()
            assert {tool.name for tool in tools.tools} == {
                "find_programs",
                "calc_score",
                "check_eligibility",
            }

            eligibility = await session.call_tool(
                "check_eligibility",
                {
                    "university": "НИУ МЭИ",
                    "program_code": "09.03.01",
                    "scores": {"Русский язык": 80, "Математика": 75, "Физика": 60},
                },
            )
            assert not eligibility.is_error
            assert eligibility.structured_content["status"] == "допущен"

            arguments = {
                "city": " Санкт-Петербург ",
                "direction": "01.03.01",
                "funding": "budget",
                "ege_subjects": ["Математика", "Русский язык", "Физика"],
                "ege_year": 2026,
            }
            result = await session.call_tool("find_programs", arguments)
            assert not result.is_error
            assert result.structured_content["total"] == 1
            (program,) = result.structured_content["programs"]
            assert program["program"] == "Математика"
            assert program["city"] == "Санкт-Петербург"
            assert program["source"].startswith("https://abiturient.spbu.ru/")
            assert program["ege_subjects_source"].endswith("VI_2026.pdf#page=1")
            assert set(program["admissions"]["2024"]) == {"budget"}

            for overrides in (
                {"city": "Москва"},
                {"ege_subjects": ["Математика", "Русский язык"]},
                {"ege_year": 2025},
                {"offset": 1},
            ):
                result = await session.call_tool("find_programs", arguments | overrides)
                assert not result.is_error
                assert result.structured_content == {
                    "programs": [],
                    "total": 1 if "offset" in overrides else 0,
                }

            result = await session.call_tool(
                "find_programs", {"direction": "Академическое пение", "funding": "paid"}
            )
            assert not result.is_error
            (program,) = result.structured_content["programs"]
            assert set(program["admissions"]["2024"]) == {"paid"}
            assert program["additional_entrance_exam"]

            score = await session.call_tool(
                "calc_score",
                {
                    "university": "СПбГУ",
                    "ege_scores": SCORE_CASE_EGE,
                    "achievements": ["techno_olymp_prize"],
                    "funding": "paid",
                },
            )
            assert not score.is_error
            assert score.structured_content["total_score"] == 280
            (achievement,) = score.structured_content["breakdown"]
            assert achievement["citation"]["source"].endswith("#page=27")

    asyncio.run(check_catalog())


@pytest.mark.parametrize(
    ("university", "funding", "achievements", "expected"),
    [
        ("МГУ", "budget", [], 270),
        ("МГУ", "budget", ["honors_document"], 276),
        ("МГУ", "budget", ["honors_document", "gto", "final_essay"], 280),
        ("СПбГУ", "paid", ["gto"], 280),
        ("СПбГУ", "budget", ["techno_olymp_prize"], 280),
        ("СПбГУ", "paid", ["gto", "techno_olymp_prize"], 280),
        ("СПбГУ", "budget", ["military_service", "spbu_olympiad"], 280),
        ("НИУ МЭИ", "budget", ["gto"], 274),
        ("НИУ МЭИ", "budget", ["gto", "abilimpics"], 280),
        ("НИУ ВШЭ", "paid", ["gto"], 272),
        ("НИУ ВШЭ", "budget", ["honors_document", "abilimpics"], 280),
        ("НИУ ВШЭ", "budget", ["vosh_final", "olympiad_special_rights"], 280),
        ("РАНХиГС", "budget", ["sport_master_international"], 280),
        ("РАНХиГС", "budget", ["sport_team_region", "sport_kms"], 275),
        ("РАНХиГС", "budget", ["olympiad_final", "academy_philology_final_prize"], 277),
        ("РУДН", "budget", ["military_service"], 275),
        ("РУДН", "budget", ["rudn_olympiad_winner", "rudn_olympiad_prize"], 278),
        ("РУДН", "budget", ["rudn_junior_math_winner", "rudn_junior_math_prize"], 278),
        ("РУДН", "budget", ["honors_document", "gto"], 280),
        ("РУДН", "budget", ["case_championship", "techno_leadership_accelerator"], 276),
        ("РУДН", "budget", ["honors_document", "presidential_library_winner"], 280),
        ("РУДН", "budget", ["unknown_achievement"], None),
        ("РАНХиГС", "paid", ["volunteering_100"], 273),
        (
            "РАНХиГС",
            "budget",
            ["honors_document", "honors_medal", "gto", "volunteering_100"],
            280,
        ),
        (
            "РАНХиГС",
            "budget",
            ["academy_philology_final_35", "academy_philology_final_prize"],
            277,
        ),
        ("Осакский университет", "budget", ["gto"], None),
    ],
)
def test_calc_score_matches_manual_cases(university, funding, achievements, expected):
    from app.mcp_server import calc_score

    result = calc_score(university, SCORE_CASE_EGE, achievements, funding=funding)
    assert result["total_score"] == expected
    if expected is None:
        assert result["status"] == "coefficient_unconfirmed"
        assert result["message"] == "коэффициент не подтверждён"
        assert result["breakdown"] == []
        return
    assert result["status"] == "ok"
    assert result["ege_score"] == 270
    assert result["achievement_score"] == expected - 270
    assert result["cap_citation"]["university"] == university
    for item in result["breakdown"]:
        citation = item["citation"]
        assert citation["university"] == university and citation["document"].endswith(
            ".pdf"
        )
        assert citation["source"].endswith(f"#page={citation['page']}")


def test_achievement_scores_data():
    rules = json.loads((ROOT / "data/catalog/achievement_scores.json").read_bytes())
    assert len(rules) == len({rule["university"] for rule in rules}) == 6
    for rule in rules:
        assert rule["year"] == 2026
        assert {"budget", "paid"} <= set(rule["funding"])
        assert rule["cap"] > 0 and rule["document"] and rule["source"]
        assert all(
            1 <= item["points"] <= 10 and item["page"] > 0
            for item in rule["achievements"].values()
        )


def test_calc_score_refuses_unsupported_achievement_or_year():
    from app.mcp_server import calc_score

    unsupported = calc_score("МГУ", SCORE_CASE_EGE, ["gto", "bvi"])
    assert unsupported["unconfirmed_achievements"] == ["bvi"]
    assert unsupported["total_score"] is None
    assert calc_score("МГУ", SCORE_CASE_EGE, ["gto"], year=2027)["total_score"] is None


def test_coord_rows_have_sources():
    aliases = json.loads((ROOT / "data/catalog/university_aliases.json").read_bytes())
    names = {entry["university"] for entry in aliases}
    files = sorted((ROOT / "data/catalog/extracted_coords").glob("*.json"))
    assert {path.stem for path in files} == {"НИУ МЭИ", "РГПУ имени Герцена", "СПбПУ"}
    for path in files:
        rows = json.loads(path.read_bytes())
        assert rows
        for row in rows:
            assert row["university"] in names
            assert (ROOT / row["document"]).is_file()
            assert row["page"] > 0
            assert re.fullmatch(r"\d{2}\.\d{2}\.\d{2}", row["code"])
            assert row["exams_raw"].strip()


def test_coord_report_lists_pilots():
    report = (ROOT / "docs/table_extraction_coords_report.md").read_text(encoding="utf-8")
    assert all(name in report for name in ("НИУ МЭИ", "РГПУ имени Герцена", "СПбПУ"))
    assert "Строкам нужна ручная проверка" in report


def test_check_eligibility_alternative_set():
    from app.mcp_server import check_eligibility

    result = check_eligibility(
        "СПбГУ", "05.03.02", {"География": 70, "Физика": 75, "Русский язык": 85}
    )
    assert result["status"] == "не подтверждено"
    assert "Физика" in result["matched_set"]
    assert all(check["status"] != "fail" for check in result["checks"])
    assert "programs" not in result


def test_check_eligibility_profile_required():
    from app.mcp_server import check_eligibility

    result = check_eligibility("СПбГУ", "38.03.01", {})
    assert result["status"] == "не подтверждено"
    assert "Экономика" in result["programs"]
    assert (
        "Экономика (с углубленным изучением экономики Китая и китайского языка)"
        in result["programs"]
    )


def test_check_eligibility_profile_mismatch():
    from app.mcp_server import check_eligibility

    result = check_eligibility(
        "СПбГУ",
        "38.03.01",
        {"Математика": 80, "География": 70, "Русский язык": 85},
        program="Экономика (с углубленным изучением экономики Китая и китайского языка)",
    )
    assert result["status"] == "не допущен"


def test_check_eligibility_minimum_fail():
    from app.mcp_server import check_eligibility

    result = check_eligibility(
        "НИУ МЭИ", "09.03.01", {"Русский язык": 39, "Математика": 80, "Физика": 70}
    )
    assert result["status"] == "не допущен"
    assert any(
        "Русский язык" in c["condition"]
        and "40" in c["detail"]
        and c["status"] == "fail"
        for c in result["checks"]
    )


def test_check_eligibility_eligible():
    from app.mcp_server import check_eligibility

    result = check_eligibility(
        "НИУ МЭИ", "09.03.01", {"Русский язык": 80, "Математика": 75, "Физика": 60}
    )
    assert result["status"] == "допущен"


def test_check_eligibility_additional_exam():
    from app.mcp_server import check_eligibility

    for passed, expected in ((None, "не подтверждено"), (False, "не допущен")):
        result = check_eligibility(
            "СПбГУ",
            "54.03.01",
            {"Литература": 70, "Русский язык": 80},
            program="Графический дизайн",
            additional_exam_passed=passed,
        )
        assert result["status"] == expected


def test_check_eligibility_same_sets_for_all_programs():
    from app.mcp_server import check_eligibility

    result = check_eligibility(
        "СПбГУ",
        "54.03.01",
        {"Литература": 70, "Русский язык": 80},
        additional_exam_passed=True,
    )
    assert result["same_sets_for_all_programs"] is True
    assert set(result["matched_set"]) == {"Литература", "Русский язык"}
    assert result["status"] == "не подтверждено"
    assert result["reason"] != "набор предметов зависит от программы"


def test_check_eligibility_no_rules():
    from app.mcp_server import check_eligibility

    result = check_eligibility("МГУ", "01.03.02", {})
    assert result["status"] == "не подтверждено"
    assert result["reason"] == "правила не подтверждены"
    assert result["sources"]
