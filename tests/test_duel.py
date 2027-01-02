"""Дуэль, новые правила и защита сервера."""
import gzip
import threading
import time
from pathlib import Path

import pandas as pd
import pytest

import app as app_module
from trace_lite import assistant, duel
from trace_lite.cases import build_cases
from trace_lite.loader import REQUIRED, load_csv
from trace_lite.rules import median_of_others
from trace_lite.scoring import analyze

ROOT = Path(__file__).parent.parent
SETUP = {"plan": "chain", "amount": 900000, "people": 4, "pause": 30, "fee": 10}


@pytest.fixture(scope="module")
def client():
    return app_module.app.test_client()


@pytest.fixture(scope="module")
def work():
    return app_module.demo()


@pytest.fixture(autouse=True)
def fresh_ai_limits():
    app_module._asked_ai.clear()


# ---------- Дуэль ----------

@pytest.mark.parametrize("plan, people", [("chain", 4), ("ring", 3), ("split", 3), ("spread", 10), ("spread", 5)])
@pytest.mark.parametrize("amount", [50000, 900000])
@pytest.mark.parametrize("pause, fee", [(10, 5), (240, 10), (2880, 0)])
def test_duel_scores_equal_whole_file(work, plan, amount, people, pause, fee):
    """Дуэль считает только нужные строки, но оценки те же, как если бы схема лежала в самом файле."""
    moves = duel.make_moves(work.arena, plan, amount, people, pause, fee)
    everything = pd.concat([work.tx[REQUIRED], moves], ignore_index=True).sort_values("timestamp", kind="stable")
    whole = analyze(everything).transactions.set_index("transaction_id")["risk_score"]
    game = duel.play(work.arena, plan, amount, people, pause, fee)
    assert {move["id"]: move["risk"] for move in game["moves"]} == {i: whole[i] for i in moves["transaction_id"]}


def test_duel_map_matches_single_games(client):
    card = client.post("/api/duel/map", json=SETUP).get_json()
    assert len(card["cells"]) == len(card["across"]) and all(len(line) == len(card["pauses"]) for line in card["cells"])
    for pause, fee in ((30, 10), (2880, 50)):
        game = client.post("/api/duel", json={**SETUP, "pause": pause, "fee": fee}).get_json()
        assert card["cells"][card["across"].index(fee)][card["pauses"].index(pause)]["verdict"] == game["verdict"]


def test_duel_does_not_touch_file(client, work):
    before = client.get("/api/results.csv").data
    assert client.post("/api/duel", json=SETUP).get_json()["verdict"] == "caught"
    assert client.get("/api/results.csv").data == before and not work.tx["transaction_id"].str.startswith("Ход").any()


def test_duel_works_for_file_without_calm_clients(client):
    one = (",".join(REQUIRED) + "\nT1,2026-01-01 10:00:00,A,B,100,web,Актобе,").encode()
    key = client.post("/api/file", data=one).get_json()["file"]
    assert client.post("/api/duel", json={**SETUP, "file": key}).get_json()["total"] == 4


@pytest.mark.parametrize("change", [{"plan": "нет"}, {"plan": ["chain"]}, {"people": 99}, {"people": "4"}, {"amount": 1.5}, {"pause": True}, {"fee": -1}])
def test_duel_rejects_wrong_setup(client, change):
    assert client.post("/api/duel", json={**SETUP, **change}).status_code == 400


# ---------- Правила ----------

def scored(rows):
    normal = [f"N{day},2026-01-0{day} 12:00:00,A,SHOP,5000,mobile,Актобе,500" for day in range(1, 7)]
    return analyze(load_csv("\n".join([",".join(REQUIRED), *normal, *rows]).encode())[0])


def chain(pause, share):
    start, amount, rows = pd.Timestamp("2026-02-01 10:00"), 500000, []
    for i in range(4):
        rows.append(f"C{i},{start + pd.Timedelta(minutes=pause * i)},{'ABCDE'[i]},{'ABCDE'[i + 1]},{amount:.0f},mobile,Актобе,500")
        amount *= share
    return rows


def last_link(pause, share=0.95):
    return scored(chain(pause, share)).transactions.set_index("transaction_id").loc["C2", "risk_score"]


