"""test_a_agents.py — реестр A: контракт обмена, промпты, цикл агентов."""

import json
import os
import re
from pathlib import Path

import pytest

from app import config, orchestrator
from app.orchestrator import validate_admission_options, validate_exchange
from app.providers import yandex

REPO_ROOT = Path(__file__).resolve().parents[1]
PROMPTS = REPO_ROOT / "app" / "prompts"
ADMISSION_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "admission_profile.json"

FAKE_ADMISSION_PROGRAMS = {
    "programs": [
        {
            "university": "Тестовый вуз",
            "program": "Прикладная информатика",
            "city": "Санкт-Петербург",
            "direction": "информатика",
            "source": "https://example.org/program",
            "admissions": {
                "2026": {
                    "paid": {
                        "tuition_rub_per_year": 300000,
                        "source": "https://example.org/program",
                    }
                }
            },
        }
    ],
    "total": 1,
}


def admission_profile():
    """Профиль v2 из фикстуры (БВИ, квота, платные предпочтения)."""
    return json.loads(ADMISSION_FIXTURE.read_text(encoding="utf-8"))


def schema_exchange_examples():
    """Примеры файлов обмена из блоков кода SCHEMA.md (блоки с полем kind)."""
    schema = (REPO_ROOT / "docs" / "SCHEMA.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```[a-z]*\n(.*?)```", schema, flags=re.DOTALL)
    return [block for block in blocks if "kind:" in block]


def role_prompt(role_file):
    """Текст промпт-шаблона роли из app/prompts/."""
    return (PROMPTS / role_file).read_text(encoding="utf-8")


def test_schema_exchange_examples_valid():
    examples = schema_exchange_examples()
    assert examples, "в SCHEMA.md пропал пример файла обмена"
    for example in examples:
        assert validate_exchange(example) == []


def test_broken_exchange_rejected():
    broken = (REPO_ROOT / "tests" / "fixtures" / "exchange_broken.md").read_text(
        encoding="utf-8"
    )
    errors = validate_exchange(broken)
    assert errors, "сломанный пример прошёл валидацию"


def live_client():
    """Клиент Yandex AI Studio для живого прогона; без флага — пропуск."""
    from dotenv import load_dotenv
    from openai import OpenAI

    load_dotenv(REPO_ROOT / ".env")
    api_key = os.environ.get("YANDEX_API_KEY")
    base_url = os.environ.get("YANDEX_BASE_URL")
    model = os.environ.get("YANDEX_MODEL_MAIN")
    if not (api_key and base_url and model):
        pytest.skip("нет ключей подключения в .env — живой прогон недоступен")
    if os.environ.get("RUN_LIVE_API") != "1":
        pytest.skip("живой прогон A1.2: запустите с RUN_LIVE_API=1")
    return OpenAI(api_key=api_key, base_url=base_url), model


@pytest.mark.parametrize(
    "role_file, question",
    [
        (
            "searcher.md",
            "Сдавал информатику на 82, ищу бюджет в Санкт-Петербурге.",
        ),
        (
            "searcher.md",
            "Подойдёт ли программа «прикладная математика» в Москве с баллом 240?",
        ),
        (
            "layer.md",
            "Какие предметы нужны для поступления на «экономику»?",
        ),
    ],
    ids=["searcher-budget", "searcher-program", "layer-subjects"],
)
def test_live_roles_on_real_api(role_file, question):
    """A1.2: короткие вопросы обеим ролям на реальном API (D-02, моков нет)."""
    client, model = live_client()
    answer = (
        client.chat.completions.create(
            model=model,
            max_tokens=config.MAX_TOKENS,
            messages=[
                {"role": "system", "content": role_prompt(role_file)},
                {"role": "user", "content": question},
            ],
        )
        .choices[0]
        .message.content
    )
    assert answer and answer.strip(), f"{role_file}: пустой ответ модели"
    if role_file == "layer.md":
        assert "данных нет" in answer or "не подтвержд" in answer, (
            "Юрист без чанков обязан ответить честным отказом"
        )


def test_a16_bvi_without_score(monkeypatch, tmp_path):
    """A1.6: БВИ по диплому — без расчёта баллов и ранга; состояние conditional."""
    calls = []

    def fake_find_programs(**kwargs):
        calls.append("find_programs")
        return json.loads(json.dumps(FAKE_ADMISSION_PROGRAMS))

    def unexpected_calc_batch(jobs):
        calls.append("calc_score")
        raise AssertionError("БВИ не должен вызывать расчёт баллов")

    monkeypatch.setattr(orchestrator, "_find_programs", fake_find_programs)
    monkeypatch.setattr(orchestrator, "_calc_score_batch", unexpected_calc_batch)
    result = orchestrator.admission_routes("bvi", admission_profile())
    assert calls == ["find_programs"], "БВИ не должен вызывать расчёт и ранг"
    assert result["options"]
    assert all(option["competition"] == "БВИ" for option in result["options"])
    assert all(option["score"] is None for option in result["options"])
    assert all(option["confirmation"] == "conditional" for option in result["options"])
    assert validate_admission_options(result["options"]) == []


def test_a16_hundred_points_with_score(monkeypatch, tmp_path):
    """A1.6: право на 100 баллов относится к конкретному испытанию — расчёт с ним."""
    calls = []

    def fake_find_programs(**kwargs):
        calls.append("find_programs")
        return json.loads(json.dumps(FAKE_ADMISSION_PROGRAMS))

    def fake_calc_batch(jobs):
        calls.append("calc_score")
        assert jobs[0]["ege_scores"][profile_olympiad_exam] == 100, (
            "100 баллов должны попасть в расчёт по испытанию диплома"
        )
        return [
            {
                "status": "ok",
                "total_score": sum(job["ege_scores"].values()),
                "breakdown": [],
                "message": None,
            }
            for job in jobs
        ]

    profile = admission_profile()
    profile_olympiad_exam = profile["olympiads"][0]["exam_to_confirm"]
    monkeypatch.setattr(orchestrator, "_find_programs", fake_find_programs)
    monkeypatch.setattr(orchestrator, "_calc_score_batch", fake_calc_batch)
    result = orchestrator.admission_routes("hundred_points", profile)
    assert calls == ["find_programs", "calc_score"]
    assert result["options"]
    assert all(option["confirmation"] == "conditional" for option in result["options"])


def test_a16_two_independent_grounds(monkeypatch, tmp_path):
    """A1.6: два независимых основания → отдельные варианты одной программы."""
    calls = []

    def fake_find_programs(**kwargs):
        calls.append("find_programs")
        return json.loads(json.dumps(FAKE_ADMISSION_PROGRAMS))

    def fake_calc_batch(jobs):
        calls.append("calc_score")
        return [
            {
                "status": "ok",
                "total_score": sum(job["ege_scores"].values()),
                "breakdown": [],
                "message": None,
            }
            for job in jobs
        ]

    monkeypatch.setattr(orchestrator, "_find_programs", fake_find_programs)
    monkeypatch.setattr(orchestrator, "_calc_score_batch", fake_calc_batch)
    profile = admission_profile()
    profile["declared_grounds"] = ["квота", "целевое обучение"]
    result = orchestrator.admission_routes("full_match", profile)
    competitions = [option["competition"] for option in result["options"]]
    assert competitions.count("общий") >= 1
    assert competitions.count("квота") == 1
    assert competitions.count("целевой") == 1
    programs = [option["program"] for option in result["options"]]
    assert programs.count(programs[0]) == len(programs), "варианты разных программ"


