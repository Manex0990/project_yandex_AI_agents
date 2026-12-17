import asyncio
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCORE_CASE_EGE = {"Математика": 90, "Русский язык": 91, "Информатика": 89}


@pytest.mark.parametrize(
    ("name", "canonical"),
    [
        ("Математика (профиль)", "Математика (профильная)"),
        ("МАТЕМАТИКА (профильный уровень)", "Математика (профильная)"),
        ("Математика базового уровня", "Математика (базовая)"),
        (
            "Информатика и информационно-коммуникационные технологии (ИКТ)",
            "Информатика",
        ),
        ("Русский", "Русский язык"),
        ("Общество", "Обществознание"),
        ("Английский", "Английский язык"),
        ("Немецкий", "Немецкий язык"),
        ("Французский", "Французский язык"),
        ("Испанский", "Испанский язык"),
        ("Китайский", "Китайский язык"),
        ("Иностранный", "Иностранный язык"),
    ],
)
def test_ege_subject_aliases(name, canonical):
    from app.mcp_server import ege_subject_key

    assert ege_subject_key(name) == ege_subject_key(canonical)


def test_form_math_alias_finds_programs_and_base_is_not_profile(tmp_path, monkeypatch):
    from app import mcp_server

    monkeypatch.setattr(mcp_server, "MCP_LOG_PATH", tmp_path / "calls.jsonl")
    filters = {
        "city": "Москва",
        "direction": "Информатика и вычислительная техника",
        "limit": 100,
    }
    subjects = ["Математика (профиль)", "Физика", "Русский язык", "Информатика"]
    result = mcp_server.find_programs(**filters, ege_subjects=subjects)
    canonical = mcp_server.find_programs(
        **filters, ege_subjects=["Математика (профильная)", *subjects[1:]]
    )
    assert result["total"] > 0 and result == canonical
    assert mcp_server.ege_subject_key(
        "Математика (базовая)"
    ) != mcp_server.ege_subject_key(subjects[0])
    with pytest.raises(ValueError, match="каждый предмет"):
        mcp_server.calc_score("МГУ", {"Математика (профиль)": 80, "Математика": 90})


def test_form_math_alias_through_stdio():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def check():
        server = StdioServerParameters(
            command=sys.executable,
            args=["-m", "app.mcp_server"],
            cwd=ROOT,
            env=dict(os.environ),
        )
        async with asyncio.timeout(30), stdio_client(server) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(
                    "find_programs",
                    {
                        "city": "Москва",
                        "direction": "Информатика и вычислительная техника",
                        "ege_subjects": [
                            "Математика (профиль)",
                            "Физика",
                            "Русский язык",
                            "Информатика",
                        ],
                    },
                )
                assert not result.is_error
                assert result.structured_content["total"] > 0

    asyncio.run(check())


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