def test_one_more_minute_does_not_hide_chain():
    """Раньше при паузе 181 минута оценка падала с 80 до 0."""
    assert last_link(170) >= 70 and last_link(181) >= 70
    life = [f"L{a}{d},2026-01-1{d} 12:00:00,{a},SHOP,5000,mobile,Актобе,500" for a in "BCDE" for d in range(1)]
    points = [scored(life + chain(pause, 0.95)).transactions.set_index("transaction_id").loc["C2", "risk_score"]
              for pause in (170, 240, 360, 540, 700)]
    assert points == sorted(points, reverse=True) and points[-1] < 70


def test_empty_accounts_do_not_hide_by_waiting():
    """Посредники без других операций: пауза в двое суток схему не прячет, а в четверо это уже не цепочка."""
    assert last_link(60 * 48) >= 70 and last_link(60 * 96) < 70


def test_spread_to_many_people():
    rows = [f"D{i},2026-02-01 1{i}:00:00,A,R{i},99000,mobile,Актобе,500" for i in range(5)]
    result = scored(rows)
    assert (result.transactions.tail(5)["risk_score"] >= 70).all()
    assert [scheme.kind for scheme in result.schemes] == ["Раздача"]


def test_equal_salary_is_not_high_risk():
    """Фирма каждый месяц платит одинаковую зарплату: суммы те же, но для неё это обычная жизнь."""
    rows = [f"Z{month}{i},2026-0{month}-10 10:{i:02}:00,FIRM,W{i},99000,web,Актобе,900" for month in (2, 3, 4) for i in range(8)]
    tx = scored(rows).transactions
    assert tx.loc[tx["sender_account"] == "FIRM", "risk_score"].max() < 70


def test_scatter_to_new_people():
    """Части меньше 100 000 ₸ и не похожи на круглый порог, но для счёта это в 12 раз больше обычного."""
    rows = [f"D{i},2026-02-0{1 + i // 2} 1{i}:00:00,A,R{i},{60000 + i * 1300},mobile,Актобе,500" for i in range(5)]
    result = scored(rows)
    assert (result.transactions.tail(5)["risk_score"] >= 70).all()
    assert [scheme.kind for scheme in result.schemes] == ["Раздача"]
    assert "раздал" in " ".join(result.transactions.iloc[-1]["reasons"])
    # владелец счёта может быть пострадавшим, поэтому сам счёт красным не становится
    assert result.accounts.set_index("account").loc["A", "risk_score"] <= 65
    assert "новым получателям" in build_cases(result)[0].story


def test_scatter_ignores_usual_payments():
    """Тем же людям уже платили, частей мало или суммы выросли несильно, а у получателей есть и другие операции: это не раздача."""
    known = [f"K{i},2026-01-2{i} 10:00:00,A,R{i},5000,mobile,Актобе,500" for i in range(5)]
    again = [f"D{i},2026-02-01 1{i}:00:00,A,R{i},45000,mobile,Актобе,500" for i in range(5)]
    few = [f"D{i},2026-02-01 1{i}:00:00,A,R{i},45000,mobile,Актобе,500" for i in range(3)]
    usual = [f"D{i},2026-02-01 1{i}:00:00,A,R{i},21000,mobile,Актобе,500" for i in range(5)]
    lived = [f"L{i},2026-02-02 1{i}:00:00,R{i},SHOP,3000,card,Актобе,500" for i in range(5)]
    for rows in (known + again, few + lived, usual + lived):
        assert not scored(rows).schemes


def test_unusual_amount_below_100_000():
    """Сумма в 14 раз выше обычной новому человеку подозрительна и при 70 000 ₸, а в магазине нет."""
    assert scored(["D1,2026-02-01 12:00:00,A,NEW,70000,mobile,Актобе,500"]).transactions.iloc[-1]["risk_score"] >= 70
    shop = [f"S{i},2026-01-1{i} 12:00:00,B{i},NEW,4000,card,Актобе,500" for i in range(10)]
    assert scored(shop + ["D1,2026-02-01 12:00:00,A,NEW,70000,mobile,Актобе,500"]).transactions.iloc[-1]["risk_score"] < 70


@pytest.mark.parametrize("amounts", [[5, 1, 9], [2, 2, 2, 8], [3, 1, 4, 1, 5, 9, 2, 6]])
def test_fast_median_is_exact(amounts):
    slow = [pd.Series(amounts[:i] + amounts[i + 1:]).median() for i in range(len(amounts))]
    assert median_of_others(amounts) == slow


# ---------- ИИ ----------

def facts_of(work, account):
    info = next(work.accounts[work.accounts["account"] == account].itertuples(index=False))
    return assistant.collect(account, info, work.account_rows(account), work.cases)


