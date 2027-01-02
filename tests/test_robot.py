"""Робот-мошенник: бой честный, повторяемый и ничего не меняет в файле."""
import re
from pathlib import Path

import pandas as pd
import pytest

import app as app_module
from test_lang import PAIRS, PLACE, pieces_of_page
from trace_lite import robot
from trace_lite.loader import REQUIRED
from trace_lite.rules import Context
from trace_lite.scoring import analyze

ROOT = Path(__file__).parent.parent
SEED = 4


@pytest.fixture(scope="module")
def client():
    return app_module.app.test_client()


@pytest.fixture(scope="module")
def work():
    return app_module.demo()


@pytest.fixture(scope="module")
def fight(client):
    return client.post("/api/robot", json={"seed": SEED}).get_json()


def test_battle(fight):
    verdicts, weak, advice = fight["verdicts"], fight["weak"], fight["advice"]
    assert len(verdicts) == robot.ROUND * robot.ROUNDS == 500 and set(verdicts) == {"caught", "partial", "slipped"}
    assert verdicts[-100:].count("slipped") > verdicts[:100].count("slipped")   # робот учится
    assert weak["count"] <= verdicts.count("slipped") and all(move["risk"] < 70 for move in fight["best"]["moves"])
    assert 0 < advice["caught"] <= verdicts.count("slipped") and advice["false"] <= robot.CHEAP * fight["now"]


def test_strict_guard_suspects_salary(client):
    """В этом бою робот платит быстро, пачкой. Поймать его можно, только подозревая зарплату, и страница показывает эту цену."""
    fight = client.post("/api/robot", json={"seed": 7}).get_json()
    strict, missed = fight["strict"], fight["verdicts"].count("slipped")
    assert fight["advice"] is None   # дешёвая правка ловит меньше половины: такой совет не показываем
    assert strict["quick"] and strict["caught"] >= robot.USEFUL * missed and strict["false"] > robot.CHEAP * fight["now"]


def test_battle_without_loophole_still_ends(client):
    """Ни одна схема не ушла незаметно, но лучшая попытка робота есть, и доля пойманных по раундам тоже."""
    fight = client.post("/api/robot", json={"seed": 14}).get_json()
    assert "slipped" not in fight["verdicts"] and fight["weak"] is None and fight["advice"] is None
    assert fight["best"]["arrived"] > 0 and fight["best"]["moves"] and fight["best"]["graph"]
    assert fight["verdicts"][-50:].count("caught") < fight["verdicts"][:50].count("caught")


def test_same_seed_same_battle(client, fight):
    assert client.post("/api/robot", json={"seed": SEED}).get_json() == fight


def test_scores_equal_whole_file(work):
    """Робот считает без таблицы и только нужные строки, но оценки те же, как если бы схема лежала в самом файле."""
    r, past = robot.random.Random(1), robot._past(work.arena)
    seen = {}
    while len(seen) < len(robot.PEOPLE):
        scheme = robot.invent(r)
        seen.setdefault(scheme.plan, scheme)
    for scheme in seen.values():
        rows, ours = robot.make_rows(work.arena, scheme)
        everything = pd.concat([work.tx[REQUIRED], pd.DataFrame(rows)], ignore_index=True).sort_values("timestamp", kind="stable")
        whole = analyze(everything).transactions.set_index("transaction_id")["risk_score"]
        shown = robot.show(work.arena, scheme)
        assert {move["id"]: move["risk"] for move in shown["moves"]} == {i: whole[i] for i in ours}
        assert robot.judge(work.arena, past, scheme)["average"] == pytest.approx(whole[list(ours)].mean())


def test_schemes_stay_in_limits():
    r = robot.random.Random(2)
    scheme = robot.invent(r)
    for _ in range(500):
        scheme = robot.change(scheme, r)
        low, high = robot.PEOPLE[scheme.plan]
        assert low <= scheme.people <= high and all(low <= getattr(scheme, name) <= high for name, (low, high) in robot.LIMITS.items())


def test_file_is_not_touched(client, work, fight):
    assert client.get("/api/results.csv").text == (ROOT / "results.csv").read_text(encoding="utf-8")   # на Windows Git меняет концы строк
    assert not work.tx["transaction_id"].str.startswith("Ход").any()


def test_prices_are_fresh():
    """Цена правок в data/robot.json посчитана по нынешним правилам. Если правила поменялись: python -m trace_lite.robot"""
    assert robot.prices() == robot.build()


def test_guard_sees_scatter_but_not_salary():
    def rows(pause):
        start = pd.Timestamp("2026-12-01 10:00")
        old = [(f"o{i}", start - pd.Timedelta(days=9 - i), "A", f"shop{i}", 10_000) for i in range(5)]
        new = [(f"n{i}", start + pd.Timedelta(minutes=pause * i), "A", f"man{i}", 60_000) for i in range(6)]
        return Context(robot.Rows(robot.Row(i, when, a, b, amount, "mobile", "Астана", 900) for i, when, a, b, amount in old + new), 10**9)
    guard = {"people": 6, "hours": 72, "ratio": 3, "quick": False}
    spread = {f"n{i}" for i in range(6)}
    assert robot.marked(robot.new_people(rows(60)), guard) == spread
    assert robot.marked(robot.new_people(rows(3)), guard) == set()
    assert robot.marked(robot.new_people(rows(3)), {**guard, "quick": True}) == spread


@pytest.mark.parametrize("seed", [None, -1, 10**6, "1", True, 1.5])
def test_bad_seed(client, seed):
    assert client.post("/api/robot", json={"seed": seed}).status_code == 400


def test_small_file(client):
    """Файл, где нет подходящего клиента: бой всё равно идёт и не падает."""
    small = "transaction_id,timestamp,sender_account,receiver_account,amount,channel,city,sender_account_age_days\n1,2026-01-01 10:00,A,B,5000,card,Астана,100\n"
    opened = client.post("/api/file", data=small.encode()).get_json()
    answer = client.post("/api/robot", json={"file": opened["file"], "seed": 1})
    assert answer.status_code == 200 and len(answer.get_json()["verdicts"]) == 500


def test_robot_speaks_kazakh():
    ours = [line.split(" => ", 1) for line in (ROOT / "web" / "kk-robot.txt").read_text(encoding="utf-8").splitlines() if " => " in line and not line.startswith("#")]
    assert not {text for text, _ in ours} & {text for text, _ in PAIRS}
    for text, kazakh in ours:
        assert {int(number) for number in re.findall(r"\{(\d)\}", kazakh)} == set(range(len(PLACE.findall(text)))), text
    known = "\n".join(text for text, _ in [*PAIRS, *ours]).lower()
    for piece in pieces_of_page(ROOT / "web" / "robot.js"):
        for one in re.split(r"(?<=[.!?]) (?=[А-ЯЁ])", piece.replace("\\u00a0", " ")):
            one = one.strip(" \n;,.:()%+«»")
            assert not re.search("[а-яё]", one, re.IGNORECASE) or one.lower() in known, one