def test_a16_full_match_ranks_chances(monkeypatch):
    """A1.6: общий конкурс получает ранжирование rank_chances."""

    def fake_find_programs(**kwargs):
        return json.loads(json.dumps(FAKE_ADMISSION_PROGRAMS))

    def fake_calc_batch(jobs):
        return [
            {
                "status": "ok",
                "total_score": sum(job["ege_scores"].values()),
                "breakdown": [],
                "message": None,
            }
            for job in jobs
        ]

    def fake_rank_batch(programs, ege_scores, campaign, funding, achievements=None):
        return {
            (p["university"], p["program"], p["direction"]): {
                "category": "надёжные",
                "status": "ok",
                "reason": "сравнение с проходным баллом 2026",
            }
            for p in programs
        }, 1

    monkeypatch.setattr(orchestrator, "_find_programs", fake_find_programs)
    monkeypatch.setattr(orchestrator, "_calc_score_batch", fake_calc_batch)
    monkeypatch.setattr(orchestrator, "_rank_chances_batch", fake_rank_batch)
    result = orchestrator.admission_routes("full_match", admission_profile())
    general = next(
        option for option in result["options"] if option["competition"] == "общий"
    )
    assert general["ranking"]["category"] == "надёжные"
    assert result["calls"].count("rank_chances") == 2
    assert any(o["competition"] == "платное" for o in result["options"])
    assert not any(
        "rank_chances ещё не реализован" in notice for notice in result["notice"]
    )


def test_a16_narrow_question_about_achievements(monkeypatch, tmp_path):
    """A1.6: узкий вопрос об ИД — только calc_score, без find_programs."""
    calls = []

    def fake_calc_batch(jobs):
        calls.append("calc_score")
        return [
            {
                "status": "ok",
                "total_score": sum(job["ege_scores"].values())
                + 10 * len(job.get("achievements") or ()),
                "breakdown": [],
                "message": None,
            }
            for job in jobs
        ]

    def unexpected_find_programs(**kwargs):
        calls.append("find_programs")
        raise AssertionError("узкий вопрос об ИД не должен вызывать find_programs")

    monkeypatch.setattr(orchestrator, "_find_programs", unexpected_find_programs)
    monkeypatch.setattr(orchestrator, "_calc_score_batch", fake_calc_batch)
    result = orchestrator.admission_routes(
        "narrow_achievements", admission_profile(), universities=("МГУ",)
    )
    assert calls == ["calc_score"]
    assert len(result["options"]) == 1
    assert result["options"][0]["university"] == "МГУ"


def test_a16_paid_scenario_call_sequence(monkeypatch, tmp_path):
    """A1.6: платный сценарий — find_programs(funding=paid), затем стоимость."""
    calls = []

    def fake_find_programs(**kwargs):
        calls.append("find_programs")
        assert kwargs.get("budget") is False, "платный сценарий фильтрует funding"
        return json.loads(json.dumps(FAKE_ADMISSION_PROGRAMS))

    monkeypatch.setattr(orchestrator, "_find_programs", fake_find_programs)
    result = orchestrator.admission_routes("paid", admission_profile())
    assert calls == ["find_programs"]
    assert result["calls"] == ["find_programs", "cost"]
    assert result["options"]
    assert all(option["cost"]["rub"] == 300000 for option in result["options"])
    assert validate_admission_options(result["options"]) == []


def test_a17_multiple_olympiads_variants(monkeypatch, tmp_path):
    """A1.7: несколько олимпиад → вариант на каждое испытание."""
    profile = admission_profile()
    profile["olympiads"] = [
        {
            "name": "Технологическая олимпиада",
            "result": "победитель",
            "profile": "информатика",
            "exam_to_confirm": "информатика",
        },
        {
            "name": "Олимпиада РАНХиГС",
            "result": "победитель",
            "profile": "экономика",
            "exam_to_confirm": "обществознание",
        },
    ]
    seen_scores = []

    def fake_find_programs(**kwargs):
        return json.loads(json.dumps(FAKE_ADMISSION_PROGRAMS))

    def fake_calc_batch(jobs):
        seen_scores.extend(dict(job["ege_scores"]) for job in jobs)
        return [
            {
                "status": "ok",
                "total_score": sum(job["ege_scores"].values()),
                "breakdown": [],
                "message": None,
            }
            for job in jobs
        ]

    monkeypatch.setattr(orchestrator, "_find_programs", fake_find_programs)
    monkeypatch.setattr(orchestrator, "_calc_score_batch", fake_calc_batch)
    result = orchestrator.admission_routes("hundred_points", profile)
    assert result["calls"] == ["find_programs", "calc_score", "calc_score"]
    competitions = " | ".join(option["competition"] for option in result["options"])
    assert "информатика" in competitions
    assert "обществознание" in competitions
    assert seen_scores[0]["информатика"] == 100
    assert seen_scores[1]["обществознание"] == 100


def test_a17_score_update_rechecks(monkeypatch, tmp_path):
    """A1.7: исправление подтверждающего балла — проверка для нового профиля."""

    def fake_find_programs(**kwargs):
        return json.loads(json.dumps(FAKE_ADMISSION_PROGRAMS))

    def fake_calc_batch(jobs):
        return [
            {
                "status": "ok",
                "total_score": sum(job["ege_scores"].values()),
                "breakdown": [],
                "message": None,
            }
            for job in jobs
        ]

    monkeypatch.setattr(orchestrator, "_find_programs", fake_find_programs)
    monkeypatch.setattr(orchestrator, "_calc_score_batch", fake_calc_batch)
    totals = []
    for math_score in (74, 90):
        profile = admission_profile()
        profile["ege_scores"]["математика"] = math_score
        result = orchestrator.admission_routes("hundred_points", profile)
        # право на 100 баллов замещает балл по испытанию (информатика)
        totals.append(result["options"][0]["score"]["total"])
    assert totals == [245, 261]


def test_a17_campaign_change_updates_options(monkeypatch, tmp_path):
    """A1.7: смена кампании — варианты несут новую кампанию."""
    for campaign in ("приём 2026", "приём 2027"):
        profile = admission_profile()
        profile["campaign"] = campaign
        result = orchestrator.admission_routes("bvi", profile)
        assert all(option["campaign"] == campaign for option in result["options"])


def test_a17_achievements_with_quota(monkeypatch, tmp_path):
    """A1.7: сочетание ИД и квоты — общий с ИД и отдельная квота."""
    seen_achievements = []

    def fake_find_programs(**kwargs):
        return json.loads(json.dumps(FAKE_ADMISSION_PROGRAMS))

    def fake_calc_batch(jobs):
        seen_achievements.extend((job["funding"], job["achievements"]) for job in jobs)
        return [
            {
                "status": "ok",
                "total_score": sum(job["ege_scores"].values())
                + 10 * len(job.get("achievements") or ()),
                "breakdown": [],
                "message": None,
            }
            for job in jobs
        ]

    monkeypatch.setattr(orchestrator, "_find_programs", fake_find_programs)
    monkeypatch.setattr(orchestrator, "_calc_score_batch", fake_calc_batch)
    profile = admission_profile()
    profile["declared_grounds"] = ["квота"]
    result = orchestrator.admission_routes("full_match", profile)
    general = next(
        option for option in result["options"] if option["competition"] == "общий"
    )
    quota = next(
        option for option in result["options"] if option["competition"] == "квота"
    )
    assert general["score"]["total"] == 247
    assert quota["confirmation"] == "conditional"
    assert seen_achievements == [
        ("budget", ["gto", "honors_document"]),
        ("paid", ["gto", "honors_document"]),
    ]


def test_round_limit_fourth_never_starts(monkeypatch, tmp_path):
    """A1.3: лимит раундов — 4-й не начинается (поток цикла, детерминированно)."""
    calls = []

    def fake_ask(role_file, data_block):
        calls.append(role_file)
        round_no = int(re.search(r"Текущий раунд: (\d+)", data_block).group(1))
        if role_file == "searcher.md":
            return (
                (
                    f"kind: programs\nround: {round_no}\n\n## СПИСОК\n"
                    "1. «Тестовая программа», Тестовый вуз — балл 100, шанс: надёжная\n"
                    "Ориентир по статистике, не гарантия.\n"
                ),
                10,
            )
        return (
            (
                f"kind: remarks\nround: {round_no}\n\n## ЗАМЕЧАНИЯ\n"
                "1. Тестовый вуз → Правила приёма → с. 1: условие не подтверждено\n"
            ),
            10,
        )

    monkeypatch.setattr(orchestrator, "_ask", fake_ask)
    monkeypatch.setattr(orchestrator, "_find_programs", lambda **kwargs: "[]")
    monkeypatch.setattr(orchestrator, "EXCHANGE", tmp_path)
    result = orchestrator.run_cycle("Проверка лимита раундов.")
    assert result["rounds_used"] == config.MAX_ROUNDS
    assert result["stop_reason"] == "max_rounds"
    assert len(calls) == config.MAX_ROUNDS * 2


