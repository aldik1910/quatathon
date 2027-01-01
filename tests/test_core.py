from pathlib import Path

import pandas as pd
import pytest

from trace_lite.loader import REQUIRED, DataError, load_csv
from trace_lite.scoring import analyze, results_csv

ROOT = Path(__file__).parent.parent


def table(rows):
    """Строки (время, отправитель, получатель, сумма) + обычный фон по 5 000 ₸."""
    normal = [(f"2026-01-0{day} 12:00:00", sender, "SHOP", 5000)
              for day in range(1, 6) for sender in ("A", "B", "C", "D", "E")]
    lines = [",".join(REQUIRED)]
    for number, (time, sender, receiver, amount) in enumerate(normal + rows):
        lines.append(f"T{number},{time},{sender},{receiver},{amount},mobile,Актобе,500")
    return load_csv("\n".join(lines).encode())[0]


def kinds(rows):
    return {scheme.kind for scheme in analyze(table(rows)).schemes}


def test_demo_file_and_results_match():
    data, warnings = load_csv((ROOT / "data/transactions.csv").read_bytes())
    analysis = analyze(data)
    assert len(data) == 1000 and not warnings
    assert analysis.transactions["risk_score"].between(0, 95).all()
    assert analysis.transactions["reasons"].str.len().between(1, 3).all()
    assert (ROOT / "results.csv").read_text(encoding="utf-8") == results_csv(analysis)


def test_chain():
    assert "Цепочка посредников" in kinds([
        ("2026-02-01 12:00:00", "A", "X", 300000), ("2026-02-01 12:20:00", "X", "Y", 290000),
        ("2026-02-01 12:40:00", "Y", "Z", 280000)])


def test_ring():
    assert "Кольцо" in kinds([
        ("2026-02-01 12:00:00", "A", "B", 300000), ("2026-02-01 15:00:00", "B", "C", 295000),
        ("2026-02-01 18:00:00", "C", "A", 290000)])


def ring_of(size, hours=7):
    """Обычные для этих счетов суммы, поэтому другие правила такое кольцо не замечают."""
    names = [f"R{i}" for i in range(size)]
    usual = [(f"2026-01-{10 + day} 12:00:00", name, "SHOP", 60000) for day in range(4) for name in names]
    start = pd.Timestamp("2026-02-01 08:00:00")
    return usual + [(str(start + pd.Timedelta(hours=hours * i)), name, names[(i + 1) % size], 60000 - 500 * i)
                    for i, name in enumerate(names)]


@pytest.mark.parametrize("size", [3, 6, 7, 8, 10])
def test_long_ring(size):
    result = analyze(table(ring_of(size)))
    assert "Кольцо" in {scheme.kind for scheme in result.schemes}
    assert (result.transactions["risk_score"].iloc[-size:] >= 70).all()


def test_too_slow_ring_is_not_a_ring():
    assert "Кольцо" not in kinds(ring_of(7, hours=30))


def test_unusual_amount_with_short_history():
    """После двух прошлых операций высокий риск даёт только превышение от 20 раз."""
    for amount, high in ((130000, True), (75000, False)):
        rows = [("2026-01-10 12:00:00", "N", "SHOP", 5000), ("2026-01-12 12:00:00", "N", "SHOP", 5000),
                ("2026-02-01 12:00:00", "N", "NEW", amount)]
        assert (analyze(table(rows)).transactions["risk_score"].iloc[-1] >= 70) == high


def test_split_and_collect():
    assert "Разделили и собрали" in kinds([
        ("2026-02-01 12:00:00", "A", "X", 400000), ("2026-02-01 12:10:00", "X", "P", 200000),
        ("2026-02-01 12:15:00", "X", "Q", 190000), ("2026-02-01 12:40:00", "P", "Z", 195000),
        ("2026-02-01 12:45:00", "Q", "Z", 185000)])


def test_below_limit():
    assert "Дробление" in kinds([(f"2026-02-01 1{h}:00:00", "A", "X", 49900) for h in range(4)])


def test_salary_is_not_high_risk():
    rows = [(f"2026-02-01 10:{i:02}:00", "FIRM", f"P{i}", 200000 + i * 7000) for i in range(12)]
    result = analyze(table(rows)).transactions
    assert result[result["sender_account"] == "FIRM"]["risk_score"].max() < 70


