"""Замер на главной, история дела и цена обмана в «Дуэли»."""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import app as app_module
from trace_lite import field
from trace_lite.cases import MAX_HISTORY, history_line, known_history

ROOT = Path(app_module.ROOT)
HEAD = "Участник;Учитывается;Способ;Время, сек;Найдено цепочек;Всего цепочек"


def table(tmp_path, people, code="utf-8-sig"):
    """Вымышленная таблица только для теста."""
    rows = [HEAD] + [f'"{i}";"{kind}";"{tool}";"{sec}";"{got}";"3"' for i, (kind, *tries) in enumerate(people) for tool, sec, got in tries]
    file = tmp_path / "zamer.csv"
    file.write_bytes("\r\n".join(rows).encode(code))
    return file


def person(excel, site, kind="в итоге"):
    return kind, ("Excel", *excel), ("Сайт", *site)


def test_real_table_if_team_has_added_it():
    """Таблицы пока может не быть. Если её положили, она должна читаться и давать итог."""
    if field.FILE.exists():
        assert field.field_test() is not None


def test_no_numbers_without_enough_people(tmp_path):
    two = [person((600, 1), (200, 3))] * 2
    assert field.field_test(tmp_path / "нет.csv") is None
    assert field.field_test(table(tmp_path, [*two, person((60, 3), (60, 3), "проба, не в итоге")])) is None


@pytest.mark.parametrize("code", ["utf-8-sig", "cp1251"])
def test_total_is_same_as_on_measure_page(tmp_path, code):
    people = [person((600, 1), (200, 3)), person((500, 3), (300, 3)), person((600, 0), (600, 2))]
    assert field.field_test(table(tmp_path, people, code)) == {
        "people": 3, "excel": {"found": 4, "chains": 9, "all": 1, "seconds": None}, "site": {"found": 8, "chains": 9, "all": 2, "seconds": 300}}


def test_columns_are_those_of_measure_page():
    page = (ROOT / "web" / "zamer.js").read_text(encoding="utf-8")
    assert all(f'"{name}"' in page for name in HEAD.split(";")) and f'"{field.COUNTED}"' in page and f"ENOUGH = {field.ENOUGH}" in page


def test_broken_table_does_not_break_site(monkeypatch):
    def broken():
        raise KeyError("Способ")
    app_module.field_result.cache_clear()
    monkeypatch.setattr(app_module, "field_test", broken)
    assert app_module.app.test_client().get("/api/file").get_json()["field"] is None
    app_module.field_result.cache_clear()


def test_history_keeps_only_real_changes():
    good = {"at": "2027-01-05T14:30", "before": "", "after": "Подозрительно"}
    bad = [None, "текст", {}, {**good, "at": "вчера"}, {**good, "at": 5}, {**good, "after": "Виновен"}, {**good, "after": ["Подозрительно"]}, {**good, "after": ""}]
    assert [(f"{when:%d.%m %H:%M}", before, after) for when, before, after, _ in known_history([*bad, good])] == [("05.01 14:30", "", "Подозрительно")]
    assert known_history("текст") == known_history(None) == []
    assert len(known_history([good] * 200)) == MAX_HISTORY


def test_history_gets_into_report(monkeypatch):
    client, seen = app_module.app.test_client(), []
    key = app_module.demo().cases[0].key
    steps = [{"at": "2027-01-05T14:30", "before": "", "after": "Нужны документы"}, {"at": "2027-01-05T15:10", "before": "Нужны документы", "after": "Всё в порядке"},
             {"at": "2027-01-05T15:12", "before": "Всё в порядке", "after": ""}]
    plain = client.post("/api/report", json={"case": key}).data
    for lang in ("ru", "kk"):
        full = client.post("/api/report", json={"case": key, "history": steps}, headers={"X-Lang": lang})
        assert full.data.startswith(b"%PDF") and len(full.data) != len(plain)
    monkeypatch.setattr(app_module, "make_report", lambda *args, **more: seen.append(more["history"]) or b"%PDF")
    client.post("/api/report", json={"case": key, "history": steps})
    client.post("/api/report", json={"account": "ACC0109"})
    assert [history_line(*one[1:3]) for one in seen[0]] == ["Поставлен вывод «Нужны документы»", "Вывод изменён: был «Нужны документы», стал «Всё в порядке»", "Вывод «Всё в порядке» отменён"]
    assert seen[1] == []


@pytest.mark.skipif(not shutil.which("node"), reason="нужен Node.js")
def test_duel_says_what_the_fraud_costs():
    """Фразу собирает страница, а деньги и время считает сервер."""
    client = app_module.app.test_client()
    games = [client.post("/api/duel", json=setup).get_json() for setup in (
        {"plan": "chain", "amount": 50000, "people": 4, "pause": 2880, "fee": 50}, {"plan": "spread", "amount": 200000, "people": 11, "pause": 480, "fee": 0},
        {"plan": "chain", "amount": 900000, "people": 4, "pause": 30, "fee": 10})]
    code = (ROOT / "web" / "duel.js").read_text(encoding="utf-8")
    parts = "\n".join(re.search(rf"^function {name}\(.*?^}}", code, re.S | re.M)[0] for name in ("duelTime", "duelCost"))
    script = ('const money = value => String(Math.round(value)).replace(/\\B(?=(\\d{3})+$)/g, " ") + " ₸";\n'
              'const plural = (n, one, few, many) => n + " " + (n % 10 === 1 && n % 100 !== 11 ? one : n % 10 >= 2 && n % 10 <= 4 ? few : many);\n'
              f"{parts}\nprocess.stdout.write(JSON.stringify({json.dumps(games)}.map(duelCost)));")
    said = json.loads(subprocess.run(["node", "-e", script], capture_output=True, check=True, timeout=30).stdout.decode("utf-8"))
    assert said[0] == ["До конца доходит 6 250 ₸ из 50 000 ₸, за 6 дней.", "У посредников остаётся 43 750 ₸.", "Обмануть можно, но невыгодно: больше половины денег не доходит."]
    assert said[1] == ["До конца доходит вся сумма: 200 000 ₸, за 80 ч."]
    assert len(said[2]) == 2


def test_history_says_who_decided():
    step = {"at": "2027-01-05T14:30", "before": "", "after": "Подозрительно"}
    names = [one[3] for one in known_history([{**step, "who": "  Айгуль\n С. "}, {**step, "who": 5}, step, {**step, "who": "я" * 500}])]
    assert names == ["Айгуль С.", "", "", "я" * 60]


def test_pdf_libraries_wait_for_the_first_report():
    """Без них сервер просыпается быстрее, поэтому при запуске их быть не должно."""
    code = "import sys, app; app.demo(); print([name for name in ('matplotlib', 'fpdf') if name in sys.modules])"
    root = Path(app_module.__file__).parent
    assert subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True, check=True).stdout.strip() == "[]"
