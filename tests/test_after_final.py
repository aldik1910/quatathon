"""Замечания жюри после онлайн-этапа: каждое закрыто проверкой."""
import json
from pathlib import Path

import pandas as pd
import pytest

import app as app_module
from trace_lite import proof
from trace_lite.cases import build_cases
from trace_lite.loader import REQUIRED, load_csv
from trace_lite.quality import check_honest
from trace_lite.scoring import analyze

HEADER = ",".join(REQUIRED)


def load(*rows):
    return load_csv("\n".join([HEADER, *rows]).encode())


def row(number, time, sender, receiver, amount, channel="mobile"):
    return f"{number},{time},{sender},{receiver},{amount},{channel},Актобе,500"


def quiet(*accounts):
    """Обычная жизнь счетов, чтобы было с чем сравнить суммы."""
    return [row(f"N{a}{d}", f"2026-01-0{d} 12:00:00", a, "SHOP", 40000) for a in accounts for d in range(1, 7)]


def schemes(rows, kind):
    result = analyze(load(*rows)[0])
    return result, [scheme for scheme in result.schemes if scheme.kind == kind]


# ---------- Поиск цепочек проверяет несколько продолжений ----------

DEAD_END = [row("C1", "2026-02-01 10:00:00", "A", "B", 300000), row("X1", "2026-02-01 10:10:00", "B", "DEAD", 290000),
            row("C2", "2026-02-01 10:20:00", "B", "C", 280000), row("C3", "2026-02-01 10:40:00", "C", "D", 270000)]


def test_first_continuation_can_be_dead_end():
    """Первый подходящий перевод ведёт в тупик, а настоящая цепочка идёт через второй."""
    result, chains = schemes(DEAD_END, "Цепочка посредников")
    assert [chain.tx_ids for chain in chains] == [["C1", "C2", "C3"]]
    assert "несколько подходящих" in chains[0].note and "B" in chains[0].note
    assert "показали самый длинный путь" in build_cases(result)[0].story


def test_slow_chain_checks_every_continuation():
    rows = [DEAD_END[0], DEAD_END[1], row("C2", "2026-02-01 14:00:00", "B", "C", 280000), row("C3", "2026-02-01 18:00:00", "C", "D", 270000)]
    assert [chain.tx_ids for chain in schemes(rows, "Цепочка посредников")[1]] == [["C1", "C2", "C3"]]


def test_operation_belongs_to_one_chain():
    """Два человека прислали деньги одному посреднику: общие звенья не считаем дважды."""
    rows = [row("C0", "2026-02-01 09:55:00", "Z", "B", 290000), *DEAD_END]
    ids = [i for chain in schemes(rows, "Цепочка посредников")[1] for i in chain.tx_ids]
    assert len(ids) == len(set(ids)) >= 3


def test_split_with_other_payment_is_found():
    """Делитель заодно что-то купил, а часть денег сначала ушла не сборщику."""
    rows = [row("S0", "2026-02-01 12:00:00", "A", "HUB", 900000), row("S1", "2026-02-01 12:05:00", "HUB", "P", 440000),
            row("S2", "2026-02-01 12:06:00", "HUB", "Q", 440000), row("S3", "2026-02-01 12:07:00", "HUB", "SHOP", 100000),
            row("S4", "2026-02-01 12:20:00", "P", "OTHER", 350000), row("S5", "2026-02-01 12:25:00", "P", "END", 430000),
            row("S6", "2026-02-01 12:30:00", "Q", "END", 430000)]
    found = schemes(rows, "Разделили и собрали")[1]
    assert len(found) == 1 and set(found[0].tx_ids) == {"S0", "S1", "S2", "S5", "S6"}


# ---------- Независимые серии разделены по времени ----------

def test_two_nights_are_two_series():
    rows = quiet("A") + [row(f"D{d}{i}", f"2026-02-{d} 02:1{i}:00", "A", f"R{d}{i}", 30000) for d in ("03", "20") for i in range(4)]
    result, found = schemes(rows, "Ночная серия")
    assert [len(one.tx_ids) for one in found] == [4, 4]
    reasons = result.transactions.set_index("transaction_id")["reasons"]
    assert "Серия из 4 переводов" in reasons["D030"][0] and "03.02" in reasons["D030"][0] and "20.02" in reasons["D200"][0]
    assert any("Отдельных случаев у счёта: 2" in text for text in result.accounts.set_index("account").loc["A", "reasons"])


def test_two_days_below_limit_are_two_series():
    rows = [row(f"D{d}{i}", f"2026-02-{d} 1{i}:00:00", "A", "X", 49900) for d in ("03", "20") for i in range(3)]
    found = schemes(rows, "Дробление")[1]
    assert [one.tx_ids for one in found] == [["D030", "D031", "D032"], ["D200", "D201", "D202"]]


