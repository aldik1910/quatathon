"""Файл банка со своими названиями колонок: подсказываем, где что, а решает человек."""
import io
import json
from pathlib import Path

import pandas as pd
import pytest

from app import app
from trace_lite.columns import MARK, guess
from trace_lite.loader import DataError, NeedColumns, load_csv

ROOT = Path(__file__).parent.parent
OURS = pd.read_csv(ROOT / "data" / "transactions.csv", dtype=str)
NAMES = {"transaction_id": "Номер операции", "timestamp": "Дата и время", "sender_account": "Счёт отправителя", "receiver_account": "Счёт получателя",
         "amount": "Сумма, KZT", "channel": "Канал", "city": "Город", "sender_account_age_days": "Возраст счёта отправителя, дней"}


def chosen(table, choice, **how) -> bytes:
    return MARK + json.dumps(choice).encode() + b"\n" + table.to_csv(index=False, **how).encode("utf-8")


def test_bank_file_gives_the_same_answer():
    table = OURS.rename(columns=NAMES)[list(NAMES.values())[::-1]]
    with pytest.raises(NeedColumns) as need:
        load_csv(table.to_csv(index=False, sep=";").encode("cp1251"))
    places = need.value.found["guess"]
    assert {field: need.value.found["columns"][place]["name"] for field, place in places.items()} == {ours: name.lower() for ours, name in NAMES.items()}
    ready, warnings = load_csv(chosen(table, places, sep=";"))
    usual, _ = load_csv((ROOT / "data" / "transactions.csv").read_bytes())
    pd.testing.assert_frame_equal(ready, usual)
    assert not warnings


def test_date_and_time_apart_without_extra_columns():
    day = pd.to_datetime(OURS["timestamp"])
    table = pd.DataFrame({"Дата": day.dt.strftime("%d.%m.%Y 0:00:00"), "Время": day.dt.hour.astype(str) + day.dt.strftime(":%M:%S"), "Имя отправителя": "Клиент",
                          "IBAN отправителя": OURS["sender_account"], "IBAN получателя": OURS["receiver_account"], "Сумма комиссии": "0", "Сумма": OURS["amount"]})
    places = guess(list(table.columns))
    assert places == {"timestamp": 0, "time": 1, "sender_account": 3, "receiver_account": 4, "amount": 6}
    ready, warnings = load_csv(chosen(table, places))
    usual, _ = load_csv((ROOT / "data" / "transactions.csv").read_bytes())
    for column in ("timestamp", "sender_account", "receiver_account", "amount"):
        assert ready[column].tolist() == usual[column].tolist(), column
    assert ready["transaction_id"].is_unique and any("пронумеровали" in text for text in warnings) and any("Карта в двух городах" in text for text in warnings)


@pytest.mark.parametrize("choice, text", [
    ({}, "Выберите колонки"), ({"timestamp": 1, "sender_account": 2, "receiver_account": 2, "amount": 4}, "дважды"),
    ({"timestamp": 99, "sender_account": 2, "receiver_account": 3, "amount": 4}, "нет"), ({"timestamp": -1, "sender_account": 2, "receiver_account": 3, "amount": 4}, "нет"),
    ({"timestamp": "1", "sender_account": 2, "receiver_account": 3, "amount": 4}, "нет"), ({"timestamp": True, "sender_account": 2, "receiver_account": 3, "amount": 4}, "нет")])
def test_wrong_choice_is_explained(choice, text):
    with pytest.raises(NeedColumns, match=text):
        load_csv(chosen(OURS, choice))


def test_broken_choice_and_text_are_not_tables():
    with pytest.raises(NeedColumns):
        load_csv(MARK + b"{oops\n" + OURS.to_csv(index=False).encode())
    with pytest.raises(DataError) as plain:
        load_csv("просто текст\nбез таблицы".encode())
    assert not isinstance(plain.value, NeedColumns)


def test_server_sends_columns_and_opens_chosen_file():
    client, table = app.test_client(), OURS.rename(columns=NAMES)
    answer = client.post("/api/file", data={"csv": (io.BytesIO(table.to_csv(index=False).encode()), "a.csv")})
    assert answer.status_code == 400 and len(answer.json["columns"]) == 8 and answer.json["columns"][4]["example"] == OURS["amount"][0]
    opened = client.post("/api/file", data=chosen(table, answer.json["guess"]))
    assert opened.status_code == 200 and len(opened.json["cases"]) == 26


@pytest.mark.parametrize("gone", [["city"], ["channel", "city", "sender_account_age_days"], ["transaction_id", "channel", "city", "sender_account_age_days"]])
def test_file_without_optional_columns_opens_at_once(gone):
    ready, warnings = load_csv(OURS.drop(columns=gone).to_csv(index=False).encode("utf-8"))
    usual, _ = load_csv((ROOT / "data" / "transactions.csv").read_bytes())
    for column in ("timestamp", "sender_account", "receiver_account", "amount"):
        assert ready[column].tolist() == usual[column].tolist(), column
    assert ready["transaction_id"].is_unique and any("Карта в двух городах" in text for text in warnings)


def test_optional_column_under_another_name_is_still_asked():
    with pytest.raises(NeedColumns, match="city"):
        load_csv(OURS.rename(columns={"city": "Город"}).to_csv(index=False).encode("utf-8"))