def test_vshe_short_alias():
    aliases = json.loads((ROOT / "data/catalog/university_aliases.json").read_bytes())
    entry = next(item for item in aliases if item["short"] == "НИУ ВШЭ")
    assert "ВШЭ" in entry["aliases"]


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
            command=sys.executable,
            args=["-m", "app.mcp_server"],
            cwd=ROOT,
            env=dict(os.environ),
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
                "check_special_rights",
                "rank_chances",
                "estimate_cost",
                "find_other_level_programs",
            }

            from app.mcp_server import find_programs

            expected = find_programs.__wrapped__(direction="01.03.01", limit=1)
            first = await session.call_tool(
                "find_programs", {"direction": "01.03.01", "limit": 1}
            )
            assert first.structured_content == expected
            lines = (
                Path(os.environ["MCP_CALLS_PATH"])
                .read_text(encoding="utf-8")
                .splitlines()
            )
            assert len(lines) == 1
            record = json.loads(lines[0])
            assert record["tool"] == "find_programs" and record["outcome"] == "ok"
            assert set(record) == {
                "caller",
                "tool",
                "parameters",
                "time",
                "duration_ms",
                "outcome",
            }
            failed = await session.call_tool("find_programs", {"limit": 0})
            assert failed.is_error
            lines = (
                Path(os.environ["MCP_CALLS_PATH"])
                .read_text(encoding="utf-8")
                .splitlines()
            )
            assert len(lines) == 2 and json.loads(lines[-1])["outcome"] == "error"
            invalid = await session.call_tool("find_programs", {"limit": "не число"})
            assert invalid.is_error
            lines = (
                Path(os.environ["MCP_CALLS_PATH"])
                .read_text(encoding="utf-8")
                .splitlines()
            )
            assert len(lines) == 3 and json.loads(lines[-1])["outcome"] == "error"
            assert "не число" not in lines[-1]

            rights = await session.call_tool(
                "check_special_rights",
                {
                    "university": "СПбГУ",
                    "program_code": "01.03.02",
                    "program": "Современное программирование",
                    "kind": "vseros",
                    "stage": "заключительный",
                    "profile": "Математика",
                    "diploma": "winner",
                    "olympiad_year": 2022,
                },
            )
            assert not rights.is_error
            assert rights.structured_content["status"] == "право есть"
            assert rights.structured_content["right"] == "bvi"
            assert {"matches", "checks", "sources", "caveats"} <= set(
                rights.structured_content
            )

            quota = await session.call_tool(
                "check_special_rights",
                {
                    "university": "СПбГУ",
                    "quota": "special",
                    "quota_basis": "child_disability",
                    "quota_basis_confirmed": True,
                },
            )
            assert not quota.is_error
            assert quota.structured_content["status"] == "право есть"
            assert (
                quota.structured_content["matches"][0]["contest_admission"]
                == "не подтверждено"
            )

            route_score = await session.call_tool(
                "calc_score",
                {
                    "university": "СПбГУ",
                    "ege_scores": SCORE_CASE_EGE,
                    "route": "general",
                },
            )
            assert not route_score.is_error
            assert route_score.structured_content["route"] == "general"

            before_cost = len(
                Path(os.environ["MCP_CALLS_PATH"])
                .read_text(encoding="utf-8")
                .splitlines()
            )
            cost = await session.call_tool(
                "estimate_cost",
                {
                    "university": "СПбГУ",
                    "program_code": "46.03.01",
                    "program": "Археология",
                },
            )
            assert not cost.is_error
            assert cost.structured_content["status"] == "ok"
            lines = (
                Path(os.environ["MCP_CALLS_PATH"])
                .read_text(encoding="utf-8")
                .splitlines()
            )
            assert (
                len(lines) == before_cost + 1
                and json.loads(lines[-1])["outcome"] == "ok"
            )
            assert {
                "base",
                "applied",
                "conditional",
                "incompatible",
                "total",
                "sources",
                "caveats",
            } <= set(cost.structured_content)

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
            candidate = {
                "university": program["university"],
                "program_code": program["program_code"],
                "direction": program["direction"],
                "program": program["program"],
                "funding": "budget",
                "admission_status": "допущен",
                "comparison_confirmed": True,
            }
            ranked = await session.call_tool(
                "rank_chances",
                {
                    "score": program["admissions"]["2024"]["budget"]["average_score"]
                    + 5,
                    "score_basis": program["score_basis"],
                    "candidates": [candidate, candidate | {"admission_basis": "bvi"}],
                },
            )
            assert not ranked.is_error
            assert [
                item["status"] for item in ranked.structured_content["results"]
            ] == ["ok", "bvi"]
            assert ranked.structured_content["results"][0]["category"] == "надёжные"
            assert {
                "score",
                "average_score",
                "year",
                "score_basis",
                "delta",
                "funding",
                "caveats",
            } <= set(ranked.structured_content["results"][0])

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
    report = (ROOT / "docs/table_extraction_coords_report.md").read_text(
        encoding="utf-8"
    )
    assert all(name in report for name in ("НИУ МЭИ", "РГПУ имени Герцена", "СПбПУ"))
    assert "Строкам нужна ручная проверка" in report


def test_check_eligibility_alternative_set():
    from app.mcp_server import check_eligibility

    result = check_eligibility(
        "СПбГУ", "05.03.02", {"География": 70, "Физика": 75, "Русский язык": 85}
    )
    assert result["status"] == "допущен"
    assert "Физика" in result["matched_set"]
    assert result["program"].startswith("География")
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
        program=(
            "Экономика (с углубленным изучением экономики Китая и китайского языка)"
        ),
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
        "Донской ГТУ",
        "07.03.01",
        {"Математика": 70, "Русский язык": 70},
        additional_exam_passed=True,
    )
    assert result["same_sets_for_all_programs"] is True
    assert set(result["matched_set"]) == {"Математика", "Русский язык"}
    assert result["status"] == "допущен"


def test_check_eligibility_no_rules():
    from app.mcp_server import check_eligibility

    result = check_eligibility("СПбГУ", "99.99.99", {"Математика": 70})
    assert result["status"] == "не подтверждено"
    assert result["reason"] == "правила не подтверждены"
    assert result["sources"]


@pytest.mark.parametrize(
    ("stage", "year", "status"),
    [
        ("заключительный", 2022, "право есть"),
        ("заключительный", 2021, "права нет"),
        ("заключительный", None, "не подтверждено"),
        ("региональный", 2023, "права нет"),
    ],
)
def test_special_rights_vsosh_stage_and_year(stage, year, status):
    from app.mcp_server import check_special_rights

    result = check_special_rights(
        university="СПбГУ",
        program_code="01.03.02",
        program="Современное программирование",
        kind="vseros",
        stage=stage,
        profile="Математика",
        diploma="winner",
        class_year=9,
        olympiad_year=year,
    )
    assert result["status"] == status
    if year is None:
        assert result["reason"] == "год олимпиады не указан"


