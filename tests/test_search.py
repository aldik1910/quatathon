"""Вопросы своими словами: программа понимает условия и сама считает, ИИ только подсказывает условия."""
import json
from pathlib import Path

import pandas as pd
import pytest

from trace_lite import search
from trace_lite.cases import build_cases
from trace_lite.loader import load_csv
from trace_lite.scoring import analyze

ROOT = Path(__file__).parent.parent


@pytest.fixture(scope="module")
def demo():
    analysis = analyze(load_csv((ROOT / "data" / "transactions.csv").read_bytes())[0])
    return analysis.transactions, build_cases(analysis)


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


def read(question, tx):
    query, left = search.Reader(question, tx).read()
    return {name: value for name, value in vars(query).items() if value is not None and (name, value) != ("show", "list")}, left


@pytest.mark.parametrize("question, expected", [
    ("Покажи ночные переводы больше 50 тысяч", dict(hour_from=0, hour_to=6, min_amount=50_000, over=True)),
    ("Кому ACC0188 отправил больше всего денег?", dict(account="ACC0188", side="sent", show="receivers", sort="amount")),
    ("Сколько денег получил acc60?", dict(account="ACC0060", side="received", show="total")),
    ("Подозрительные операции 24 ноября", dict(risk="высокий", date_from="2026-11-24", date_to="2026-11-24")),
    ("от кого получил деньги счёт 137", dict(account="ACC0137", side="received", show="senders")),
    ("ACC0188 түнде кімге ақша жіберді?", dict(account="ACC0188", side="sent", show="receivers", hour_from=0, hour_to=6)),
    ("Переводы с ACC0217 на ACC0223", dict(account="ACC0217", side="sent", partner="ACC0223")),
    ("Есть ли переводы после 28 ноября больше 100 000?", dict(date_from="2026-11-29", min_amount=100_000, over=True)),
    ("сумма от 300 тысяч до 1 млн тенге", dict(min_amount=300_000, max_amount=1_000_000)),
    ("оплаты картой в Шымкенте", dict(channel="card", city="Шымкент")),
    ("кто получил больше всех денег", dict(show="receivers", sort="amount")),
    ("50 мыңнан асатын түнгі аударымдар", dict(hour_from=0, hour_to=6, min_amount=50_000, over=True)),
    ("ACC0188 ақшаның ең көбін кімге жіберді?", dict(account="ACC0188", side="sent", show="receivers", sort="amount")),
    ("24 қарашадағы күдікті операциялар", dict(risk="высокий", date_from="2026-11-24", date_to="2026-11-24")),
    ("ACC0060 қанша ақша алды?", dict(account="ACC0060", side="received", show="total")),
    ("Қарағандыдағы 100 000 теңгеден көп аударымдар", dict(city="Караганда", min_amount=100_000, over=True)),
    ("күндіз 100 мыңнан асатын аударымдар", dict(hour_from=12, hour_to=18, min_amount=100_000, over=True)),
    ("ACC0188 шотынан кімге ақша жіберілді", dict(account="ACC0188", side="sent", show="receivers")),
    ("3 последних перевода ACC0188", dict(account="ACC0188", limit=3, sort="new")),
    ("кто больше всех получил денег", dict(show="receivers", sort="amount")),
    ("кто больше всех отправил денег", dict(show="senders", sort="amount")),
    ("Кім ең көп ақша алды?", dict(show="receivers", sort="amount")),
    ("Кім ең көп ақша жіберді?", dict(show="senders", sort="amount")),
    ("кто получил деньги от ACC0217", dict(account="ACC0217", side="sent", show="receivers")),
    ("кто прислал деньги на ACC0137", dict(account="ACC0137", side="received", show="senders")),
    ("какие счета моложе месяца с высоким риском", dict(show="senders", max_age=30, risk="высокий")),
    ("новые счета с высоким риском", dict(show="senders", max_age=30, risk="высокий")),
    ("переводы со счетов младше 10 дней больше 50 тысяч", dict(show="senders", max_age=10, min_amount=50_000, over=True)),
    ("счета старше 2 лет", dict(show="senders", min_age=730)),
    ("бір айдан жас күдікті шоттар", dict(show="senders", max_age=30, risk="высокий")),
    ("счета, которым прислали деньги больше трёх отправителей", dict(show="receivers", min_people=4)),
    ("какие счета получили деньги от пяти разных людей за день", dict(show="receivers", min_people=5, within=1)),
    ("кто получил деньги от 5 и более человек", dict(show="receivers", min_people=5)),
    ("кто отправил деньги больше чем 4 получателям за неделю", dict(show="senders", min_people=5, within=7)),
    ("счета, которые ночью отправили деньги четырём разным людям", dict(show="senders", min_people=4, hour_from=0, hour_to=6)),
    ("кому прислали деньги больше 5 человек", dict(show="receivers", min_people=6)),
    ("кому пришли деньги больше чем от 5 человек", dict(show="receivers", min_people=6)),
    ("кто получил деньги более чем от пяти человек", dict(show="receivers", min_people=6)),
    ("переводы между Астаной и Алматы", dict(city="Алматы", more_cities=("Астана",))),
    ("Астана мен Алматы арасындағы аударымдар", dict(city="Алматы", more_cities=("Астана",))),
    ("бір күнде бес адамнан ақша алған шоттар", dict(show="receivers", min_people=5, within=1)),
    ("үш адамнан көп ақша алған шоттар", dict(show="receivers", min_people=4)),
])
def test_program_reads_simple_questions(demo, question, expected):
    assert read(question, demo[0]) == (expected, "")