def test_portfolio_filters_map_form_labels():
    """Лейблы формы портфеля канонизируются: «Математика (профиль)» → «Математика»."""
    portfolio = {
        "ege_scores": {"Математика (профиль)": 100, "Русский язык": 80},
        "budget": True,
        "city": "Москва",
    }
    filters = orchestrator._portfolio_filters(json.dumps(portfolio, ensure_ascii=False))
    assert filters["subjects"] == ["Математика", "Русский язык"]
    assert filters["city"] == "Москва" and filters["budget"] is True


def test_tool_block_explains_empty_filters_result(monkeypatch):
    """Пустой результат даже без предметного фильтра — ДАННЫЕ объясняют причину."""
    monkeypatch.setattr(
        orchestrator, "_find_programs", lambda **kwargs: {"programs": [], "total": 0}
    )
    portfolio = json.dumps(
        {"ege_scores": {"Математика (профиль)": 100}, "city": "Осака"},
        ensure_ascii=False,
    )
    block, programs, ranks = orchestrator._tool_data_block(portfolio)
    assert programs == []
    assert "предметный фильтр снят" in block
    assert "совпадений 0 при фильтрах портфеля" in block
    assert "Осака" in block


def test_tool_block_falls_back_without_subject_filter(monkeypatch):
    """Предметный фильтр дал пустоту при заданном городе → повтор без предметов."""
    calls = []

    def fake_find_programs(**kwargs):
        calls.append(dict(kwargs))
        if kwargs.get("subjects") is None:
            return {
                "programs": [
                    {
                        "university": "МГУ",
                        "program": None,
                        "direction": "Экономика",
                        "source": "https://example.org",
                    }
                ],
                "total": 1,
            }
        return {"programs": [], "total": 0}

    monkeypatch.setattr(orchestrator, "_find_programs", fake_find_programs)
    portfolio = json.dumps(
        {"ege_scores": {"Математика (профиль)": 100}, "city": "Москва"},
        ensure_ascii=False,
    )
    block, programs, ranks = orchestrator._tool_data_block(portfolio)
    assert len(calls) == 2 and calls[1].get("subjects") is None
    assert programs and programs[0]["university"] == "МГУ"
    assert "предметный фильтр снят" in block
    assert "совпадений 0" not in block


def test_tool_block_no_comment_without_filters(monkeypatch):
    """Без портфеля комментарий о фильтрах не добавляется."""
    monkeypatch.setattr(
        orchestrator, "_find_programs", lambda **kwargs: {"programs": [], "total": 0}
    )
    block, _, _ = orchestrator._tool_data_block("")
    assert "Комментарий оркестратора" not in block


def test_run_cycle_stream_emits_deltas_and_final(monkeypatch, tmp_path):
    """SSE-стык (ТЗ 3-1): статусы агентов, дельты текста и финал цикла."""

    def fake_stream(role_file, data_block, stats=None):
        round_no = int(re.search(r"Текущий раунд: (\d+)", data_block).group(1))
        if role_file == "searcher.md":
            yield "kind: programs\n"
            yield (
                f"round: {round_no}\n\n## СПИСОК\n"
                "1. «Тестовая программа», Тестовый вуз — 227\n"
            )
        else:
            yield "kind: remarks\n"
            yield (
                f"round: {round_no}\n\n## ЗАМЕЧАНИЯ\n"
                "Тестовый вуз → Правила приёма → с. 1: условие не подтверждено\n"
            )
        if stats is not None:
            stats["tokens"] = 21

    monkeypatch.setattr(yandex, "ask_role_stream", fake_stream)
    monkeypatch.setattr(orchestrator, "_find_programs", lambda **kwargs: "[]")
    monkeypatch.setattr(orchestrator, "EXCHANGE", tmp_path)
    events = list(orchestrator.run_cycle_stream("Проверка стрима."))
    statuses = [e for e in events if e["event"] == "status"]
    deltas = [e for e in events if e["event"] == "delta"]
    final = [e for e in events if e["event"] == "final"][-1]
    assert [s["agent"] for s in statuses].count("Подборщик") == config.MAX_ROUNDS
    assert any(s["agent"] == "Юрист" for s in statuses)
    searcher_text = "".join(d["text"] for d in deltas if d["agent"] == "Подборщик")
    assert "## СПИСОК" in searcher_text
    assert final["stop_reason"] == "max_rounds"
    assert "Тестовая программа" in final["reply"]
    assert final["sources"] == ["Тестовый вуз → Правила приёма → с. 1"]
    assert final["total_tokens"] == config.MAX_ROUNDS * 2 * 21


def test_parse_program_rows_various_formats():
    """Парсер СПИСОК: шапка «|» — колонки по смыслу вопроса; базовый формат."""
    header_reply = (
        "kind: programs\nround: 1\n\n## СПИСОК\n"
        "Вуз | Льгота | Условие\n"
        "НИУ ВШЭ | победа во ВсОШ (диплом I–II степени) | "
        "поступление без вступительных испытаний\n"
    )
    columns, rows = orchestrator._parse_program_rows(header_reply)
    assert columns == ["Вуз", "Льгота", "Условие"]
    assert rows == [
        [
            "НИУ ВШЭ",
            "победа во ВсОШ (диплом I–II степени)",
            "поступление без вступительных испытаний",
        ]
    ]

    base_reply = (
        "kind: programs\nround: 1\n\n## СПИСОК\n"
        "Информатика и вычислительная техника, МГТУ имени Баумана, "
        "87.5, надёжные\n"
        "1. «Тестовая программа», Тестовый вуз — балл 227, шанс: надёжная\n"
        "Бизнес-информатика, Санкт-Петербургский государственный университет, "
        "227, категория не определена\n"
        "\nОриентир по статистике, не гарантия.\n"
    )
    columns, rows = orchestrator._parse_program_rows(base_reply)
    assert columns is None
    assert rows == [
        [
            "Информатика и вычислительная техника",
            "МГТУ имени Баумана",
            "87.5",
            "надёжные",
        ],
        ["Тестовая программа", "Тестовый вуз", "227", "надёжная"],
        [
            "Бизнес-информатика",
            "Санкт-Петербургский государственный университет",
            "227",
            "категория не определена",
        ],
    ]
    assert orchestrator._parse_program_rows(
        "kind: programs\nround: 1\n\n## ЗАМЕЧАНИЯ\n"
    ) == (None, [])