def test_special_rights_mpei_shared_options():
    rules = json.loads((ROOT / "data/catalog/olympiad_rights.json").read_bytes())
    mpei = [rule for rule in rules if rule["short"] == "НИУ МЭИ"]
    assert len(mpei) == 10
    assert all(rule["options"] == mpei[0]["options"] for rule in mpei)
    assert all("строки 1–27" in rule["note"] for rule in mpei)
    assert all(
        {78, 79} <= {source["page"] for source in rule["sources"]} for rule in mpei
    )


def test_special_rights_archaeology_history():
    from app.mcp_server import check_special_rights

    result = check_special_rights(
        university="СПбГУ",
        program_code="46.03.01",
        program="Археология",
        kind="vseros",
        stage="заключительный",
        profile="История",
        diploma="prize",
        olympiad_year=2023,
    )
    assert result["status"] == "право есть"
    assert result["right"] == "bvi"
    assert any(source["page"] == 52 for source in result["sources"])


def test_special_rights_listed_and_historical_level():
    from app.mcp_server import check_special_rights

    args = {
        "university": "СПбГУ",
        "program_code": "01.03.02",
        "program": "Современное программирование",
        "kind": "list",
        "olympiad": "Всероссийская олимпиада школьников «Высшая проба»",
        "profile": "Математика",
        "level": "I",
        "diploma": "prize",
        "class_year": 11,
        "ege_scores": {"Математика": 85},
    }
    current = check_special_rights(**args, olympiad_year=2026)
    assert current["status"] == "право есть"
    historical = check_special_rights(**args, olympiad_year=2023)
    assert historical["status"] == "право есть"
    assert historical["caveats"]
    assert any(item["status"] == "информационно" for item in historical["checks"])
    mismatch = check_special_rights(**(args | {"level": "II"}), olympiad_year=2026)
    assert mismatch["status"] == "права нет"
    assert any(source["page"] == 81 for source in mismatch["sources"])


def test_special_rights_requires_program_for_multiple_programs():
    from app.mcp_server import check_special_rights

    result = check_special_rights(university="СПбГУ", program_code="01.03.02")
    assert result["status"] == "не подтверждено"
    assert result["reason"] == "набор зависит от программы"
    assert len(result["programs"]) == 3


def test_eligibility_preserves_program_choice_for_olympiad():
    from app.mcp_server import check_eligibility

    result = check_eligibility(
        "СПбГУ",
        "01.03.02",
        {},
        admission_basis="bvi",
        olympiad={
            "kind": "vseros",
            "stage": "заключительный",
            "profile": "Математика",
            "diploma": "winner",
            "olympiad_year": 2023,
        },
    )
    assert result["status"] == "не подтверждено"
    assert result["reason"] == "набор зависит от программы"
    assert len(result["programs"]) == 3