def coded(facts, text):
    codes = assistant.Codes()
    assistant._facts(facts, codes)
    return codes.hide(text)


MIXED = ("Сумма операции T000755 в 14 раз превышает среднюю для этого счёта, а получатель ACC0018 является новым.",
         "В операции T000755 клиент отправил 211 900 ₸.", "В операции T000758 деньги ушли на счёт ACC0123.")
TRUE = ("Операция T000758 на 211 900 ₸ в 14 раз выше обычной, получатель ACC0018 новый. "
        "После T000755 от ACC0188 на 214 000 ₸ деньги за 54 минуты ушли дальше в T000758.")


@pytest.mark.parametrize("answer", MIXED)
def test_facts_of_other_operation_are_rejected(work, monkeypatch, answer):
    """Настоящая ошибка ИИ: все числа и номера есть в данных, но относятся к разным операциям."""
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    facts = facts_of(work, "ACC0007")
    draft = assistant.explain(facts, ask=lambda text: coded(facts, answer))
    assert not draft.by_ai and "не прошёл проверку" in draft.note and "[" not in draft.note


def test_usual_amount_belongs_to_sender(work, monkeypatch):
    """Настоящая ошибка ИИ: обычную сумму отправителя ACC0217 он приписал получателю ACC0223."""
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    facts = facts_of(work, "ACC0223")
    first = next(row.transaction_id for row in facts["rows"] if row.sender_account == "ACC0217")
    text = "Операция %s на 900 000 ₸ в 129 раз выше обычной суммы для %s."
    seen = []
    drafts = [assistant.explain(facts, ask=lambda sent: seen.append(sent) or coded(facts, text % (first, name)))
              for name in ("ACC0217", "ACC0223")]
    assert [draft.by_ai for draft in drafts] == [True, False]
    assert "выше обычной для отправителя [С2]" in seen[0]


