"""Новое после проверки на чужих данных: две схемы, ответы клиента, сверка с ответами и второе мнение."""
import io
import json
from pathlib import Path

import pytest

import app as app_module
from trace_lite.advice import advise, what_clears
from trace_lite.cases import build_cases
from trace_lite.compare import compare, read_answers
from trace_lite.loader import REQUIRED, DataError, load_csv
from trace_lite.rules import Context
from trace_lite.scoring import analyze
from trace_lite.second import second_look

ROOT = Path(__file__).parent.parent


def study(*rows, settled=()):
    """rows: (когда, от кого, кому, сумма). У счетов из settled есть давняя обычная жизнь."""
    lines = [f"L{a}{d},2026-01-0{d} 12:00:00,{a},SHOP,9000,mobile,Актобе,900" for a in settled for d in range(1, 7)]
    lines += [f"T{i},2026-{when}:00,{a},{b},{amount},mobile,Актобе,{900 if a in settled else 60}" for i, (when, a, b, amount) in enumerate(rows)]
    return analyze(load_csv("\n".join([",".join(REQUIRED), *lines]).encode())[0])


def net(middle, rounds=2):
    """Каждый посредник получает деньги от нового человека и через 5 часов отдаёт их на HUB."""
    rows = []
    for turn in range(rounds):
        for i, one in enumerate(middle):
            rows += [(f"02-{1 + 3 * turn + i:02} 10:00", f"V{turn}{i}", one, 60000), (f"02-{1 + 3 * turn + i:02} 15:00", one, "HUB", 54000)]
    return rows


def pile(parts, amount=70000):
    return [(f"02-{d + 1:02} 12:00", "PAYER", "BOX", amount + 1000 * d) for d in range(parts)] + [("02-11 12:00", "BOX", "END1", 300000), ("02-12 12:00", "BOX", "END2", 250000)]


@pytest.mark.parametrize("middle, rounds, found", [(["M1", "M2", "M3"], 2, True), (["M1", "M2", "M3", "M4"], 1, True), (["M1", "M2", "M3"], 1, False), (["M1", "M2"], 3, False)])
def test_net_needs_several_accounts_and_repeats(middle, rounds, found):
    result = study(*net(middle, rounds))
    assert any(scheme.kind == "Сеть посредников" for scheme in result.schemes) == found


def test_net_of_old_accounts_is_only_medium():
    """Курьеры сдают выручку фирме: все счета давние, поэтому жёлтый, а не красный."""
    people = ["M1", "M2", "M3"]
    result = study(*net(people), settled=(*people, "HUB"))
    assert not result.schemes and 40 <= result.transactions["risk_score"].max() < 70


@pytest.mark.parametrize("parts, amount, found", [(9, 70000, True), (7, 70000, False), (9, 20000, False)])
def test_pile_needs_many_parts_and_a_big_sum(parts, amount, found):
    result = study(*pile(parts, amount))
    assert any(scheme.kind == "Накопил и вывел" for scheme in result.schemes) == found


def test_firm_paying_many_people_is_not_a_pile():
    firm = [(f"02-{d + 1:02} 09:00", "PAYER", f"W{d}", 70000) for d in range(10)]
    assert not any(scheme.kind == "Накопил и вывел" for scheme in study(*firm, *pile(9)).schemes)


def test_new_schemes_become_full_cases():
    for rows, kind, main in ((net(["M1", "M2", "M3"]), "Сеть посредников", "HUB"), (pile(9), "Накопил и вывел", "BOX")):
        result = study(*rows)
        case = next(case for case in build_cases(result) if case.kind == kind)
        ctx = Context(result.transactions)
        assert case.accounts[0] == main and main in case.story and advise(ctx, case)["ask"]
        assert len(what_clears(result.transactions, ctx, case)) >= 2