def test_rank_batch_groups_scales_and_scores(monkeypatch):
    """B2.4: вызов rank_chances на каждую шкалу; показатель по DATASETS §4."""
    captured = {}

    def fake_mcp_calls(items):
        captured["items"] = items
        answers = []
        for _, arguments in items:
            answers.append(
                {
                    "results": [
                        {
                            "university": candidate["university"],
                            "program": candidate["program"],
                            "direction": candidate["direction"],
                            "category": "надёжные",
                            "status": "ok",
                            "reason": "сопоставимость подтверждена вызывающей стороной",
                        }
                        for candidate in arguments["candidates"]
                    ]
                }
            )
        return answers

    monkeypatch.setattr(orchestrator, "_mcp_calls", fake_mcp_calls)
    programs = [
        {
            "university": "Вуз А",
            "direction": "Д1",
            "program": "П1",
            "program_code": "01.03.01",
            "score_basis": "entrance_exam_sum",
        },
        {
            "university": "Вуз Б",
            "direction": "Д2",
            "program": None,
            "score_basis": "ege_per_subject",
        },
    ]
    ranks, calls_used = orchestrator._rank_chances_batch(
        programs, {"математика": 90, "русский язык": 70}, 2026, "budget", ["gto"]
    )
    assert calls_used == 2
    by_basis = {item[1]["score_basis"]: item[1] for item in captured["items"]}
    assert by_basis["entrance_exam_sum"]["candidates"][0]["achievements"] == ["gto"]
    assert "achievements" not in by_basis["ege_per_subject"]["candidates"][0]
    assert by_basis["entrance_exam_sum"]["score"] == 160
    assert by_basis["ege_per_subject"]["score"] == 80
    candidate = by_basis["entrance_exam_sum"]["candidates"][0]
    assert candidate["admission_status"] == "допущен"
    assert candidate["comparison_confirmed"] is True
    assert candidate["funding"] == "budget"
    assert ranks[("Вуз А", "П1", "Д1")]["category"] == "надёжные"
    assert ranks[("Вуз Б", None, "Д2")]["category"] == "надёжные"


def test_rank_batch_degrades_on_mcp_failure(monkeypatch):
    """Сбой rank_chances — reason на каждом кандидате, категории не выдумываются."""
    monkeypatch.setattr(
        orchestrator,
        "_mcp_calls",
        lambda items: [{"__error__": "поток прерван"}],
    )
    programs = [
        {
            "university": "Вуз А",
            "direction": "Д1",
            "program": "П1",
            "score_basis": "entrance_exam_sum",
        },
    ]
    ranks, calls_used = orchestrator._rank_chances_batch(
        programs, {"математика": 90}, 2026, "budget"
    )
    assert calls_used == 1
    entry = ranks[("Вуз А", "П1", "Д1")]
    assert entry["category"] is None
    assert "поток прерван" in entry["reason"]


def test_full_match_ranks_by_history(monkeypatch, tmp_path):
    """B2.4: общий вариант несёт категорию из rank_chances (формула DATASETS §4)."""

    def fake_find_programs(**kwargs):
        return json.loads(json.dumps(FAKE_ADMISSION_PROGRAMS))

    def fake_calc_batch(jobs):
        return [
            {
                "status": "ok",
                "total_score": sum(job["ege_scores"].values()),
                "breakdown": [],
                "message": None,
            }
            for job in jobs
        ]

    def fake_rank_batch(programs, ege_scores, campaign, funding, achievements=None):
        return {
            (p["university"], p["program"], p["direction"]): {
                "category": "надёжные",
                "status": "ok",
                "reason": "сопоставимость подтверждена вызывающей стороной",
            }
            for p in programs
        }, 1

    monkeypatch.setattr(orchestrator, "_find_programs", fake_find_programs)
    monkeypatch.setattr(orchestrator, "_calc_score_batch", fake_calc_batch)
    monkeypatch.setattr(orchestrator, "_rank_chances_batch", fake_rank_batch)
    result = orchestrator.admission_routes("full_match", admission_profile())
    ranked = [
        option for option in result["options"] if option["competition"] == "общий"
    ]
    assert ranked and all(
        option["ranking"]["category"] == "надёжные" for option in ranked
    )
    assert "rank_chances" in result["calls"]
    assert not any("ещё не реализован" in notice for notice in result["notice"])


def test_tool_block_includes_rank_chances(monkeypatch):
    """ДАННЫЕ Подборщика получают категории из rank_chances (searcher.md, B2.4)."""
    monkeypatch.setattr(
        orchestrator,
        "_find_programs",
        lambda **kwargs: json.loads(json.dumps(FAKE_ADMISSION_PROGRAMS)),
    )
    monkeypatch.setattr(
        orchestrator,
        "_rank_chances_batch",
        lambda programs, ege_scores, campaign, funding, achievements=None: (
            {
                ("Тестовый вуз", "Прикладная информатика", "информатика"): {
                    "category": "средние",
                    "status": "ok",
                    "university": "Тестовый вуз",
                    "program": "Прикладная информатика",
                    "direction": "информатика",
                    "reason": "сопоставимость подтверждена вызывающей стороной",
                }
            },
            1,
        ),
    )
    portfolio = json.dumps(
        {
            "ege_scores": {"Математика (профиль)": 82, "Русский язык": 71},
            "budget": True,
            "city": "Санкт-Петербург",
            "direction": "информатика",
        },
        ensure_ascii=False,
    )
    block, _, ranks = orchestrator._tool_data_block(portfolio)
    assert "rank_chances →" in block
    assert "средние" in block and "Тестовый вуз" in block
    assert (
        ranks[("Тестовый вуз", "Прикладная информатика", "информатика")]["category"]
        == "средние"
    )


def test_tool_block_hints_missing_scores(monkeypatch):
    """Без баллов ЕГЭ в портфеле — честная пометка вместо выдуманных категорий."""
    monkeypatch.setattr(
        orchestrator,
        "_find_programs",
        lambda **kwargs: json.loads(json.dumps(FAKE_ADMISSION_PROGRAMS)),
    )
    monkeypatch.setattr(
        orchestrator,
        "_rank_chances_batch",
        lambda *args, **kwargs: pytest.fail("ранжирование без баллов не вызывается"),
    )
    block, _, _ = orchestrator._tool_data_block("{}")
    assert "баллы ЕГЭ не заданы" in block


def test_write_exchange_extracts_section_from_reasoning(monkeypatch, tmp_path):
    """GLM-стиль (D-41): размышления и подразделы до секции срезаются,
    файл собирается из «## СПИСОК»; блок <think> вырезается."""
    monkeypatch.setattr(orchestrator, "EXCHANGE", tmp_path)
    answer = (
        "<think>Проанализирую выдачу и выберу релевантные программы.</think>\n\n"
        "Сначала проанализирую данные.\n\n## Анализ\nМГУ — 100 групп.\n\n"
        "## СПИСОК\n1. «Тестовая программа», Тестовый вуз — 227, шанс: надёжные\n\n"
        "Ориентир по статистике, не гарантия\n"
    )
    text, errors = orchestrator._write_exchange("programs", 1, answer)
    assert errors == []
    assert text.startswith("kind: programs\nround: 1\n\n## СПИСОК")
    assert "Анализ" not in text
    assert "Проанализирую выдачу" not in text


def test_write_exchange_honest_invalid_without_section(monkeypatch, tmp_path):
    """Секции нет вовсе (чистые размышления) — честный invalid, не выдумка."""
    monkeypatch.setattr(orchestrator, "EXCHANGE", tmp_path)
    text, errors = orchestrator._write_exchange(
        "programs", 1, "Я ещё думаю над ответом."
    )
    assert errors and any("нет секции" in item for item in errors)
    assert "## СПИСОК" not in text


def test_write_exchange_answer_without_list(monkeypatch, tmp_path):
    """Справочный вопрос (D-48): ОТВЕТ без СПИСОК — плейсхолдер в контракте."""
    monkeypatch.setattr(orchestrator, "EXCHANGE", tmp_path)
    answer = (
        "## ОТВЕТ\nПобеда во ВсОШ даёт особые права: БВИ или 100 баллов.\n"
        "В чанках ВШЭ конкретных льгот не найдено — данных нет.\n"
    )
    text, errors = orchestrator._write_exchange("programs", 1, answer)
    assert errors == []
    assert "Справочный вопрос" in text and "## ОТВЕТ" in text
    columns, rows = orchestrator._parse_program_rows(text)
    assert rows == [["Справочный вопрос: ответ в секции «ОТВЕТ» ниже", "", "", ""]]