def test_model_can_fix_its_mistake(work, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    facts, asked = facts_of(work, "ACC0007"), []

    def model(text):
        asked.append(text)
        return coded(facts, MIXED[0] if len(asked) == 1 else TRUE)

    draft = assistant.explain(facts, ask=model)
    assert draft.by_ai and draft.text == TRUE and len(asked) == 2
    assert "отклонён" in asked[1] and "ACC0" not in asked[1] and "T000" not in asked[1]


def test_ai_limit_gives_rules_not_error(client, monkeypatch):
    monkeypatch.setattr(app_module, "explain", lambda facts, **say: assistant.Draft("ИИ", True, ""))
    monkeypatch.setattr(app_module.demo(), "drafts", {})
    accounts = [row["account"] for row in client.get("/api/file").get_json()["accounts"][:12]]
    answers = [client.post("/api/explain", json={"account": account}).get_json() for account in accounts]
    assert [a["by_ai"] for a in answers] == [True] * 10 + [False] * 2 and "Слишком много" in answers[-1]["note"]


# ---------- Сервер ----------

@pytest.mark.parametrize("url", ["/api/explain", "/api/report", "/api/duel"])
@pytest.mark.parametrize("body", [{"account": ["x"]}, {"file": {"a": 1}}, {"case": 5}])
def test_wrong_types_are_not_server_error(client, url, body):
    assert client.post(url, json=body).status_code == 400


def test_packed_upload_and_answer(client):
    csv = (ROOT / "data/demo.csv").read_bytes()
    plain = client.post("/api/file", data=csv)
    small = client.post("/api/file", data=gzip.compress(csv), headers={"Accept-Encoding": "gzip"})
    assert small.headers["Content-Encoding"] == "gzip" and len(small.data) < len(plain.data) / 5
    assert gzip.decompress(small.data) == plain.data
    assert client.post("/api/file", data=gzip.compress(csv)[:-20]).status_code == 400


def test_packed_bomb_is_stopped(client, monkeypatch):
    monkeypatch.setattr(app_module, "MAX_FILE", 1000)
    assert client.post("/api/file", data=gzip.compress(b"0" * 100_000)).status_code == 413


def test_big_file_does_not_block_others(client, monkeypatch):
    app_module.demo()
    started, finish = threading.Event(), threading.Event()

    class Slow:
        def __init__(self, content):
            started.set()
            finish.wait(5)

    monkeypatch.setattr(app_module, "Workspace", Slow)
    thread = threading.Thread(target=app_module.open_file, args=(b"slow",))
    thread.start()
    started.wait(5)
    began = time.monotonic()
    assert client.get("/api/paths").status_code == 200 and time.monotonic() - began < 2
    finish.set()
    thread.join()
    app_module._opened.pop(app_module.file_id(b"slow"))


def test_busy_account_is_fast():
    rows = [f"T{i},{pd.Timestamp('2026-03-01') + pd.Timedelta(seconds=i * 60)},HUB,R{i % 900},{1000 + i % 700},mobile,Актобе,500" for i in range(6000)]
    data = load_csv("\n".join([",".join(REQUIRED), *rows]).encode())[0]
    began = time.monotonic()
    analyze(data)
    assert time.monotonic() - began < 5  # раньше на таком файле уходило больше 10 секунд


def test_messages_and_headers(client):
    assert client.get("/нет").get_json()["error"] == "Такой страницы нет."
    assert client.put("/api/explain").get_json()["error"] == "Такой запрос здесь не работает."
    page = client.get("/")
    assert page.headers["X-Content-Type-Options"] == "nosniff" and "frame-ancestors" in page.headers["Content-Security-Policy"]
    assert "max-age" in client.get("/three.js").headers["Cache-Control"] and client.get("/app.js").headers["Cache-Control"] == "no-cache"
    assert "innerHTML" not in (ROOT / "web" / "duel.js").read_text(encoding="utf-8")


# ---------- Дуэль с жюри ----------

def test_weak_spot_is_checked_by_rules(client, work):
    """Подсказка «поймали бы при …» не догадка: этот вариант правила и правда ловят."""
    hidden = 0
    for plan, people, pause, fee, amount in (("chain", 4, 2880, 50, 3000000), ("ring", 4, 2880, 40, 990000), ("split", 2, 30, 50, 900000), ("spread", 11, 480, 0, 200000), ("chain", 3, 2, 50, 50000)):
        setup = {"plan": plan, "people": people, "pause": pause, "fee": fee, "amount": amount}
        game = client.post("/api/duel", json={**setup, "weak": True}).get_json()
        if game["verdict"] == "caught":
            continue
        hidden += 1
        assert game["weak"]["rule"] and game["weak"]["changes"]
        for change in game["weak"]["changes"]:
            assert client.post("/api/duel", json={**setup, change["what"]: change["value"]}).get_json()["verdict"] == "caught"
    assert hidden >= 3
    assert "weak" not in client.post("/api/duel", json={**SETUP, "weak": True}).get_json()


def test_page_and_server_have_same_sliders():
    page = (ROOT / "web" / "duel.js").read_text(encoding="utf-8")
    amounts = page.split("DUEL_AMOUNTS = [")[1].split("]")[0]
    assert [int(one) * 1000 for one in amounts.split(",")] == duel.AMOUNTS


def test_hall_files_are_served(client):
    assert client.get("/qr-ru.svg").mimetype == client.get("/qr-kk.svg").mimetype == "image/svg+xml"
    assert client.get("/jury").headers["Location"] == "/#duel/jury"
    assert "innerHTML" not in (ROOT / "web" / "hall.js").read_text(encoding="utf-8")


@pytest.mark.parametrize("plan", ["split", "spread"])
def test_parts_give_the_whole_sum(plan):
    """Сумму делим в целых тенге, и вместе части дают ровно её: было «5 000 004 ₸» вместо 5 000 000."""
    arena = app_module.demo().arena
    for amount in duel.AMOUNTS:
        for people in range(duel.PEOPLE[plan][0], duel.PEOPLE[plan][1] + 1):
            moves = duel.make_moves(arena, plan, amount, people, 30, 0)
            sender = arena.sender if plan == "spread" else moves["receiver_account"].iloc[0]
            assert moves.loc[moves["sender_account"] == sender, "amount"].sum() == amount


def test_rounding_does_not_hide_a_split():
    """При комиссии 25% схема проходила только потому, что часть округлилась на полтенге."""
    arena = app_module.demo().arena
    for amount in duel.AMOUNTS:
        for people in range(2, 7):
            assert duel.play(arena, "split", amount, people, 30, 25)["verdict"] == "caught", (amount, people)


def test_reasons_have_no_double_dot():
    arena = app_module.demo().arena
    for plan in duel.PEOPLE:
        for pause in (1440, 2880):
            for move in duel.play(arena, plan, 900000, 4, pause, 10)["moves"]:
                assert ".." not in ". ".join(move["reasons"])
