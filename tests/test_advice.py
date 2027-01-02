"""Подсказка к делу: сигнал по времени, остаток денег, факты за и против."""
import json
from pathlib import Path

import pandas as pd
import pytest

from trace_lite.advice import advise, first_signal, look_back
from trace_lite.cases import build_cases
from trace_lite.loader import load_csv
from trace_lite.rules import Context
from trace_lite.scoring import analyze

ROOT = Path(__file__).parent.parent
COLUMNS = ["timestamp", "sender_account", "receiver_account", "amount", "sender_account_age_days"]


def table(rows):
    data = pd.DataFrame(rows, columns=COLUMNS)
    data["timestamp"] = pd.to_datetime(data["timestamp"])
    data["channel"], data["city"] = "mobile", "Актобе"
    data = data.sort_values("timestamp", kind="stable").reset_index(drop=True)
    data.insert(0, "transaction_id", [f"T{i}" for i in range(len(data))])
    return data


def life(account, day=1, count=5):
    return [(f"2026-11-{day + i:02} 12:00", account, f"SHOP{i % 3}", 5000 + i, 900) for i in range(count)]


@pytest.fixture(scope="module")
def demo():
    data, _ = load_csv((ROOT / "data" / "transactions.csv").read_bytes())
    analysis = analyze(data)
    return analysis.transactions, Context(analysis.transactions), build_cases(analysis)


def test_signal_matches_honest_replay(demo):
    """Быстрый расчёт по части файла даёт тот же шаг, что полный анализ всех операций до этого момента."""
    df, ctx, cases = demo
    for case in cases:
        places = df.index[df["transaction_id"].isin(case.tx_ids)]
        expected = 0
        for step, place in enumerate(places, 1):
            scored = analyze(df.iloc[:place + 1]).transactions
            if (scored.loc[scored["transaction_id"].isin(case.tx_ids), "risk_score"] >= 70).any():
                expected = step
                break
        assert first_signal(df, ctx, case)["step"] == expected, case.key


def test_proof_numbers_are_fresh(demo):
    saved = json.loads((ROOT / "data" / "proof.json").read_text(encoding="utf-8"))["advice"]
    assert look_back(*demo) == saved["demo"]


def test_later_spending_is_subtracted():
    data = table(life("A") + life("B") + [("2026-11-10 12:00", "A", "B", 300_000, 900), ("2026-11-12 12:00", "B", "SHOP1", 100_000, 900)])
    analysis = analyze(data)
    case = next(c for c in build_cases(analysis) if c.accounts == ["A", "B"])
    advice = advise(Context(analysis.transactions), case)
    assert advice["left"] == [{"account": "B", "amount": 200_000.0}]
    assert advice["calm"] and advice["good"]


def test_empty_receiver_is_not_calm():
    analysis = analyze(table(life("A") + [("2026-11-10 12:00", "A", "N", 300_000, 900)]))
    advice = advise(Context(analysis.transactions), build_cases(analysis)[0])
    assert not advice["calm"] and "нет других операций" in advice["bad"][0]


def test_returned_debt_is_not_urgent():
    rows = life("A") + life("B")
    alone = analyze(table(rows + [("2026-11-20 12:00", "A", "B", 300_000, 900)])).transactions
    returned = analyze(table(rows + [("2026-11-08 12:00", "B", "A", 290_000, 900), ("2026-11-20 12:00", "A", "B", 300_000, 900)])).transactions
    tiny = analyze(table(rows + [("2026-11-08 12:00", "B", "A", 500, 900), ("2026-11-20 12:00", "A", "B", 300_000, 900)])).transactions
    assert alone["risk_score"].max() == tiny.iloc[-1]["risk_score"] == 65 > returned.iloc[-1]["risk_score"]


def test_three_empty_accounts_are_enough_for_scatter():
    parts = [(f"2026-11-10 1{i}:00", "A", f"N{i}", 40_000, 900) for i in range(3)]
    # Те же суммы людям, у которых есть своя жизнь, срочными не становятся
    friends = [row for i in range(3) for row in life(f"N{i}")]
    usual = [(when, a, b, 12_000, age) for when, a, b, _, age in life("A")]
    count = lambda rows: sum(case.kind == "Раздача" for case in build_cases(analyze(table(rows))))
    assert count(usual + parts) == 1 and count(usual + parts + friends) == 0


def test_case_api_and_pdf_have_advice():
    from app import app
    client = app.test_client()
    cases = client.get("/api/file").get_json()["cases"]
    case = next(c for c in cases if c["kind"] == "Цепочка посредников")
    assert case["left"] and case["calm"] is False
    advice = client.get("/api/case", query_string={"key": case["key"]}).get_json()["advice"]
    assert advice["signal"]["early"] and advice["ask"]
    single = next(c for c in cases if len(c["tx_ids"]) == 1)
    assert client.get("/api/case", query_string={"key": single["key"]}).get_json()["advice"]["signal"]["text"]
    pdf = client.post("/api/report", json={"case": case["key"]})
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")