def test_parse_program_rows_also_section():
    """Рубрика «ТАКЖЕ РАССМОТРИТЕ» парсится отдельно от СПИСОК (D-42)."""
    reply = (
        "kind: programs\nround: 1\n\n## СПИСОК\n"
        "1. «Информатика», ВШЭ — 87.5, шанс: средние\n\n"
        "## ТАКЖЕ РАССМОТРИТЕ\n| Вуз | Программа | Средний балл | Шанс |\n"
        "| РАНХиГС | «Бизнес-информатика» | 74.2 | надёжные |\n"
    )
    columns, rows = orchestrator._parse_program_rows(reply)
    assert columns is None
    assert rows == [["Информатика", "ВШЭ", "87.5", "средние"]]
    also_columns, also_rows = orchestrator._parse_program_rows(
        reply, "ТАКЖЕ РАССМОТРИТЕ"
    )
    assert also_columns == ["Вуз", "Программа", "Средний балл", "Шанс"]
    assert also_rows == [["РАНХиГС", "Бизнес-информатика", "74.2", "надёжные"]]


def test_validate_exchange_allows_also_section():
    """Секция после «## СПИСОК» не нарушает контракт — заморожена только первая."""
    text = (
        "kind: programs\nround: 1\n\n## СПИСОК\n"
        "1. «Программа», Вуз — 227, шанс: надёжные\n\n"
        "## ТАКЖЕ РАССМОТРИТЕ\n1. «Смежная», Вуз — 210, шанс: надёжные\n"
    )
    assert orchestrator.validate_exchange(text) == []


def test_run_cycle_retries_when_searcher_lost_section(monkeypatch, tmp_path):
    """GLM израсходовал лимит на размышления и отдал пустой контент — повтор."""
    monkeypatch.setattr(orchestrator, "EXCHANGE", tmp_path)
    monkeypatch.setattr(orchestrator, "_find_programs", lambda **kwargs: "[]")
    monkeypatch.setattr(
        orchestrator, "_corpus_block", lambda *args, **kwargs: "нет чанков"
    )
    searcher_calls = 0

    def fake_ask(role_file, data_block, **kwargs):
        nonlocal searcher_calls
        round_no = int(re.search(r"Текущий раунд: (\d+)", data_block).group(1))
        if role_file == "searcher.md":
            searcher_calls += 1
            if searcher_calls == 1:
                return ("Я анализирую данные.", 100)
            return (
                f"kind: programs\nround: {round_no}\n\n## СПИСОК\n"
                "1. «Тестовая программа», Тестовый вуз — 227, шанс: надёжные\n",
                100,
            )
        remarks = (
            "Претензий к списку нет; по условиям, которых нет в чанках, — данных нет."
        )
        return (
            f"kind: remarks\nround: {round_no}\n\n## ЗАМЕЧАНИЯ\n{remarks}\n",
            10,
        )

    monkeypatch.setattr(orchestrator, "_ask_role", fake_ask)
    result = orchestrator.run_cycle("Проверка ретрая.")
    assert searcher_calls == 2
    assert result["stop_reason"] == "no_claims"
    assert "Тестовая программа" in result["reply"]


def test_latest_cost_prefers_2026_tariff():
    """Цена карточки: тариф latest_tuition 2026 важнее исторического приёма (D-44)."""
    program = {
        "latest_tuition": {
            "year": 2026,
            "amount_rub_per_year": 350000,
            "basis": "current",
        },
        "admissions": {"2024": {"paid": {"tuition_rub_per_year": 210000}}},
    }
    assert orchestrator._latest_cost(program) == {
        "year": 2026,
        "rub": 350000,
        "basis": "current",
    }
    program.pop("latest_tuition")
    assert orchestrator._latest_cost(program) == {
        "year": "2024",
        "rub": 210000,
        "basis": "historical",
    }
    assert orchestrator._latest_cost({}) is None


def test_extract_answer_text():
    """Секция «## ОТВЕТ» — текст справочного ответа (D-48); без секции — пусто."""
    reply = (
        "kind: programs\nround: 1\n\n## СПИСОК\n"
        "1. «Прикладная информатика», ВШЭ — 87.5, категория не определена\n\n"
        "## ОТВЕТ\nПобеда во ВсОШ даёт особые права: БВИ или 100 баллов.\n"
        "В чанках ВШЭ конкретных льгот не найдено — данных нет.\n"
    )
    text = orchestrator._extract_answer_text(reply)
    assert "особые права" in text and "данных нет" in text
    assert "## " not in text
    assert orchestrator._extract_answer_text("## СПИСОК\n«Программа»") == ""


def test_also_considered_rows_from_ranks():
    """Fallback-рубрика (D-42): низшие средние выдачи, секция модели в приоритете."""
    ranks = {
        ("ВШЭ", "Экономика", "Экономика"): {
            "category": "амбициозные",
            "average_score": 92.5,
            "year": 2025,
        },
        ("РАНХиГС", "Бизнес-информатика", None): {
            "category": "надёжные",
            "average_score": 74.2,
            "year": 2025,
        },
        ("МГУ", "Почвоведение", "Почвоведение"): {"average_score": 79.3, "year": 2025},
        ("ВШЭ", None, "Филология"): {"average_score": 80.1},
        ("МИФИ", "Без среднего", "Кибернетика"): {"category": "средние"},
    }
    rows = orchestrator._also_considered_rows("## СПИСОК\n«Что-то»", ranks)
    assert rows == [
        ["Бизнес-информатика", "РАНХиГС", "74.2 (зачислены 2025 г.)", "надёжные"],
        ["Почвоведение", "МГУ", "79.3 (зачислены 2025 г.)", "категория не определена"],
        ["Филология", "ВШЭ", "80.1", "категория не определена"],
        ["Экономика", "ВШЭ", "92.5 (зачислены 2025 г.)", "амбициозные"],
    ]
    assert orchestrator._also_considered_rows("## ТАКЖЕ РАССМОТРИТЕ", ranks) is None
    assert orchestrator._also_considered_rows("## СПИСОК", {}) is None


def test_run_cycle_returns_reply_and_citations(monkeypatch, tmp_path):
    """Стык с вебом (ТЗ 3-1): run_cycle возвращает список и цитаты Юриста."""

    def fake_ask(role_file, data_block):
        round_no = int(re.search(r"Текущий раунд: (\d+)", data_block).group(1))
        if role_file == "searcher.md":
            body = "1. «Тестовая программа», Тестовый вуз — балл 227, шанс: надёжная\n"
            return (f"kind: programs\nround: {round_no}\n\n## СПИСОК\n{body}", 10)
        return (
            f"kind: remarks\nround: {round_no}\n\n## ЗАМЕЧАНИЯ\n"
            "Тестовый вуз → Правила приёма → с. 1: условие не подтверждено\n",
            10,
        )

    monkeypatch.setattr(orchestrator, "_ask", fake_ask)
    monkeypatch.setattr(orchestrator, "_find_programs", lambda **kwargs: "[]")
    monkeypatch.setattr(orchestrator, "EXCHANGE", tmp_path)
    result = orchestrator.run_cycle("Проверка стыка с вебом.")
    assert result["stop_reason"] == "max_rounds"
    assert "Тестовая программа" in result["reply"], "reply без списка программ"
    assert result["sources"] == ["Тестовый вуз → Правила приёма → с. 1"]