def test_numbers_come_from_the_file(demo):
    tx, cases = demo
    result = search.answer("Кому ACC0188 отправил больше всего денег?", tx, cases)
    sent = tx[tx["sender_account"] == "ACC0188"].groupby("receiver_account")["amount"].sum()
    assert result["people"][0] == {"account": sent.idxmax(), "amount": float(sent.max()), "count": 1}
    night = search.answer("ночные переводы больше 50 тысяч", tx, cases)
    right = tx[(tx["timestamp"].dt.hour < 6) & (tx["amount"] >= 50_000)]
    assert set(night["tx_ids"]) == set(right["transaction_id"]) and night["found"] == len(right)


@pytest.mark.parametrize("question, side", [("кто больше всех получил денег", "receiver"), ("Кім ең көп ақша алды?", "receiver"), ("кто больше всех отправил денег", "sender")])
def test_who_got_is_not_who_sent(demo, question, side):
    result = search.answer(question, *demo)
    sums = demo[0].groupby(f"{side}_account")["amount"].sum()
    assert result["people"][0]["account"] == sums.idxmax() and sums.idxmax() in result["text"]


def test_young_accounts(demo, monkeypatch):
    """Возраст счёта в файле есть: отвечает программа, а отказ модели его не отменяет."""
    tx, cases = demo
    right = tx[(tx["sender_account_age_days"] < 30) & (tx["risk_level"] == "высокий")]
    result = search.answer("какие счета моложе месяца с высоким риском", tx, cases)
    assert result["found"] == len(right) > 0 and {one["account"] for one in result["people"]} == set(right["sender_account"])
    assert "счёт отправителя моложе 30 дней" in result["understood"]
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    for reply in ({"impossible": True}, {"risk": "высокий", "max_age": 5}):
        again = search.answer("какие счета моложе месяца с высоким риском, глянь-ка", tx, cases, ask=lambda *rest: json.dumps(reply))
        assert again["found"] == len(right)


@pytest.mark.parametrize("question, words", [
    ("Как зовут владельца ACC0060?", "В файле этого нет"), ("все операции кроме ночных", "пока не понимаем"),
    ("Что было на ACC9999?", "ACC9999 в этом файле нет"), ("ACC0217 мошенник?", "решает не система"), ("погода завтра", "Не получилось понять"),
])
def test_honest_refusals(demo, question, words):
    assert words in search.answer(question, *demo)["text"]


@pytest.mark.parametrize("question", ["самый подозрительный счёт", "Какой счёт проверить первым?", "с чего начать проверку", "ең күдікті шот қайсы?", "қай шотты бірінші тексеру керек"])
def test_first_to_check_is_the_top_case(demo, question):
    result = search.answer(question, *demo, ask=lambda *a: pytest.fail("это программа знает без ИИ"))
    assert "дела 01" in result["text"] and demo[1][0].accounts[0] in result["text"] and result["tx_ids"] == demo[1][0].tx_ids


def test_one_operation_by_its_number(demo):
    for question in ("объясни T000367", "T000367", "почему t367 рискованная"):
        text = search.answer(question, *demo)["text"]
        assert "Риск 94 из 100" in text and "по кругу" in text and "дела 01" in text
    assert "T009999 в этом файле нет" in search.answer("объясни T009999", *demo)["text"]


def test_first_with_a_city_keeps_the_city(demo):
    result = search.answer("самые подозрительные переводы в Алматы", *demo)
    assert {"город Алматы", "высокий риск"} <= set(result["understood"])


