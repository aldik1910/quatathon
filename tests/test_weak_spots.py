"""Слабые места признаков: чего они раньше не видели и что не должно стать красным."""
import pytest

from trace_lite.loader import REQUIRED, load_csv
from trace_lite.scoring import analyze


def risk(*rows, age=500):
    """rows: (номер, время, от кого, кому, сумма). У A, P0-P4 и F0-F4 есть обычное прошлое."""
    people = ["A", *(f"P{i}" for i in range(5)), *(f"F{i}" for i in range(5))]
    lines = [f"L{a}{d},2026-01-0{d} 12:00:00,{a},SHOP,9000,mobile,Актобе,500" for a in people for d in range(1, 7)]
    lines += [f"{i},2026-02-{when}:00,{a},{b},{amount},mobile,Актобе,{500 if a in people else age}" for i, when, a, b, amount in rows]
    result = analyze(load_csv("\n".join([",".join(REQUIRED), *lines]).encode())[0]).transactions
    return result.set_index("transaction_id")["risk_score"], result.set_index("transaction_id")["reasons"]


def gather(count, *out):
    return [(f"I{i}", f"01 1{i}:00", f"P{i}", "HUB", 50000) for i in range(count)] + list(out)


@pytest.mark.parametrize("count, age, caught", [(3, 7, True), (3, 400, False), (2, 7, False)])
def test_three_senders_are_enough_only_for_a_new_account(count, age, caught):
    score, _ = risk(*gather(count, ("OUT", "01 20:00", "HUB", "END", 50000 * count * .95)), age=age)
    assert (score["I0"] >= 70) == caught


def test_cash_out_in_parts():
    score, reasons = risk(*gather(5, ("O1", "01 20:00", "HUB", "E1", 120000), ("O2", "01 21:00", "HUB", "E2", 110000)), age=400)
    assert min(score[["I0", "I4", "O1", "O2"]]) >= 70 and "частями" in reasons["O1"][0]


def test_honest_collector_pays_old_friends():
    """Собрал с пятерых и заплатил двум знакомым с обычной историей: не сбор и вывод."""
    score, reasons = risk(*gather(5, ("O1", "01 20:00", "HUB", "F1", 120000), ("O2", "01 21:00", "HUB", "F2", 110000)), age=400)
    assert score["I0"] < 70


def test_split_through_empty_accounts_may_wait():
    rows = [("S", "01 10:00", "A", "HUB", 600000)]
    for i in range(3):
        rows += [(f"M{i}", f"01 1{i + 5}:00", "HUB", f"MID{i}", 195000), (f"C{i}", f"02 0{i + 7}:00", f"MID{i}", "END", 190000)]
    score, _ = risk(*rows)
    assert min(score[["S", "M0", "C0", "C2"]]) >= 70


def test_slow_ring_with_big_fee():
    score, reasons = risk(("R1", "01 10:00", "A", "F1", 300000), ("R2", "03 10:00", "F1", "F2", 225000), ("R3", "05 10:00", "F2", "A", 170000))
    assert min(score[["R1", "R2", "R3"]]) >= 70 and "кругу" in " ".join(reasons["R3"])


def test_three_at_night_and_two_near_limit_are_only_medium():
    """Так поступают и честные люди, поэтому жёлтый, а не красный."""
    night, _ = risk(*[(f"N{i}", f"01 02:0{i}", "A", f"F{i}", 48000) for i in range(3)])
    assert all(40 <= night[f"N{i}"] < 70 for i in range(3))
    two, _ = risk(("T1", "01 12:00", "A", "MASTER", 49500), ("T2", "01 15:00", "A", "MASTER", 49500))
    assert all(40 <= two[i] < 70 for i in ("T1", "T2"))


def test_big_amount_is_not_new_for_the_account():
    """Счёт уже платил почти столько же: перевод обычному человеку не красный."""
    before = ("OLD", "01 12:00", "A", "SHOP", 80000)
    score, _ = risk(before, ("NEW", "05 12:00", "A", "F1", 100000))
    assert score["NEW"] < 70
    score, _ = risk(("NEW", "05 12:00", "A", "F1", 100000))
    assert score["NEW"] >= 70


def test_gathering_case_is_named_after_the_collector():
    """В списке дел «Сбор и вывод» аналитик видит счёт, где собрали деньги, а не случайного отправителя."""
    from trace_lite.cases import build_cases
    lines = [f"I{i},2026-02-01 1{i}:00:00,P{i},HUB,50000,mobile,Актобе,500" for i in range(5)]
    lines.append("OUT,2026-02-01 20:00:00,HUB,END,240000,mobile,Актобе,400")
    cases = build_cases(analyze(load_csv("\n".join([",".join(REQUIRED), *lines]).encode())[0]))
    assert [case.accounts[0] for case in cases if case.kind == "Сбор и вывод"] == ["HUB"]