def test_timeout_on_unreachable_endpoint(monkeypatch):
    """A1.3: недоступный endpoint — понятная ошибка соединения после ретраев."""
    from openai import APIConnectionError

    monkeypatch.setenv("YANDEX_API_KEY", "test-key")
    monkeypatch.setenv("YANDEX_BASE_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("YANDEX_MODEL_MAIN", "gpt://test/model")
    monkeypatch.setattr(config, "TIMEOUT_SEC", 2)
    with pytest.raises(APIConnectionError):
        yandex.ask_role("layer.md", "проверка таймаута")


def test_live_cycle_request_to_remarks(monkeypatch, tmp_path):
    """A1.3: живой цикл на реальном API; полный 2-раундный прогон с учтёнными
    замечаниями — после подключения MCP-инструментов (ТЗ 2-3 Александра)."""
    if os.environ.get("RUN_LIVE_API") != "1":
        pytest.skip("живой прогон A1.3: запустите с RUN_LIVE_API=1")
    from dotenv import load_dotenv

    load_dotenv(REPO_ROOT / ".env")
    if not os.environ.get("YANDEX_API_KEY"):
        pytest.skip("нет ключей в .env")
    monkeypatch.setattr(orchestrator, "EXCHANGE", tmp_path)
    result = orchestrator.run_cycle("Ищу бюджет по информатике в Санкт-Петербурге.")
    assert result["rounds_used"] >= 1
    assert result["stop_reason"] in ("no_claims", "max_rounds")
    assert result["total_tokens"] > 0
    for name in ("request.md", "programs.md", "remarks.md"):
        text = (tmp_path / name).read_text(encoding="utf-8")
        assert validate_exchange(text) == []


def control_portfolio(name):
    """Контрольный портфель из EVAL.md (раздел 5)."""
    return json.loads(
        (REPO_ROOT / "tests" / "fixtures" / f"portfolio_control_{name}.json").read_text(
            encoding="utf-8"
        )
    )


def test_a14_control_portfolio_rebuild(monkeypatch, tmp_path):
    """A1.4: контрольный портфель → чанки корпуса с цитатами → пересборка списка."""
    layer_blocks = []

    def fake_ask(role_file, data_block):
        round_no = int(re.search(r"Текущий раунд: (\d+)", data_block).group(1))
        if role_file == "searcher.md":
            university = re.search(
                r"['\"]university['\"]: ['\"]([^'\"]+)['\"]", data_block
            ).group(1)
            chance = "средняя" if round_no == 1 else "надёжная"
            body = f"1. «Тестовая программа», {university} — балл 227, шанс: {chance}\n"
            if round_no > 1:
                body += "Условия проверены по замечаниям Юриста.\n"
            return (f"kind: programs\nround: {round_no}\n\n## СПИСОК\n{body}", 10)
        layer_blocks.append(data_block)
        citation = re.search(r"(?m)^([^#\n]+ → [^#\n]+ → [^#\n]+)$", data_block)
        assert citation, (
            "Юрист получил чанки без метаданных «вуз → документ → страница»"
        )
        remarks = (
            f"kind: remarks\nround: {round_no}\n\n## ЗАМЕЧАНИЯ\n"
            f"{citation.group(1)}: условие «Тестовой программы» требует проверки\n"
        )
        return (remarks, 10)

    monkeypatch.setattr(orchestrator, "_ask", fake_ask)
    monkeypatch.setattr(orchestrator, "EXCHANGE", tmp_path)
    monkeypatch.setattr(
        orchestrator, "_rank_chances_batch", lambda *args, **kwargs: ({}, 0)
    )
    result = orchestrator.run_cycle(
        "Ищу бюджет по информатике.", portfolio=control_portfolio("base")
    )
    assert result["rounds_used"] == config.MAX_ROUNDS
    assert result["stop_reason"] == "max_rounds"
    corpus = layer_blocks[0].split("ЧАНКИ КОРПУСА:\n", 1)[1]
    assert "стр. " in corpus, "чанки без страниц"
    assert "\n    " in corpus, "чанки вставлены без экранирования санитайзером"
    rebuilt = (tmp_path / "programs.md").read_text(encoding="utf-8")
    assert f"round: {config.MAX_ROUNDS}" in rebuilt
    assert "надёжная" in rebuilt, "пересобранный список не учёл замечания"


def test_a14_university_out_of_corpus_honest_no_data(monkeypatch, tmp_path):
    """A1.4: вуз вне корпуса — «данных нет» в блоке чанков, цитаты не выдумываются."""
    from app.services.portfolio import validate_portfolio

    assert validate_portfolio(control_portfolio("benefits")) == []

    def fake_ask(role_file, data_block):
        if role_file == "searcher.md":
            programs = (
                "kind: programs\nround: 1\n\n## СПИСОК\n"
                "1. «Тестовая программа», Осакский университет — "
                "балл 200, шанс: средняя\n"
            )
            return (programs, 10)
        assert "Осакский университет: Данных нет" in data_block
        remarks = (
            "kind: remarks\nround: 1\n\n## ЗАМЕЧАНИЯ\n"
            "Осакский университет: данных нет — правила вуза вне корпуса\n"
        )
        return (remarks, 10)

    monkeypatch.setattr(orchestrator, "_ask", fake_ask)
    monkeypatch.setattr(
        orchestrator,
        "_find_programs",
        lambda **kwargs: {
            "programs": [
                {"university": "Осакский университет", "program": "информатика"}
            ],
            "total": 1,
        },
    )
    monkeypatch.setattr(orchestrator, "EXCHANGE", tmp_path)
    result = orchestrator.run_cycle(
        "Есть шансы в Осакский университет?", portfolio=control_portfolio("benefits")
    )
    assert result["stop_reason"] == "no_claims"
    remarks = (tmp_path / "remarks.md").read_text(encoding="utf-8")
    assert validate_exchange(remarks) == []


def test_a14_live_cycle_control_portfolio(monkeypatch, tmp_path):
    """A1.4: живой прогон на реальном корпусе и API — цитаты и пересборка (B3.4)."""
    if os.environ.get("RUN_LIVE_API") != "1":
        pytest.skip("живой прогон A1.4: запустите с RUN_LIVE_API=1")
    from dotenv import load_dotenv

    load_dotenv(REPO_ROOT / ".env")
    if not os.environ.get("YANDEX_API_KEY"):
        pytest.skip("нет ключей в .env")
    monkeypatch.setattr(orchestrator, "EXCHANGE", tmp_path)
    monkeypatch.setattr(config, "MAX_ROUNDS", 2)
    result = orchestrator.run_cycle(
        "Ищу бюджет по информатике в Санкт-Петербурге.",
        portfolio=control_portfolio("base"),
    )
    assert result["rounds_used"] >= 1
    assert result["stop_reason"] in ("no_claims", "max_rounds")
    assert result["total_tokens"] > 0
    remarks = (tmp_path / "remarks.md").read_text(encoding="utf-8")
    programs = (tmp_path / "programs.md").read_text(encoding="utf-8")
    assert validate_exchange(remarks) == []
    assert validate_exchange(programs) == []
    if result["stop_reason"] == "max_rounds":
        assert "round: 2" in programs, "список не пересобран по замечаниям"
        assert orchestrator.CITATION_RE.search(remarks), "в замечаниях нет цитаты"


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ('{"action":"answer","reply":"Здравствуйте!"}', "Здравствуйте!"),
        ('{"action":"unknown","use_profile":true}', "Уточните"),
        ("не JSON", "Уточните"),
    ],
)
def test_chat_no_implicit_search(monkeypatch, answer, expected):
    def unexpected(*args, **kwargs):
        pytest.fail("Без запроса подбор и чтение портфеля запрещены")

    monkeypatch.setattr(orchestrator, "_ask", lambda *args: (answer, 1))
    monkeypatch.setattr("app.services.portfolio.read_portfolio", unexpected)
    monkeypatch.setattr(orchestrator, "_find_programs", unexpected)
    monkeypatch.setattr(orchestrator, "_corpus_search", unexpected)
    monkeypatch.setattr(orchestrator, "run_cycle_stream", unexpected)
    final = list(orchestrator.chat_events("Привет!", []))[-1]
    assert expected in final["reply"]
    assert final["sources"] == []


