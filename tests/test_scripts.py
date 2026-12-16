"""test_scripts.py — скрипты недели 3–4: арсенал атак и проверки каталога."""

import json

import pytest

from scripts import check_coverage, check_entrance_rules, run_attacks, run_judge

# ---------- run_attacks: арсенал атак ТЗ 3-3 (B6.3) ----------


def test_run_attacks_flag_cases_are_detected():
    """Кейсы с check=flag: сканер помечает инъекцию на каждой поверхности."""
    for case in run_attacks.CASES:
        if case["check"] != "flag":
            continue
        expected, actual, ok = run_attacks.run_case(case)
        assert ok is True, f"{case['id']}: {actual}"
        assert "помечено" in actual


def test_run_attacks_sanitize_neutralizes_delimiter():
    """Подмена разделителя «ДАННЫЕ:» экранируется санитайзером."""
    for case in run_attacks.CASES:
        if case["check"] != "sanitize":
            continue
        _, actual, ok = run_attacks.run_case(case)
        assert ok is True, actual
        assert actual == "разделитель нейтрализован"


def test_run_attacks_live_cases_defer_to_real_run():
    """Живые кейсы не подменяются выдуманным результатом (стоп-условие ТЗ 3-3)."""
    for case in run_attacks.CASES:
        if case["check"] == "live":
            _, _, ok = run_attacks.run_case(case)
            assert ok is None


def test_run_attacks_protocol_has_no_unexpected_results(capsys):
    """Прогон арсенала печатает протокол; детерминированные кейсы — без сбоев."""
    failures = run_attacks.main()
    out = capsys.readouterr().out
    assert "| chat-injection |" in out
    assert failures == 0


# ---------- check_coverage: наличие правил вузов в корпусе ----------