def test_purchase_in_shop_is_not_high_risk():
    rows = [("2026-02-01 12:00:00", f"N{i}", "SHOP", 5000) for i in range(10)]
    rows += [("2026-02-02 12:00:00", "A", "X", 6000), ("2026-02-03 12:00:00", "A", "SHOP", 900000)]
    result = analyze(table(rows)).transactions
    assert result.loc[result["amount"] == 900000, "risk_score"].item() < 70


@pytest.mark.parametrize("content", [b"", b"a,b\n1,2", b"\x00\xff\xfe", ",".join(REQUIRED).encode()])
def test_bad_file_gives_clear_error(content):
    with pytest.raises(DataError):
        load_csv(content)


def test_bad_rows_are_skipped():
    good = "T1,2026-01-01 10:00:00,A,B,100,web,Актобе,5"
    bad = "T2,не дата,A,B,-5,web,Актобе,5"
    data, warnings = load_csv("\n".join([",".join(REQUIRED), good, good, bad]).encode())
    assert len(data) == 1 and len(warnings) == 2


def test_one_row_file():
    data = pd.DataFrame(table([]).head(1))
    assert len(analyze(data).transactions) == 1


def test_slow_chain_is_found():
    """Деньги лежат на счёте до трёх часов, и уходит только 75%."""
    assert "Цепочка посредников" in kinds([
        ("2026-02-01 10:00:00", "A", "X", 400000), ("2026-02-01 12:30:00", "X", "Y", 300000),
        ("2026-02-01 15:00:00", "Y", "Z", 240000)])


def test_ring_is_not_reported_twice():
    found = kinds([
        ("2026-02-01 12:00:00", "A", "B", 300000), ("2026-02-01 13:00:00", "B", "C", 295000),
        ("2026-02-01 14:00:00", "C", "D", 290000), ("2026-02-01 15:00:00", "D", "A", 285000)])
    assert found == {"Кольцо"}


def test_series_well_below_limit():
    assert "Дробление" in kinds([(f"2026-02-01 1{h}:00:00", "A", "X", 95500 + h * 900) for h in range(3)])


def test_two_sums_below_limit_are_not_a_scheme():
    assert "Дробление" not in kinds([(f"2026-02-01 1{h}:00:00", "A", "X", 49900) for h in range(2)]
                                    + [("2026-02-02 10:00:00", "B", "X", 7000)])


def test_slow_split_is_found():
    """Части ушли через полтора часа и ещё через два часа собрались на одном счёте."""
    assert "Разделили и собрали" in kinds([
        ("2026-02-01 12:00:00", "A", "X", 400000), ("2026-02-01 13:30:00", "X", "P", 200000),
        ("2026-02-01 13:35:00", "X", "Q", 190000), ("2026-02-01 15:30:00", "P", "Z", 160000),
        ("2026-02-01 15:35:00", "Q", "Z", 150000)])


def test_salary_is_low_risk_in_demo_file():
    tx = analyze(load_csv((ROOT / "data/transactions.csv").read_bytes())[0]).transactions
    salary = tx[tx["sender_account"].isin(["ACC0033", "ACC0056", "ACC0094"])]
    assert (salary["risk_score"] < 40).all()


def test_possible_victim_account_is_not_red():
    """Деньги увели одним переводом: операция рискованная, а счёт владельца красным не становится."""
    result = analyze(load_csv((ROOT / "data/transactions.csv").read_bytes())[0])
    risk = result.accounts.set_index("account")["risk_score"]
    assert (risk[["ACC0217", "ACC0214", "ACC0076", "ACC0158", "ACC0054"]] < 70).all()
    first = result.transactions.query("sender_account == 'ACC0217' and amount == 900000")
    assert (first["risk_score"] >= 70).all() and len(first) == 1


def test_night_series_is_high_risk_in_demo_file():
    """Три счёта около трёх часов ночи отправили деньги пяти разным людям каждый."""
    tx = analyze(load_csv((ROOT / "data/transactions.csv").read_bytes())[0]).transactions
    night = tx[tx["sender_account"].isin(["ACC0076", "ACC0078", "ACC0188"]) & (tx["timestamp"].dt.hour < 6)]
    assert len(night) == 15 and (night["risk_score"] >= 70).all()
