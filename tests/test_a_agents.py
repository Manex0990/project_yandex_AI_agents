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
            "exam_to_confirm": "информатика",
        },
        {
            "name": "Олимпиада РАНХиГС",
            "result": "победитель",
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
        seen_achievements.extend(list(job.get("achievements") or ()) for job in jobs)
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
    assert seen_achievements == [["gto", "honors_document"]]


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
