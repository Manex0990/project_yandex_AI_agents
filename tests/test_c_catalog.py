import asyncio
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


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


def test_find_programs_over_stdio():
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
            assert [tool.name for tool in tools.tools] == ["find_programs"]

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

    asyncio.run(check_catalog())