@pytest.mark.parametrize(
    ("coverage", "status"),
    [("full", "права нет"), ("partial", "не подтверждено")],
)
def test_special_rights_missing_profile_depends_on_coverage(
    tmp_path, monkeypatch, coverage, status
):
    from app import mcp_server

    rules = json.loads((ROOT / "data/catalog/olympiad_rights.json").read_bytes())
    rule = next(
        rule for rule in rules if rule["program"] == "Современное программирование"
    )
    rule["coverage"] = coverage
    path = tmp_path / "rights.json"
    path.write_text(json.dumps([rule], ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(mcp_server, "OLYMPIAD_RIGHTS_PATH", path)
    result = mcp_server.check_special_rights(
        university="СПбГУ",
        program_code="01.03.02",
        program="Современное программирование",
        kind="vseros",
        stage="заключительный",
        profile="Неизвестный профиль",
        diploma="winner",
        olympiad_year=2023,
    )
    assert result["status"] == status


@pytest.mark.parametrize(
    ("score", "status"), [(80, "право есть"), (70, "не подтверждено")]
)
def test_special_rights_mpei_minimum(score, status):
    from app.mcp_server import check_special_rights

    rules = json.loads((ROOT / "data/catalog/olympiad_rights.json").read_bytes())
    option = next(option for option in rules[0]["options"] if option["kind"] == "list")
    result = check_special_rights(
        university="НИУ МЭИ",
        program_code="09.03.01",
        kind="list",
        olympiad=option["olympiad"],
        profile=option["profile"],
        level=option["level"],
        diploma="winner",
        class_year=11,
        olympiad_year=2026,
        ege_scores={"Математика": score},
    )
    assert result["status"] == status


def test_special_rights_olympiad_dataset_mgu():
    from app.mcp_server import check_special_rights

    result = check_special_rights(
        university="МГУ",
        program_code="01.05.01",
        program="Фундаментальные математика и механика",
        kind="list",
        olympiad="Московская олимпиада школьников",
        profile="Математика",
        level="I",
        diploma="winner",
        class_year=11,
        olympiad_year=2025,
        ege_scores={"Математика": 80},
    )
    assert result["status"] == "право есть"
    assert result["right"] == "bvi"
    assert result["matches"][0]["campaign"] == 2026


def test_special_rights_olympiad_dataset_hse_vseros():
    from app.mcp_server import check_special_rights

    result = check_special_rights(
        university="НИУ ВШЭ",
        program_code="01.03.01",
        program="Математика",
        kind="vseros",
        stage="заключительный",
        profile="Математика",
        diploma="winner",
        class_year=11,
        olympiad_year=2025,
        ege_scores={"Математика": 80},
    )
    assert result["status"] == "право есть"
    assert result["right"] == "bvi"
    assert "перечень установлен отдельным актом" not in result["reason"]


def test_special_rights_olympiad_dataset_unknown_olympiad():
    from app.mcp_server import check_special_rights

    result = check_special_rights(
        university="РУДН",
        program_code="01.03.01",
        kind="list",
        olympiad="Несуществующая олимпиада",
        profile="Математика",
        level="I",
        diploma="winner",
        class_year=11,
        olympiad_year=2025,
    )
    assert result["status"] == "не подтверждено"
    assert result["reason"] == "олимпиада не упомянута в правилах программы"


def test_estimate_cost_unconfirmed_period():
    from app.mcp_server import estimate_cost

    result = estimate_cost(
        university="АлтГУ",
        program_code="41.03.01",
    )
    assert result["status"] == "не подтверждено"
    assert result["base"]["period_confirmed"] is False
    assert any("период" in caveat for caveat in result["caveats"])


def test_find_other_level_programs_taganrog():
    from app.mcp_server import find_other_level_programs

    result = find_other_level_programs(city="Таганрог")
    assert result["total"] == 6
    assert all(row["city"] == "Таганрог" for row in result["programs"])


def test_eligibility_special_category_spbu():
    from app.mcp_server import check_eligibility

    result = check_eligibility(
        "СПбГУ",
        "01.03.01",
        {"Математика": 100, "Информатика": 100, "Русский язык": 100},
        applicant_group="Лица отдельных категорий по сноске ¹",
    )
    assert result["status"] == "допущен"
    assert result["applicant_group"] == "Лица отдельных категорий по сноске ¹"


@pytest.mark.parametrize(
    ("basis", "difference", "category"),
    [
        ("entrance_exam_sum", 5, "надёжные"),
        ("entrance_exam_sum", 4.9, "средние"),
        ("entrance_exam_sum", -5, "амбициозные"),
        ("entrance_exam_sum", -4.9, "средние"),
        ("ege_per_subject", 0.5, "надёжные"),
        ("ege_per_subject", 0.49, "средние"),
        ("ege_per_subject", -0.5, "амбициозные"),
        ("ege_per_subject", -0.49, "средние"),
    ],
)
def test_rank_chances_boundaries(monkeypatch, basis, difference, category):
    from app import mcp_server

    program = dict(mcp_server.read_catalog()[0])
    program["score_basis"] = basis
    program["admissions"] = {
        "2025": {"budget": {"average_score": 70, "source": "источник-2025"}},
        "2026": {"budget": {"average_score": 99, "source": "источник-2026"}},
    }
    monkeypatch.setattr(mcp_server, "read_catalog", lambda: [program])
    candidate = {
        "university": program["university"],
        "direction": program["direction"],
        "program": program["program"],
        "funding": "budget",
        "admission_status": "допущен",
        "comparison_confirmed": True,
    }
    candidate["achievements"] = ["gto"]
    result = mcp_server.rank_chances(70 + difference, basis, [candidate])
    entry = result["results"][0]
    assert entry["status"] == "ok" and entry["category"] == category
    assert entry["year"] == 2025 and entry["source"] == "источник-2025"
    assert entry["delta"] == pytest.approx(difference)
    assert any("укрупнённой группе" in caveat for caveat in entry["caveats"])
    assert "не гарантия" in result["message"]


def test_rank_chances_refusals_and_order(monkeypatch):
    from app import mcp_server

    program = dict(mcp_server.read_catalog()[0])
    program["score_basis"] = "entrance_exam_sum"
    programs = []
    candidates = []
    for index, average in enumerate((105, 97, 95, 99)):
        direction = f"Направление {index}"
        programs.append(
            dict(
                program,
                direction=direction,
                admissions={
                    "2025": {"budget": {"average_score": average, "source": "источник"}}
                },
            )
        )
        candidates.append(
            {
                "university": program["university"],
                "direction": direction,
                "program": program["program"],
                "funding": "budget",
                "admission_status": "допущен",
                "comparison_confirmed": True,
            }
        )
    monkeypatch.setattr(mcp_server, "read_catalog", lambda: programs)
    result = mcp_server.rank_chances(100, "entrance_exam_sum", candidates)
    assert [item["delta"] for item in result["results"]] == [5, 3, 1, -5]
    base = candidates[0]
    assert (
        mcp_server.rank_chances(
            100, "entrance_exam_sum", [base | {"admission_basis": "bvi"}]
        )["results"][0]["status"]
        == "bvi"
    )
    bvi = mcp_server.rank_chances(None, None, [base | {"route": "bvi"}])["results"][0]
    assert bvi["status"] == "bvi" and bvi["category"] is None
    assert bvi["average_score"] is None and bvi["year"] is None
    assert (
        mcp_server.rank_chances(None, "entrance_exam_sum", [base])["results"][0][
            "status"
        ]
        == "no_category"
    )
    assert (
        mcp_server.rank_chances(100, "ege_per_subject", [base])["results"][0]["status"]
        == "no_category"
    )
    assert (
        mcp_server.rank_chances(
            100, "entrance_exam_sum", [base | {"admission_status": "не подтверждено"}]
        )["results"][0]["status"]
        == "no_category"
    )
    assert (
        mcp_server.rank_chances(
            100, "entrance_exam_sum", [base | {"comparison_confirmed": False}]
        )["results"][0]["status"]
        == "no_category"
    )
    assert (
        mcp_server.rank_chances(100, "entrance_exam_sum", [base], campaign=2025)[
            "results"
        ][0]["status"]
        == "no_category"
    )


def test_rank_chances_rejects_mixed_scales(monkeypatch):
    from app import mcp_server

    program = dict(mcp_server.read_catalog()[0])
    program["score_basis"] = "ege_per_subject"
    program["admissions"] = {
        "2025": {
            "budget": {
                "average_score": 70,
                "source": "источник",
                "score_basis": "ege_per_subject",
            },
            "paid": {
                "average_score": 210,
                "source": "источник",
                "score_basis": "entrance_exam_sum",
            },
        }
    }
    monkeypatch.setattr(mcp_server, "read_catalog", lambda: [program])
    candidate = {
        "university": program["university"],
        "direction": program["direction"],
        "program": program["program"],
        "funding": "budget",
        "admission_status": "допущен",
        "comparison_confirmed": True,
    }
    result = mcp_server.rank_chances(75, "ege_per_subject", [candidate])["results"][0]
    assert result["status"] == "no_category" and "шкал" in result["reason"]


def test_rank_chances_uses_passing_score_2026(monkeypatch):
    from app import mcp_server

    monkeypatch.setattr(mcp_server, "read_catalog", list)
    candidate = {
        "university": "Московский государственный университет имени М.В. Ломоносова",
        "direction": "Космические исследования и космонавтика",
        "program": "Космические исследования и космонавтика",
        "program_code": "01.05.01",
        "funding": "budget",
        "admission_status": "допущен",
        "comparison_confirmed": True,
    }
    entry = mcp_server.rank_chances(366, "entrance_exam_sum", [candidate])["results"][0]
    assert entry["status"] == "ok" and entry["category"] == "надёжные"
    assert entry["basis"] == "passing_score_2026"
    assert entry["passing_score"] == 360 and entry["passing_year"] == 2026
    assert entry["source"].startswith("https://")

    with_gto = dict(candidate, achievements=["золотой знак ГТО", "gto"])
    rows = mcp_server.rank_chances(
        363,
        "entrance_exam_sum",
        [candidate, with_gto, dict(candidate, achievements=["?"])],
    )["results"]
    assert [r["category"] for r in rows] == ["надёжные", "средние", None]
    assert rows[0]["score"] == 365 and rows[0]["delta"] == 5
    assert rows[0]["achievement_score"] == 2 and rows[0]["exam_score"] == 363
    assert rows[0]["achievement_breakdown"][0]["citation"]["page"] == 21
    assert rows[2]["unconfirmed_achievements"] == ["?"]

    ambiguous = dict(
        candidate,
        direction="Прикладная математика и информатика",
        program="Построение систем искусственного интеллекта",
        program_code="01.03.02",
    )
    entry = mcp_server.rank_chances(420, "entrance_exam_sum", [ambiguous])["results"][0]
    assert entry["status"] == "no_category"
    assert "несколько конкурсных групп" in entry["reason"]
    assert len(entry["passing_options"]) > 1


def test_estimate_cost_confirmed_fee_and_unknown_benefit():
    from app.mcp_server import estimate_cost

    confirmed = estimate_cost("СПбГУ", "46.03.01", "Археология")
    assert confirmed["status"] == "ok"
    assert confirmed["base"]["year"] == 2026
    assert confirmed["base"]["amount_rub_per_year"] == 342200
    assert confirmed["total"] == 342200
    assert confirmed["sources"]

    result = estimate_cost(
        "СПбГУ", "46.03.01", "Археология", benefits=[{"code": "unknown"}]
    )
    assert result["status"] == "не подтверждено"
    assert result["base"]["amount_rub_per_year"] == 342200
    assert result["total"] == 342200
    assert result["discounts"] == []
    assert result["conditional"][0]["reason"] == "льгота не подтверждена"


def test_estimate_cost_lists_faculty_options():
    from app.mcp_server import estimate_cost

    result = estimate_cost("МГУ", "40.03.01", "Юриспруденция")
    assert result["status"] == "не подтверждено"
    assert result["reason"] == "тариф зависит от факультета: уточните программу"
    assert len(result["options"]) == 2


def test_find_programs_returns_passing_scores():
    from app.mcp_server import find_programs

    result = find_programs(
        direction="01.03.01", city="Санкт-Петербург", funding="budget"
    )
    groups = result["programs"][0]["passing_scores"]["groups"]
    assert groups[0]["competition"] == "Основные места в рамках КЦП"
    assert all(group["competition"] != "Платные места" for group in groups)


def test_find_programs_returns_current_program_tuition():
    from app.mcp_server import find_programs

    result = find_programs(
        city="Санкт-Петербург", direction="Археология", funding="paid"
    )
    program = next(
        item for item in result["programs"] if item["program"] == "Археология"
    )
    assert program["latest_tuition"]["amount_rub_per_year"] == 342200
    assert program["latest_tuition"]["year"] == 2026
    assert program["latest_tuition"]["basis"] == "current"
    assert program["latest_tuition"]["source"]


def test_find_programs_uses_2026_rules_when_catalog_has_no_sets():
    from app.mcp_server import find_programs

    result = find_programs(
        city="Казань",
        direction="Информатика и вычислительная техника",
        ege_year=2026,
        ege_subjects=["Математика", "Русский язык", "Физика"],
        funding="budget",
    )
    assert result["total"] >= 1
    assert all(item["ege_match"] == "совпадает" for item in result["programs"])


def test_check_eligibility_filters_funding():
    from app.mcp_server import check_eligibility

    scores = {"Математика": 55, "Русский язык": 55, "Физика": 55}
    args = {
        "university": "Финансовый университет",
        "program_code": "27.03.05",
        "program": "Управление цифровыми инновациями",
        "scores": scores,
    }
    assert check_eligibility(**args, funding="budget")["status"] == "не допущен"
    assert check_eligibility(**args, funding="paid")["status"] == "допущен"


def test_find_programs_can_return_unconfirmed_and_historical_price():
    from app.mcp_server import find_programs

    filters = {
        "ege_subjects": ["Русский язык", "Биология", "Химия"],
        "city": "Москва",
        "direction": "Биология",
        "funding": "paid",
    }
    assert 1 not in {item["raex_rank"] for item in find_programs(**filters)["programs"]}
    result = find_programs(**filters, include_unconfirmed=True)
    program = next(item for item in result["programs"] if item["raex_rank"] == 1)
    assert program["program"] is None
    assert program["display_name"] == "Группа направлений: Биология"
    assert program["ege_match"] == "не подтверждено"
    assert program["latest_tuition"]["amount_rub_per_year"] == 310500
    assert program["latest_tuition"]["year"] == 2017
    assert program["latest_tuition"]["basis"] == "historical"
    assert program["latest_tuition"]["source"]


def test_find_programs_does_not_include_confirmed_mismatches():
    from app.mcp_server import find_programs

    result = find_programs(
        city="Санкт-Петербург",
        direction="01.03.01",
        ege_year=2026,
        ege_subjects=["Русский язык", "Биология", "Химия"],
        include_unconfirmed=True,
    )
    assert not any(item["program"] == "Математика" for item in result["programs"])


def test_find_programs_marks_old_ege_requirements_unconfirmed():
    from app.mcp_server import find_programs

    result = find_programs(
        city="Санкт-Петербург",
        direction="50.03.03",
        ege_year=2026,
        include_unconfirmed=True,
    )
    old = next(item for item in result["programs"] if item["ege_subjects_year"] == 2024)
    assert old["ege_match"] == "не подтверждено"


def test_cost_base_marks_real_historical_price():
    from app.mcp_server import cost_base, read_catalog

    entry = next(
        item
        for item in read_catalog()
        if item["university"] == "Санкт-Петербургский государственный университет"
        and cost_base(item, 2026) is not None
    )
    base = cost_base(entry, 2026)
    assert base["year"] < 2026 and base["basis"] == "historical"
    assert base["source"] and base["amount_rub_per_year"] > 0


def test_mcp_log_has_no_input(tmp_path, monkeypatch):
    from app import mcp_server

    log_path = tmp_path / "mcp_calls.jsonl"
    monkeypatch.setattr(mcp_server, "MCP_LOG_PATH", log_path)
    monkeypatch.setenv("LLM_API_KEY", "secret_test_key")
    mcp_server.calc_score("МГУ", SCORE_CASE_EGE, [])
    mcp_server.calc_score("МГУ", SCORE_CASE_EGE, ["secret_input"])
    with pytest.raises(ValueError):
        mcp_server.find_programs(limit=0)
    entries = [
        json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()
    ]
    assert [entry["outcome"] for entry in entries] == ["ok", "refusal", "error"]
    assert all(
        set(entry) == {"caller", "tool", "parameters", "time", "duration_ms", "outcome"}
        for entry in entries
    )
    assert entries[0]["parameters"] == ["university", "ege_scores", "achievements"]
    assert entries[2]["parameters"] == ["limit"]
    text = log_path.read_text(encoding="utf-8")
    assert all(
        value not in text
        for value in ("secret_input", "secret_test_key", "МГУ", "Математика")
    )


def test_log_all_tools_and_nested_call(tmp_path, monkeypatch):
    from app import mcp_server

    log_path = tmp_path / "calls.jsonl"
    monkeypatch.setattr(mcp_server, "MCP_LOG_PATH", log_path)
    mcp_server.find_programs(limit=1)
    mcp_server.calc_score("МГУ", SCORE_CASE_EGE)
    mcp_server.check_eligibility("НИУ МЭИ", "09.03.01", {})
    mcp_server.check_special_rights("СПбГУ")
    mcp_server.rank_chances(None, None, [])
    mcp_server.estimate_cost("СПбГУ", "46.03.01", "Археология")
    mcp_server.calc_score(
        "СПбГУ",
        {},
        admission_basis="bvi",
        program_code="01.03.02",
        program="Современное программирование",
        olympiad={
            "kind": "vseros",
            "stage": "заключительный",
            "profile": "Математика",
            "diploma": "winner",
            "olympiad_year": 2023,
        },
    )
    entries = [
        json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()
    ]
    assert [entry["tool"] for entry in entries] == [
        "find_programs",
        "calc_score",
        "check_eligibility",
        "check_special_rights",
        "rank_chances",
        "estimate_cost",
        "calc_score",
    ]
    assert all(
        entry["caller"] == "неизвестен" and entry["duration_ms"] >= 0
        for entry in entries
    )


def test_logging_failure_does_not_change_answer(tmp_path, monkeypatch):
    from app import mcp_server

    expected = mcp_server.find_programs.__wrapped__(limit=1)
    monkeypatch.setattr(mcp_server, "MCP_LOG_PATH", tmp_path)
    with pytest.warns(UserWarning, match="Не удалось записать журнал"):
        actual = mcp_server.find_programs(limit=1)
    assert actual == expected


def test_calc_score_olympiad_routes_and_duplicate_guard():
    from app.mcp_server import calc_score

    olympiad = {
        "kind": "vseros",
        "stage": "заключительный",
        "profile": "Математика",
        "diploma": "winner",
        "olympiad_year": 2023,
    }
    args = {
        "university": "СПбГУ",
        "program_code": "01.03.02",
        "program": "Современное программирование",
        "olympiad": olympiad,
    }
    bvi = calc_score(**args, ege_scores={}, admission_basis="bvi")
    assert bvi["status"] == "bvi" and bvi["total_score"] is None
    score = calc_score(
        **args,
        ege_scores={"Математика": 80, "Информатика": 89, "Русский язык": 91},
        admission_basis="score_100",
        replacement_subject="Математика",
    )
    assert score["status"] == "ok" and score["total_score"] == 280
    assert score["applied_replacement"]["score"] == 100
    assert score["applied_replacement"]["original_score"] == 80
    assert any(
        item.get("original_score") == 80 and item["score"] == 100
        for item in score["breakdown"]
    )
    distinct = calc_score(
        **args,
        ege_scores={"Математика": 80, "Информатика": 89, "Русский язык": 91},
        achievements=["gto"],
        achievements_independent=True,
        admission_basis="score_100",
        replacement_subject="Математика",
    )
    assert distinct["total_score"] == 290
    assert distinct["achievement_score"] == 10
    blocked = calc_score(
        **args,
        ege_scores=SCORE_CASE_EGE,
        achievements=["gto"],
        admission_basis="score_100",
        replacement_subject="Математика",
    )
    assert blocked["status"] == "route_unconfirmed"
    assert blocked["total_score"] is None


def test_bvi_diploma_is_not_counted_as_achievement():
    from app.mcp_server import calc_score

    result = calc_score(
        "СПбГУ",
        {"Математика": 90},
        achievements=["spbu_olympiad"],
        program_code="01.03.02",
        program="Современное программирование",
        route="bvi",
        olympiad={
            "kind": "list",
            "olympiad": (
                "Олимпиада школьников Санкт-Петербургского "
                "государственного университета"
            ),
            "profile": "Математика",
            "level": "I",
            "diploma": "winner",
            "class_year": 11,
            "olympiad_year": 2026,
        },
        achievements_independent=True,
    )
    assert result["status"] == "route_unconfirmed"
    assert result["total_score"] is None
    assert "повторного учёта" in result["message"]


def test_eligibility_uses_confirmed_olympiad_right():
    from app.mcp_server import check_eligibility

    olympiad = {
        "kind": "vseros",
        "stage": "заключительный",
        "profile": "Математика",
        "diploma": "winner",
        "olympiad_year": 2023,
    }
    args = {
        "university": "СПбГУ",
        "program_code": "01.03.02",
        "program": (
            "Современное программирование "
            "(с дополнительной квалификацией «Программист»)"
        ),
        "olympiad": olympiad,
    }
    bvi = check_eligibility(**args, scores={}, admission_basis="bvi")
    assert bvi["status"] == "допущен"
    assert bvi["right_sources"]
    assert bvi["matched_set"] == []
    paid = check_eligibility(**args, scores={}, admission_basis="bvi", funding="paid")
    assert paid["status"] == "не подтверждено"
    replaced = check_eligibility(
        **args,
        scores={"Математика": 20, "Информатика": 90, "Русский язык": 90},
        admission_basis="score_100",
        replacement_subject="Математика",
    )
    assert replaced["status"] == "допущен"
    assert replaced["applied_replacement"]["score"] == 100
    assert (
        "Математика" in replaced["matched_set"]
        or "Математика (профильная)" in replaced["matched_set"]
    )
    unknown = check_eligibility(
        **(args | {"olympiad": olympiad | {"olympiad_year": None}}),
        scores={},
        admission_basis="bvi",
    )
    assert unknown["status"] == "не подтверждено"


@pytest.mark.parametrize("quota", ["special", "separate", "target"])
def test_unchecked_quota_is_not_treated_as_general(quota):
    from app.mcp_server import calc_score, check_eligibility

    eligibility = check_eligibility("НИУ МЭИ", "09.03.01", SCORE_CASE_EGE, quota=quota)
    assert eligibility["status"] == "не подтверждено"
    assert eligibility["checks"][0]["condition"] == "основание квоты"
    score = calc_score("НИУ МЭИ", SCORE_CASE_EGE, quota=quota)
    assert score["status"] == "route_unconfirmed"
    assert score["total_score"] is None


@pytest.mark.parametrize(
    ("university", "code", "quota", "basis", "page"),
    [
        ("СПбГУ", "01.03.02", "special", "child_disability", 19),
        ("НИУ МЭИ", "09.03.01", "separate", "hero_russia", 13),
    ],
)
def test_quota_basis_is_separate_from_admission(university, code, quota, basis, page):
    from app.mcp_server import check_eligibility, check_special_rights

    result = check_eligibility(
        university,
        code,
        SCORE_CASE_EGE,
        quota=quota,
        quota_basis=basis,
        quota_basis_confirmed=True,
    )
    assert result["checks"][0]["status"] == "ok"
    assert result["sources"][0]["page"] == page
    assert result["status"] == "не подтверждено"
    right = check_special_rights(
        university=university,
        program_code=code,
        quota=quota,
        quota_basis=basis,
        quota_basis_confirmed=True,
    )
    assert right["status"] == "право есть"
    assert right["right"] == quota
    assert right["matches"][0]["contest_admission"] == "не подтверждено"
    if university == "НИУ МЭИ":
        exam = next(
            item
            for item in right["checks"]
            if item["condition"] == "вступительные испытания"
        )
        assert exam["status"] == "информационно"
        assert any(source["page"] == 14 for source in exam["sources"])


def test_target_quota_uses_2026_dataset():
    from app.mcp_server import check_special_rights

    result = check_special_rights(
        university="СПбГУ",
        program_code="01.03.01",
        quota="target",
        quota_basis="target_contract",
        quota_basis_confirmed=True,
    )
    assert result["status"] == "право есть"
    assert result["matches"][0]["seats"] >= 5
    seats = next(
        check for check in result["checks"] if check["condition"] == "места квоты"
    )
    assert seats["status"] == "информационно"
    assert "мест" in seats["detail"]


def test_quota_basis_citations_match_pdf():
    from pypdf import PdfReader

    from scripts.check_olympiad_rights import normalize

    rules = json.loads((ROOT / "data/catalog/quota_rights.json").read_bytes())
    assert len(rules) == 16
    for rule in rules:
        for source in rule["sources"]:
            page = PdfReader(ROOT / source["document"]).pages[source["page"] - 1]
            assert normalize(source["quote"]) in normalize(page.extract_text() or "")


def test_profile_is_not_a_confirmation_exam():
    from app.mcp_server import olympiad_profile_matches

    text = "Профиль «экономика», предмет «математика»."
    assert olympiad_profile_matches(text, "Экономика")
    for subject in ("математика", "экон", "", "  "):
        assert not olympiad_profile_matches(text, subject)