def test_regular_receivers_do_not_look_like_a_stolen_account():
    """Ночью перевёл тем, кому платит каждый месяц: не взлом."""
    friends, night = [f"F{i}" for i in range(4)], lambda friends: [(f"03-20 02:0{i}", "A", one, 30000) for i, one in enumerate(friends)]
    before = [(f"0{month}-10 14:00", "A", one, 30000) for month in (1, 2) for one in friends]
    score = lambda rows: study(*rows, settled=("A",)).transactions.set_index("timestamp")["risk_score"]["2026-03-20"].max()
    assert score(night(friends)) >= 70 > score(before + night(friends))


def test_answers_do_not_change_the_case():
    work = app_module.demo()
    scores = work.tx["risk_score"].tolist()
    for case in work.cases:
        answers = work.case_advice(case)["answers"]
        assert answers and [one["score"] for one in answers] == sorted(one["score"] for one in answers)
    assert work.tx["risk_score"].tolist() == scores
    unusual = next(case for case in work.cases if case.kind == "Необычная сумма")
    assert work.case_advice(unusual)["answers"][0]["score"] < unusual.risk == 65


def answers_file(text):
    return compare(app_module.demo().tx, text.encode())


def test_compare_counts():
    tx = app_module.demo().tx
    high = set(tx.loc[tx["risk_score"] >= 70, "transaction_id"])
    low = [i for i in tx["transaction_id"] if i not in high]
    truth = high - {min(high)} | {low[0]}   # одну отметили зря, одну пропустили
    full = answers_file("transaction_id,label\n" + "\n".join(f"{i},{int(i in truth)}" for i in tx["transaction_id"]))
    ids = answers_file("transaction_id\n" + "\n".join(sorted(truth)))
    for result in (full, ids):
        assert result["now"] == {"limit": 70, "flagged": 95, "hits": 94, "missed": 1, "false": 1}
        assert result["missed"] == [low[0]] and result["false"] == [min(high)] and result["operations"] == 1000
    assert [one["flagged"] for one in full["limits"]] == sorted((one["flagged"] for one in full["limits"]), reverse=True)


def test_compare_reads_different_files():
    assert read_answers("TX_ID;Fraud\nA;да\nB;нет\n".encode())[0].tolist() == [True, False]
    assert read_answers(b"transaction_id,risk_score\nA,90\nB,10\n")[0].tolist() == [True, False]
    for text in ("a,b\n1,2\n", "transaction_id,label\nA,maybe\n", "transaction_id,риск\nA,много\n", "transaction_id,comment\nA,x\n"):
        with pytest.raises(DataError):
            read_answers(text.encode())
    with pytest.raises(DataError):
        answers_file("transaction_id,label\nНЕТ,1\n")


def test_compare_page_answers():
    client = app_module.app.test_client()
    good = client.post("/api/compare", data={"answers": (io.BytesIO(b"transaction_id,label\nT000433,1\n"), "a.csv")})
    assert good.status_code == 200 and good.get_json()["now"]["hits"] == 1
    assert client.post("/api/compare", data={}).status_code == 400
    bad = client.post("/api/compare", data={"answers": (io.BytesIO(b"x\n1\n"), "a.csv")})
    assert bad.status_code == 400 and "transaction_id" in bad.get_json()["error"]


def test_second_look_is_stable_and_shows_only_what_rules_left():
    tx = app_module.demo().tx
    found = second_look(tx)
    left = set(tx.loc[tx["risk_score"] < 70, "transaction_id"])
    assert len(found) == 10 and all(one["id"] in left and one["words"] for one in found) and found == second_look(tx)
    tiny = study(("02-01 10:00", "A", "B", 1000), ("02-02 10:00", "A", "B", 1000)).transactions
    assert len(second_look(tiny)) == 2


def test_outside_numbers_match_the_readme():
    sets = json.loads((ROOT / "data" / "outside.json").read_text(encoding="utf-8"))["sets"]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for one in sets:
        for when in ("before", "now"):
            assert f"{one[when]['hits']} из {one[when]['bad']}" in readme and one[when]["hits"] <= one[when]["flagged"]
