"""Вопросы своими словами: программа понимает условия и сама считает, ИИ только подсказывает условия."""
import json
from pathlib import Path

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
    ("Покажи ночные переводы больше 50 тысяч", dict(hour_from=0, hour_to=6, min_amount=50_000)),
    ("Кому ACC0188 отправил больше всего денег?", dict(account="ACC0188", side="sent", show="receivers", sort="amount")),
    ("Сколько денег получил acc60?", dict(account="ACC0060", side="received", show="total")),
    ("Подозрительные операции 24 ноября", dict(risk="высокий", date_from="2026-11-24", date_to="2026-11-24")),
    ("от кого получил деньги счёт 137", dict(account="ACC0137", side="received", show="senders")),
    ("ACC0188 түнде кімге ақша жіберді?", dict(account="ACC0188", side="sent", show="receivers", hour_from=0, hour_to=6)),
    ("Переводы с ACC0217 на ACC0223", dict(account="ACC0217", side="sent", partner="ACC0223")),
    ("Есть ли переводы после 28 ноября больше 100 000?", dict(date_from="2026-11-29", min_amount=100_000)),
    ("сумма от 300 тысяч до 1 млн тенге", dict(min_amount=300_000, max_amount=1_000_000)),
    ("оплаты картой в Шымкенте", dict(channel="card", city="Шымкент")),
    ("кто получил больше всех денег", dict(show="receivers", sort="amount")),
    ("3 последних перевода ACC0188", dict(account="ACC0188", limit=3, sort="new")),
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


@pytest.mark.parametrize("question, words", [
    ("Как зовут владельца ACC0060?", "В файле этого нет"), ("все операции кроме ночных", "пока не понимаем"),
    ("Что было на ACC9999?", "ACC9999 в этом файле нет"), ("ACC0217 мошенник?", "решает не система"), ("погода завтра", "Не получилось понять"),
])
def test_honest_refusals(demo, question, words):
    assert words in search.answer(question, *demo)["text"]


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