def test_live_shows_every_alarm_of_that_day(demo):
    """Быстрый расчёт «Эфира» совпадает с полным проигрыванием: те же лишние тревоги, ни одну не спрятали."""
    from trace_lite.advice import live
    from trace_lite.rules import run_rules
    from trace_lite.scoring import combine
    df, ctx, cases = demo
    result = live(df, ctx, cases)
    assert result["complete"] and len(result["signals"]) + result["late"] == sum(case.risk >= 70 for case in cases)
    assert [one["time"] for one in result["signals"]] == sorted(one["time"] for one in result["signals"])
    final, ever = set(df.loc[df["risk_score"] >= 70, "transaction_id"]), set()
    for end in range(1, len(df) + 1):
        found = run_rules(df.iloc[:end]).transactions
        ever |= {i for i, signals in found.items() if i not in ever and combine(signals)[0] >= 70}
    assert {one["tx"] for one in result["extra"]} == ever - final


def test_live_stops_on_time(demo, monkeypatch):
    from trace_lite import advice
    monkeypatch.setattr(advice, "LIVE_SECONDS", -1)
    assert advice.live(*demo) == {"signals": [], "extra": [], "late": 0, "complete": False}


def test_big_payment_before_the_owner_is_the_one_marked():
    """Вор заплатил много в чужом городе, через 15 минут владелец купил хлеб дома: отмечаем крупную, а не хлеб."""
    from trace_lite.loader import REQUIRED, load_csv
    from trace_lite.scoring import analyze
    lines = [f"N{d},2026-01-0{d} 12:00:00,A,SHOP,5000,card,Актобе,500" for d in range(1, 7)]
    lines += ["BIG,2026-01-08 12:00:00,A,SHOP2,30000,card,Шымкент,500", "HOME,2026-01-08 12:15:00,A,SHOP,4000,card,Актобе,500"]
    result = analyze(load_csv("\n".join([",".join(REQUIRED), *lines]).encode())[0])
    risk = result.transactions.set_index("transaction_id")["risk_score"]
    assert risk["BIG"] >= 70 and risk["HOME"] < 70


def scored(*rows):
    from trace_lite.loader import REQUIRED, load_csv
    from trace_lite.scoring import analyze
    past = [f"N{d},2026-01-0{d} 12:00:00,A,SHOP,20000,card,Астана,500" for d in range(1, 7)]
    result = analyze(load_csv("\n".join([",".join(REQUIRED), *past, *rows]).encode())[0])
    return result.transactions.set_index("transaction_id")["risk_score"]


@pytest.mark.parametrize("pause, caught", [(60, True), (3, False)])
def test_big_parts_to_empty_accounts(pause, caught):
    """Части по 150 000 ₸ на пустые счета с паузами это раздача, а пачкой за несколько минут похоже на зарплату."""
    risk = scored(*(f"P{n},2026-01-08 {10 + n * pause // 60}:{n * pause % 60:02}:00,A,NEW{n},150000,mobile,Астана,500" for n in range(5)))
    assert all((risk[f"P{n}"] >= 70) == caught for n in range(5))


@pytest.mark.parametrize("time, caught", [("12:30", True), ("14:30", False)])
def test_near_cities_are_checked_by_car(time, caught):
    """Караганда и Астана рядом: за полчаса не доехать, за два с половиной часа можно."""
    risk = scored("C1,2026-01-08 12:00:00,A,SHOP,20000,card,Астана,500", f"C2,2026-01-08 {time}:00,A,SHOP,60000,card,Караганда,500")
    assert (risk["C2"] >= 70) == caught


def test_money_melts_while_bank_waits():
    """Чем позже банк ответит на сигнал, тем меньше денег можно остановить. В момент сигнала сумма та же, что и раньше."""
    import app as site
    signals = site.app.test_client().get("/api/live").get_json()["signals"]
    early = [one for one in signals if one["early"]]
    assert len(early) == 14
    for one in signals:
        if not one["early"]:
            assert one["left"] == []
            continue
        seconds, sums = zip(*one["left"])
        assert one["left"][0] == [0, one["saved"]] and sums[-1] == 0
        assert list(seconds) == sorted(seconds) and list(sums) == sorted(sums, reverse=True)

    def total(minutes):
        return round(sum([left for after, left in one["left"] if not after or after <= minutes * 60][-1] for one in early))
    assert [total(minutes) for minutes in (0, 15, 30, 60, 120, 240)] == [5143600, 4949900, 4087000, 2154300, 49700, 0]


def test_pause_keeps_the_money_and_shows_its_price(demo):
    """Пауза держит только счета, где лежат деньги дела. В цену входят и лишние тревоги, а переводы из дел обычными не считаем."""
    from trace_lite.advice import live, pause_price
    df, ctx, cases = demo
    result = live(df, ctx, cases)
    held = {account for one in result["signals"] + result["extra"] for account in one["hold"]}
    assert result["pause"] == {"minutes": 120, "accounts": len(held), "transfers": 0, "amount": 0.0}
    late = {one["key"]: dict(map(tuple, one["left"])) for one in result["signals"] if one["early"]}
    assert sum(steps[0] for steps in late.values()) == 5_143_600
    # Обычный перевод со счёта на паузе попадает в цену, а тот же перевод после паузы нет
    row = df[~df["transaction_id"].isin({i for case in cases for i in case.tx_ids})].iloc[500]
    for minutes, waited in ((119, 1), (121, 0)):
        since = (row["timestamp"] - pd.Timedelta(minutes=minutes)).isoformat()
        price = pause_price(df[df["transaction_id"] == row["transaction_id"]], cases, [{"time": since, "hold": [row["sender_account"]]}], [])
        assert (price["transfers"], price["amount"]) == (waited, row["amount"] * waited)