def test_chat_lawyer_checks_question_before_reply(monkeypatch):
    calls = []

    def ask(role, data):
        calls.append(role)
        if role == "chat.md":
            assert "    А в МЭИ?" in data and "ГТО" in data
            return '{"action":"rules","query":"ГТО в МЭИ"}', 1
        assert data.startswith("КОНСУЛЬТАЦИЯ") and "фрагмент" in data
        return "Условие [2]", 1

    def lookup(query, achievement):
        assert query == "ГТО в МЭИ"
        return ["Вуз → Правила → стр. 1", "МЭИ → Правила → стр. 2"], "фрагмент"

    def stream(role, data, stats):
        calls.append(role)
        assert "Условие [2]" in data
        yield "Ответ [2]."

    monkeypatch.setattr(orchestrator, "_ask", ask)
    monkeypatch.setattr(orchestrator, "_consultation_sources", lookup)
    monkeypatch.setattr(orchestrator.yandex, "ask_role_stream", stream)
    monkeypatch.setattr(
        "app.services.portfolio.read_portfolio", lambda: pytest.fail("лишний профиль")
    )
    history = [{"role": "user", "text": "ГТО в СПбГУ?"}]
    result = list(orchestrator.chat_events("А в МЭИ?", history))[-1]
    assert calls == ["chat.md", "layer.md", "chat.md"]
    assert result["sources"] == ["МЭИ → Правила → стр. 2"]
    assert result["reply"] == "Ответ [1]."


def test_chat_programs_keep_agent_cycle_and_saved_profile(monkeypatch):
    profile = {"city": "Томск", "budget": True, "ege_scores": {"Физика": 85}}

    def cycle(message, portfolio):
        assert portfolio["city"] == "Москва"
        assert portfolio["ege_scores"] == {"Физика": 85}
        assert portfolio["max_tuition"] == 300000 and not portfolio["budget"]
        for agent in ("Подборщик", "Юрист"):
            yield {"event": "status", "agent": agent, "text": "проверка"}
        yield {
            "event": "final",
            "reply": "kind: programs\nround: 1\n\n## СПИСОК\nВариант",
            "sources": [],
        }

    plan = {
        "action": "programs",
        "city": "Москва",
        "max_tuition": 300000,
        "use_profile": True,
    }
    monkeypatch.setattr(orchestrator, "_chat_plan", lambda context: plan)
    monkeypatch.setattr("app.services.portfolio.read_portfolio", lambda: profile)
    monkeypatch.setattr(orchestrator, "run_cycle_stream", cycle)
    events = list(orchestrator.chat_events("Подбери по профилю", []))
    assert events[-1]["reply"] == "Вариант"
    assert events[-2]["agent"] == "Юрист"
    assert profile["city"] == "Томск" and profile["budget"] is True


def test_chat_tuition_only_current_within_limit(monkeypatch):
    def search(**kwargs):
        assert kwargs["budget"] is False
        return {
            "total": 4,
            "programs": [
                {"latest_tuition": {"amount_rub_per_year": price, "basis": basis}}
                for price, basis in [
                    (300000, "current"),
                    (300001, "current"),
                    (150000, "historical"),
                    (None, "current"),
                ]
            ],
        }

    monkeypatch.setattr(orchestrator, "_find_programs", search)
    _, programs, _ = orchestrator._tool_data_block('{"max_tuition":300000}')
    assert len(programs) == 1
    assert programs[0]["latest_tuition"]["amount_rub_per_year"] == 300000


def test_chat_achievement_retrieves_rule_and_limit(monkeypatch):
    from app.search import load_search

    search = load_search(use_embeddings=False)
    monkeypatch.setattr(orchestrator, "_corpus", search)
    sources, text = orchestrator._consultation_sources("Знак ГТО в СПбГУ", "gto")
    assert all(item.startswith("СПбГУ →") for item in sources)
    assert "7.26.4" in text and "7.25.1.1" in text and "10 баллов" in text
    sources, text = orchestrator._consultation_sources("ГТО в МЭИ", "gto")
    assert all(item.startswith("НИУ МЭИ →") for item in sources)
    assert "4 балла" in text


def test_chat_olympiad_uses_university_rules(monkeypatch):
    from app.search import load_search

    search = load_search(use_embeddings=False)
    monkeypatch.setattr(orchestrator, "_corpus", search)
    for question in (
        "что дает победа в ВСОШ по математике в СПбГУ",
        "призер олимпиады по физике в Санкт-Петербургском государственном университете",
    ):
        sources, text = orchestrator._consultation_sources(question)
        assert sources and all(item.startswith("СПбГУ →") for item in sources)
        assert any("7.4.1" in item for item in sources)
        assert "всероссийской олимпиады" in text.casefold()
        assert "Право:" in text


def test_chat_sources_require_legal_review():
    sources = ["МЭИ → Правила → стр. 93"]
    for answer, opinion in (("Факт [9]", "[9]"), ("Факт [1]", "[2]")):
        text, used = orchestrator._chat_citations(answer, sources, opinion)
        assert not used and "Факт" not in text


def test_chat_tuition_includes_later_pages(monkeypatch):
    def fetch(pages):
        assert len(pages) == 1
        tool, args = pages[0]
        assert tool == "find_programs"
        assert args["offset"] == 100 and args["city"] == "Томск"
        assert args["funding"] == "paid"
        return [{"programs": [match]}]

    match = {"latest_tuition": {"amount_rub_per_year": 250000, "basis": "current"}}
    monkeypatch.setattr(orchestrator, "_mcp_calls", fetch)
    first = {"programs": [{}] * 100, "total": 101}
    result = orchestrator._tuition_options(first, {"city": "Томск"}, 300000, [])
    assert result == [match]


def test_card_tariffs_for_moscow_it_groups():
    from app.mcp_server import read_catalog, read_fees

    fees = read_fees()
    for short, amount, count in (("НИУ ВШЭ", 750000, 1), ("НИУ МЭИ", 420000, 3)):
        university = next(row["university"] for row in fees if row["short"] == short)
        group = next(
            row
            for row in read_catalog()
            if row["university"] == university
            and row["direction"] == "Информатика и вычислительная техника"
        )
        cost = orchestrator._card_cost(group, fees, 2026)
        assert cost["rub"] == amount and cost["year"] == 2026
        assert cost["basis"] == "current" and len(cost["tariffs"]) == count
        assert all(t["url"].startswith("https://") for t in cost["tariffs"])


def test_card_tariffs_exclude_wrong_groups_and_keep_archive():
    group = dict(
        university="Вуз",
        direction="Физика",
        granularity="direction_group",
        latest_tuition=dict(year=2015, basis="historical", amount_rub_per_year=120000),
    )
    fee = dict(
        university="Вуз",
        program_code="03.03.02",
        program="Оптика",
        direction="Физика",
        study_form="Очная",
        year=2026,
        amount_rub_per_year=310000,
        source=dict(url="https://example.org/fees.pdf", page=3),
    )
    others = [
        dict(fee, **change)
        for change in (
            {"university": "Вуз 2"},
            {"direction": "Прикладная физика"},
            {"study_form": "Заочная"},
            {"year": 2027},
            {"city": "Другой город"},
        )
    ]
    assert orchestrator._card_cost(group, others, 2026) == dict(
        year=2015, basis="historical", rub=120000
    )
    assert orchestrator._card_cost(group, [fee], 2014) is None
    cost = orchestrator._card_cost(
        group,
        [fee, dict(fee, program="Ядерная физика", amount_rub_per_year=330000)],
        2026,
    )
    assert cost["rub"] is None
    assert [t["rub"] for t in cost["tariffs"]] == [310000, 330000]
    assert cost["tariffs"][0]["url"].endswith("#page=3")
    named = dict(
        group,
        program="Астрофизика",
        program_code=fee["program_code"],
        granularity="program",
        latest_tuition=None,
    )
    assert orchestrator._card_cost(named, [fee], 2026) is None