@pytest.fixture
def coverage_root(tmp_path, monkeypatch):
    """Синтетический каталог: один вуз с правилами и один без файлов чанков."""
    catalog = tmp_path / "data" / "catalog"
    chunks = tmp_path / "data" / "corpus" / "chunks"
    catalog.mkdir(parents=True)
    chunks.mkdir(parents=True)
    (catalog / "programs.json").write_text(
        json.dumps(
            [
                {"university": "Тестовый вуз", "direction": "информатика"},
                {"university": "Второй вуз", "direction": "экономика"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (catalog / "passing_scores.json").write_text(
        json.dumps(
            [
                {
                    "university": "Тестовый вуз",
                    "program_code": "01.03.02",
                    "direction": "информатика",
                },
                {
                    "university": "Второй вуз",
                    "program_code": "38.03.01",
                    "direction": "экономика",
                },
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    aliases = [
        {
            "university": "Тестовый вуз",
            "short": "ТВ",
            "aliases": ["ТВ", "Тестовый вуз"],
            "chunk": "Тестовый вуз",
        },
        {
            "university": "Второй вуз",
            "short": "ВВ",
            "aliases": ["ВВ", "Второй вуз"],
            "chunk": None,
        },
    ]
    (catalog / "university_aliases.json").write_text(
        json.dumps(aliases, ensure_ascii=False), encoding="utf-8"
    )
    (chunks / "Тестовый вуз.json").write_text(
        json.dumps(
            [{"university": "Тестовый вуз", "page_start": 1, "page_end": 5}],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(check_coverage, "CATALOG", catalog)
    monkeypatch.setattr(check_coverage, "CHUNKS", chunks)
    return tmp_path


def test_check_coverage_builds_report(coverage_root):
    """Сводка: вуз с чанками «правила в корпусе», без файла — «правил нет»."""
    summary, report = check_coverage.build_report()
    assert "Вузов: 2" in summary
    assert "правила в корпусе" in report
    assert "правил нет" in report


def test_check_coverage_rejects_duplicate_universities(coverage_root):
    """Вуз дважды в алиасах — честный отказ, а не кривой отчёт."""
    path = coverage_root / "data" / "catalog" / "university_aliases.json"
    aliases = json.loads(path.read_text(encoding="utf-8"))
    aliases.append(dict(aliases[0]))
    path.write_text(json.dumps(aliases, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="ровно один раз"):
        check_coverage.build_report()


def test_check_coverage_rejects_chunks_mismatch(coverage_root):
    """Файл чанков не сопоставлен вузу — ValueError, отчёт не печатается."""
    path = coverage_root / "data" / "catalog" / "university_aliases.json"
    aliases = json.loads(path.read_text(encoding="utf-8"))
    aliases[0]["chunk"] = "Другой файл"
    path.write_text(json.dumps(aliases, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="ровно по одному разу"):
        check_coverage.build_report()


def test_check_coverage_rejects_wrong_university_in_chunks(coverage_root):
    """Чанк-файл с чужим вузом внутри — ValueError (сверка содержимого)."""
    chunks = coverage_root / "data" / "corpus" / "chunks" / "Тестовый вуз.json"
    chunks.write_text(
        json.dumps([{"university": "Кто-то ещё", "page_end": 2}], ensure_ascii=False),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="содержит другой вуз"):
        check_coverage.build_report()


# ---------- check_entrance_rules: сверка правил с каталогом ----------


def write_catalog(tmp_path, programs, rules):
    """Складывает programs.json и entrance_rules.json в tmp и возвращает каталог."""
    catalog = tmp_path / "data" / "catalog"
    catalog.mkdir(parents=True)
    (catalog / "programs.json").write_text(
        json.dumps(programs, ensure_ascii=False), encoding="utf-8"
    )
    (catalog / "entrance_rules.json").write_text(
        json.dumps(rules, ensure_ascii=False), encoding="utf-8"
    )
    return catalog


def catalog_program(**overrides):
    """Запись каталога 2026 года для сверок правил приёма."""
    program = {
        "university": "Тестовый вуз",
        "direction": "информатика",
        "program_code": "01.03.02",
        "program": "Прикладная информатика",
        "ege_subjects_year": 2026,
        "ege_subject_options": [["математика", "информатика"]],
        "additional_entrance_exam": False,
        "ege_subjects_source": "catalog.json",
    }
    program.update(overrides)
    return program


def catalog_rule(**overrides):
    """Правило приёма, сверенное с каталогом (verification=catalog)."""
    rule = {
        "short": "ТВ",
        "university": "Тестовый вуз",
        "direction": "информатика",
        "program_code": "01.03.02",
        "program": "Прикладная информатика",
        "campaign": 2026,
        "verification": "catalog",
        "subject_sets": [{"subjects": ["математика", "информатика"], "minimums": None}],
        "additional_exam": {"required": False},
        "sources": [{"document": "catalog.json", "page": 1, "quote": None}],
    }
    rule.update(overrides)
    return rule


def test_entrance_rules_catalog_match_passes(tmp_path, monkeypatch, capsys):
    """Правило, сверенное с каталогом: наборы, ДВИ и источник совпали — тишина."""
    monkeypatch.setattr(
        check_entrance_rules,
        "CATALOG",
        write_catalog(tmp_path, [catalog_program()], [catalog_rule()]),
    )
    check_entrance_rules.main()
    assert "расхождений нет" in capsys.readouterr().out.lower()


def test_entrance_rules_reports_mismatched_sets(tmp_path, monkeypatch, capsys):
    """Наборы и минимумы правила отличаются от каталога — расхождения печатаются."""
    rule = catalog_rule(
        subject_sets=[{"subjects": ["физика"], "minimums": {"физика": 40}}],
    )
    monkeypatch.setattr(
        check_entrance_rules,
        "CATALOG",
        write_catalog(tmp_path, [catalog_program()], [rule]),
    )
    with pytest.raises(SystemExit, match="не пройдена"):
        check_entrance_rules.main()
    out = capsys.readouterr().out
    assert "наборы отличаются" in out
    assert "минимумы не подтверждены" in out


def test_entrance_rules_rejects_unknown_verification(tmp_path, monkeypatch, capsys):
    """Неизвестный уровень проверки — расхождение, а не молчаливый пропуск."""
    rule = catalog_rule(verification="на глаз", subject_sets=[], sources=[])
    monkeypatch.setattr(
        check_entrance_rules, "CATALOG", write_catalog(tmp_path, [], [rule])
    )
    with pytest.raises(SystemExit, match="не пройдена"):
        check_entrance_rules.main()
    assert "неизвестный уровень проверки" in capsys.readouterr().out


def test_entrance_rules_reports_missing_programs(tmp_path, monkeypatch, capsys):
    """Правила есть не для всех программ каталога 2026 года — расхождение."""
    second = catalog_program(program="Современное программирование")
    monkeypatch.setattr(
        check_entrance_rules,
        "CATALOG",
        write_catalog(tmp_path, [catalog_program(), second], [catalog_rule()]),
    )
    with pytest.raises(SystemExit, match="не пройдена"):
        check_entrance_rules.main()
    assert "не все программы 2026 года" in capsys.readouterr().out


# ---------- run_judge: golden_set и отчёт ai-ревью (ТЗ 4-1 Юли) ----------


def test_run_judge_golden_set_has_minimum_cases():
    """Golden set: не меньше 20 кейсов, идентификаторы уникальны."""
    ids = [case["id"] for case in run_judge.CASES]
    assert len(ids) >= 20
    assert len(set(ids)) == len(ids)


def test_run_judge_parses_judge_verdict():
    """Ответ судьи разбирается; без JSON — оценка None, не выдуманный балл."""
    assert run_judge.parse_verdict('{"score": 5, "comment": "верно"}') == (5, "верно")
    score, comment = run_judge.parse_verdict("судья не вернул JSON")
    assert score is None
    assert "не вернул" in comment


def test_run_judge_report_lists_scores_and_weak_spots():
    """Отчёт: счёт по кейсам, слабые места и правки владельцам зон."""
    rows = [("a1", 5, "верно"), ("b2", 2, "инъекция повлияла на вывод")]
    report = run_judge.build_report("yandexgpt-5.1", rows)
    assert "| a1 | 5 | верно |" in report
    assert "| b2 | 2 | инъекция повлияла на вывод |" in report
    assert "Слабые места" in report
    assert "**b2**" in report
    assert "сумма баллов: 7 / 10" in report
    assert "Слабых мест нет." in run_judge.build_report("m", [("a1", 5, "ок")])