def test_many_senders(demo):
    """Считаем разных отправителей, а за сутки берём любые 24 часа подряд, не календарный день."""
    tx, cases = demo
    people = tx.groupby("receiver_account")["sender_account"].nunique()
    result = search.answer("счета, которым прислали деньги больше трёх отправителей", tx, cases)
    assert f"Получателей: {(people > 3).sum()}," in result["text"] and 0 < result["found"] < len(tx)
    assert result["understood"] == ["получил от 4 и более отправителей"]
    right = set()
    for name, group in tx.groupby("receiver_account"):
        if any(group[(group["timestamp"] >= at) & (group["timestamp"] <= at + pd.Timedelta(days=1))]["sender_account"].nunique() >= 5 for at in group["timestamp"]):
            right.add(name)
    day = search.answer("какие счета получили деньги от пяти разных людей за день", tx, cases)
    assert {one["account"] for one in day["people"]} == right and "ACC0089" in right


def test_less_is_without_the_number_itself(demo):
    tx, cases = demo
    for question, right, words in (("переводы меньше 1000 тенге", tx["amount"] < 1000, "меньше 1\u00a0000\u00a0₸"), ("переводы до 1000 тенге", tx["amount"] <= 1000, "до 1\u00a0000\u00a0₸"),
                                   ("переводы больше 10 тысяч", tx["amount"] > 10_000, "больше 10\u00a0000\u00a0₸"), ("переводы от 10 тысяч", tx["amount"] >= 10_000, "от 10\u00a0000\u00a0₸")):
        result = search.answer(question, tx, cases)
        assert result["found"] == right.sum() and result["understood"] == [words]


def test_lost_condition_is_not_hidden(demo, monkeypatch):
    """Модель вернула условия без того, о чём спросили: человек видит, какие слова не учтены."""
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    result = search.answer("счета, которые тратили деньги попусту", *demo, ask=lambda *a: json.dumps({"show": "receivers"}))
    assert result["by_ai"] and "попусту" in result["note"]


def test_model_risk_order_does_not_return_the_whole_file(demo, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    reply = json.dumps({"sort": "risk", "date_from": "2026-11-01", "date_to": "2026-11-30"})
    result = search.answer("где тут самая жуть", *demo, ask=lambda *a: reply)
    assert result["found"] == 101 and result["understood"] == ["высокий риск", "сначала рискованные"]


def test_model_only_gives_conditions(demo, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    seen = []

    def model(text, rules, as_json):
        seen.append(text)
        return json.dumps({"account": "[С1]", "side": "sent", "show": "total", "limit": None})
    result = search.answer("сколько слил ACC0188, мой номер 87771234567", *demo, ask=model)
    assert result["by_ai"] and result["understood"] == ["отправил ACC0188"]
    assert "ACC0188" not in seen[0] and "acc0188" not in seen[0] and "87771234567" not in seen[0]
    assert search.answer("ночные переводы", *demo, ask=lambda *a: pytest.fail("простой вопрос понятен без ИИ"))["found"]


@pytest.mark.parametrize("reply", ["не JSON", "[]", '{"city": "Париж"}', '{"account": "[С7]"}', '{"min_amount": "много"}', '{"date_from": "вчера"}', '{"kind": ["x"]}', '{"account": {}}'])
def test_bad_model_answer_is_ignored(demo, monkeypatch, reply):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    result = search.answer("жирные переводы ночью", *demo, ask=lambda *a: reply)
    assert not result["by_ai"] and "жирные" in result["note"] and result["found"]


def test_ask_api():
    from app import app
    client = app.test_client()
    good = client.post("/api/ask", json={"question": "самый крупный перевод"}).get_json()
    assert "T000277" in good["text"] and good["tx_ids"][0] == "T000277"
    for bad in ({}, {"question": " "}, {"question": 5}, {"question": "я" * 301}):
        assert client.post("/api/ask", json=bad).status_code == 400


def test_two_cities_show_both_and_say_why(demo):
    tx, cases = demo
    answer = search.answer("переводы между Астаной и Алматы", tx, cases)
    assert answer["found"] == tx["city"].isin(["Астана", "Алматы"]).sum()
    assert answer["understood"] == ["города: Алматы, Астана"] and "только один город" in answer["note"] and "Не поняли" not in answer["note"]


@pytest.mark.parametrize("reply", [None, {"show": "receivers", "sort": "amount"}, {"show": "receivers", "sort": "amount", "date_from": "2026-11-01", "date_to": "2026-11-30"}, {"show": "receivers", "min_amount": 1}])
def test_says_which_part_is_lost(demo, monkeypatch, reply):
    """«От разных людей» без числа отобрать нельзя. Раньше при ответе ИИ это условие пропадало молча."""
    if reply:
        monkeypatch.setenv("GEMINI_API_KEY", "test")
    result = search.answer("кто получил больше всего от разных людей за ноябрь?", *demo, ask=lambda *rest: json.dumps(reply))
    assert result["by_ai"] == bool(reply) and result["people"]
    assert "«от разных людей»" in result["note"]
    assert not search.answer("кто получил деньги от 5 разных людей", *demo)["note"]