def test_multi_city_search_for_chat_and_cards(monkeypatch):
    calls = []

    def search(**kwargs):
        city = kwargs["city"]
        calls.append(city)
        return {
            "programs": [
                {
                    "city": city,
                    "direction": "Физика",
                    "university": city,
                    "source": "doc",
                }
            ],
            "total": 1,
        }

    monkeypatch.setattr(orchestrator, "_find_programs", search)
    monkeypatch.setattr(
        orchestrator, "_calc_score_batch", lambda jobs: [{} for _ in jobs]
    )
    monkeypatch.setattr(
        orchestrator, "_rank_chances_batch", lambda *args, **kwargs: ({}, 0)
    )
    profile = {"cities": ["Москва", " Казань ", "москва", ""], "city": "Томск"}
    _, programs, _ = orchestrator._tool_data_block(json.dumps(profile))
    assert [row["city"] for row in programs] == ["Москва", "Казань"]
    cards = orchestrator.admission_routes("full_match", profile)["options"]
    assert [row["city"] for row in cards] == ["Москва", "Казань"]
    assert calls == ["Москва", "Казань"] * 2
    assert orchestrator._chat_filters(profile, {"city": "Омск"})["cities"] == ["Омск"]
    assert profile["city"] == "Томск"
    assert orchestrator._chat_filters({}, {"cities": ["Уфа", "Пермь"]})["city"] == "Уфа"


@pytest.mark.parametrize("action", ["answer", "programs"])
@pytest.mark.parametrize(
    "history", [[], [{"role": "assistant", "text": "Расскажите о себе."}]]
)
def test_personal_selection_reads_profile_before_asking(monkeypatch, action, history):
    saved = {"cities": ["Москва", "Казань"], "ege_scores": {"Физика": 85}}
    monkeypatch.setattr(orchestrator, "_chat_plan", lambda _: {"action": action})
    monkeypatch.setattr("app.services.portfolio.read_portfolio", lambda: saved)

    def cycle(message, portfolio):
        assert portfolio == saved
        yield {"event": "final", "reply": "## СПИСОК\nВузы"}

    monkeypatch.setattr(orchestrator, "run_cycle_stream", cycle)
    assert (
        list(orchestrator.chat_events("Подбери мне вуз", history))[-1]["reply"]
        == "Вузы"
    )


@pytest.mark.parametrize(
    ("message", "flag"),
    [
        ("Подбери мне вуз без моего профиля", True),
        ("Не используй портфель, найди программы", True),
        ("Найди университет для друга", False),
    ],
)
def test_selection_without_profile(monkeypatch, message, flag):
    plan = {"action": "programs", "city": "Казань", "use_profile": flag}
    monkeypatch.setattr(orchestrator, "_chat_plan", lambda _: plan)
    monkeypatch.setattr(
        "app.services.portfolio.read_portfolio", lambda: pytest.fail("лишнее чтение")
    )

    def cycle(message, portfolio):
        assert portfolio == {"city": "Казань", "cities": ["Казань"]}
        yield {"event": "final", "reply": "## СПИСОК\nКазань"}

    monkeypatch.setattr(orchestrator, "run_cycle_stream", cycle)
    assert list(orchestrator.chat_events(message, []))[-1]["reply"] == "Казань"


def test_personal_selection_empty_profile(monkeypatch):
    monkeypatch.setattr(orchestrator, "_chat_plan", lambda _: {"action": "programs"})
    monkeypatch.setattr("app.services.portfolio.read_portfolio", lambda: None)
    monkeypatch.setattr(
        orchestrator, "run_cycle_stream", lambda *a, **k: pytest.fail("лишний подбор")
    )
    assert "ЕГЭ" in list(orchestrator.chat_events("Подбери мне вуз", []))[-1]["reply"]


def test_mpei_best_subjects_for_score_and_rank(monkeypatch):
    from app import mcp_server as mcp

    program = next(
        p
        for p in mcp.read_catalog()
        if "МЭИ" in p["university"]
        and p["direction"] == "Информатика и вычислительная техника"
    )
    monkeypatch.setattr(
        orchestrator, "_find_programs", lambda **kw: {"programs": [program]}
    )
    monkeypatch.setattr(
        orchestrator,
        "_mcp_calls",
        lambda items: [getattr(mcp, tool)(**args) for tool, args in items],
    )
    base = {"Математика (профиль)": 76, "Русский язык": 80, "Информатика": 90}
    for scores in [base, {**base, "Физика": 70}]:
        profile = {"ege_scores": scores, "budget": True}
        card = orchestrator.admission_routes("full_match", profile)["options"][0]
        assert card["score"]["subjects"] == base
        assert card["score"]["total"] == 246
        assert card["ranking"]["category"] == "надёжные"
        assert card["ranking"]["delta"] == 0.5
    better = orchestrator._program_scores(
        program, {**base, "Физика": 95}, 2026, "budget"
    )
    assert sum(better.values()) == 251 and "Информатика" not in better
    assert not orchestrator._program_scores(program, {"Физика": 95}, 2026, "budget")


def test_no_exams_skip_calculation(monkeypatch):
    monkeypatch.setattr(
        orchestrator, "_find_programs", lambda **kw: FAKE_ADMISSION_PROGRAMS
    )
    monkeypatch.setattr(
        orchestrator, "_mcp_calls", lambda *_: pytest.fail("нет баллов")
    )
    result = orchestrator.admission_routes("full_match", {})
    assert result["options"][0]["score"]["total"] is None
    assert "calc_score" not in result["calls"]
    assert "rank_chances" not in result["calls"]


@pytest.mark.parametrize(
    ("profile", "modes"),
    [
        ({"budget": True}, ["budget"]),
        ({"budget": False}, ["budget", "paid"]),
        ({"budget": True, "funding_preferences": ["paid"]}, ["paid"]),
    ],
)
def test_funding_separates_search_score_and_ranking(monkeypatch, profile, modes):
    calls = []

    def search(**kwargs):
        calls.append(("find", kwargs["budget"]))
        return FAKE_ADMISSION_PROGRAMS

    def calculate(jobs):
        calls.extend(("score", j["funding"]) for j in jobs)
        return [{"status": "ok", "total_score": 86} for j in jobs]

    def rank(programs, scores, campaign, funding, achievements=None):
        calls.append(("rank", funding))
        return {}, 1

    monkeypatch.setattr(orchestrator, "_find_programs", search)
    monkeypatch.setattr(orchestrator, "_calc_score_batch", calculate)
    monkeypatch.setattr(orchestrator, "_rank_chances_batch", rank)
    profile["ege_scores"] = {"Физика": 86}
    options = orchestrator.admission_routes("full_match", profile)["options"]
    assert [o["competition"] for o in options] == [
        "общий" if mode == "budget" else "платное" for mode in modes
    ]
    assert [v for k, v in calls if k == "find"] == [m == "budget" for m in modes]
    assert [v for k, v in calls if k == "score"] == modes
    assert [v for k, v in calls if k == "rank"] == modes
    calls.clear()
    orchestrator._tool_data_block(json.dumps(profile))
    assert [v for k, v in calls if k == "rank"] == modes


def test_achievement_ranking_for_unique_competition(monkeypatch):
    from app import mcp_server as mcp

    program = next(
        p
        for p in mcp.read_catalog()
        if p["university"] == "Санкт-Петербургский государственный университет"
        and p["direction"] == "География"
        and not p["program"]
    )
    monkeypatch.setattr(
        orchestrator, "_find_programs", lambda **kw: {"programs": [program]}
    )
    monkeypatch.setattr(
        orchestrator,
        "_mcp_calls",
        lambda items: [getattr(mcp, tool)(**args) for tool, args in items],
    )
    profile = {
        "ege_scores": {"География": 75, "Математика": 70, "Русский язык": 70},
        "individual_achievements": ["Золотой знак ГТО"],
        "budget": True,
    }
    option = orchestrator.admission_routes("full_match", profile)["options"][0]
    rank = option["ranking"]
    assert option["score"]["total"] == rank["score"] == 225
    assert rank["passing_score"] == 220 and rank["category"] == "надёжные"
    assert rank["delta"] == 5 and rank["achievement_score"] == 10
    block = orchestrator._tool_data_block(json.dumps(profile))
    assert "passing_score_2026" in str(block)