def test_two_scatters_are_two_cases():
    rows = [row(f"N{d}", f"2026-01-0{d} 12:00:00", "A", "SHOP", 5000) for d in range(1, 7)]
    rows += [row(f"D{d}{i}", f"2026-02-{d} 1{i}:00:00", "A", f"R{d}{i}", 45000) for d in ("03", "20") for i in range(4)]
    assert [len(one.tx_ids) for one in schemes(rows, "Раздача")[1]] == [4, 4]


def test_second_collection_is_found_too():
    """Раньше правило останавливалось после первого вывода, а второй сбор на тот же счёт пропускало."""
    rows = []
    for d in ("03", "20"):
        rows += [row(f"D{d}{i}", f"2026-02-{d} 1{i}:00:00", f"P{i}", "HUB", 40000) for i in range(6)]
        rows.append(row(f"D{d}W", f"2026-02-{d} 18:00:00", "HUB", f"OUT{d}", 230000))
    found = schemes(rows, "Сбор и вывод")[1]
    assert [len(one.tx_ids) for one in found] == [7, 7] and not set(found[0].tx_ids) & set(found[1].tx_ids)


# ---------- Повторные номера ----------

def test_same_row_twice_is_counted_once():
    one = row("T1", "2026-01-01 10:00:00", "A", "B", 100)
    data, warnings = load(one, one)
    assert data["amount"].sum() == 100 and "Лишних копий: 1, номера: T1" in warnings[0]


def test_same_number_of_different_transfers_keeps_money():
    data, warnings = load(row("T1", "2026-01-01 10:00:00", "A", "B", 100), row("T1", "2026-01-01 11:00:00", "C", "D", 700),
                          row("T1 (2)", "2026-01-01 12:00:00", "C", "D", 5), row("T1", "2026-01-01 13:00:00", "C", "D", 9))
    assert data["amount"].sum() == 814 and data["transaction_id"].is_unique
    assert data["transaction_id"].tolist() == ["T1", "T1 (3)", "T1 (2)", "T1 (4)"]
    assert "Один номер стоит у разных переводов: T1." in warnings[0]


def test_broken_row_does_not_eat_good_one():
    """Раньше исправная строка пропадала как повтор, если первая с этим номером была с ошибкой."""
    data, _ = load(row("T1", "не дата", "A", "B", 100), row("T1", "2026-01-01 10:00:00", "A", "B", 100))
    assert data["transaction_id"].tolist() == ["T1"]


# ---------- Дуэль: средний балл подписан ----------

def test_duel_names_average_and_caught():
    client = app_module.app.test_client()
    setup = {"plan": "split", "amount": 900000, "people": 3}
    cells = [cell for line in client.post("/api/duel/map", json=setup).get_json()["cells"] for cell in line]
    assert all((cell["caught"] / cell["total"] >= 0.5) == (cell["verdict"] == "caught") for cell in cells)
    game = client.post("/api/duel", json={**setup, "pause": 10, "fee": 5}).get_json()
    risks = [move["risk"] for move in game["moves"]]
    assert game["highest"] == max(risks) and game["average"] == round(sum(risks) / len(risks))
    page = (Path(app_module.ROOT) / "web" / "duel.js").read_text(encoding="utf-8")
    assert "средний балл по схеме" in page


# ---------- Каждый признак нужен ----------

def test_proof_file_matches_rules():
    """Поменяли правило и забыли пересчитать proof.json: тест напомнит (python -m trace_lite.proof)."""
    saved = json.loads(proof.FILE.read_text(encoding="utf-8"))
    assert {sign["name"]: sign["demo"] for sign in saved["signs"]} == proof.demo_effect()
    for sign in saved["signs"]:
        assert sign["found"] > sign["without"] and sum(step["now"] for step in sign["sweep"]) == 1
        assert sign["help"] and sign["limit"]
    assert app_module.app.test_client().get("/api/signs").get_json() == saved


@pytest.mark.parametrize("kind", ["Скинулись на подарок", "Разделили счёт ночью", "Несколько покупок по 49 900 ₸", "Зарплата"])
def test_honest_cases_are_not_red(kind):
    assert check_honest(worlds=5)[kind] == [0, 10]


def test_dense_file_is_fast():
    """Много похожих сумм подряд: проверка всех продолжений не должна вешать сайт."""
    start = pd.Timestamp("2026-03-01")
    rows = [row(f"T{i}", start + pd.Timedelta(seconds=40 * i), f"A{i * 7 % 60}", f"A{(i * 11 + 1) % 60}", 100000 + i % 90) for i in range(4000)]
    data = load(*rows)[0]
    began = pd.Timestamp.now()
    analyze(data)
    assert (pd.Timestamp.now() - began).total_seconds() < 15
