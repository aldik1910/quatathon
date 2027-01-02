"""Таблица Excel открывается так же, как тот же файл в CSV, а плохая таблица объясняет, что сделать."""
import io
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import Workbook

import app as app_module
from trace_lite.loader import DataError, NeedColumns, load_csv, plain

CSV = (Path(__file__).parent.parent / "data" / "transactions.csv").read_bytes()


def book(rows, *first_sheets) -> bytes:
    file = Workbook()
    for name in first_sheets:
        file.create_sheet(name, 0)
    for row in rows:
        file["Sheet"].append(row)
    out = io.BytesIO()
    file.save(out)
    return out.getvalue()


def rows(table: pd.DataFrame) -> list:
    return [list(table.columns), *([value.to_pydatetime() if isinstance(value, pd.Timestamp) else value for value in row] for row in table.itertuples(index=False))]


@pytest.fixture(scope="module")
def excel():
    """Настоящие типы Excel: даты датами, суммы числами. Первый лист пустой, над таблицей пустая строка."""
    table = pd.read_csv(io.BytesIO(CSV), parse_dates=["timestamp"])
    return book([[], *rows(table)], "Пустой")


def test_same_as_csv(excel):
    expected, _ = load_csv(CSV)
    actual, warnings = load_csv(excel)
    pd.testing.assert_frame_equal(actual, expected)
    assert not warnings


def test_site_gives_same_scores(excel):
    site = app_module.app.test_client()
    answer = site.post("/api/excel", data=excel)
    assert answer.status_code == 200 and answer.mimetype == "text/csv"
    ours, theirs = (site.post("/api/file", data=content).get_json() for content in (answer.data, CSV))
    assert ours["transactions"] == theirs["transactions"] and ours["cases"] == theirs["cases"]


def test_own_columns_are_asked():
    with pytest.raises(NeedColumns) as error:
        load_csv(book([["Когда", "Кто", "Кому", "Сколько"], [datetime(2026, 11, 1, 10), "A", "B", 1500.5], [datetime(2026, 11, 1, 11), "B", "C", 1400]]))
    assert error.value.found


def test_values_keep_their_look():
    text = plain(book([["a", "b", "c", "d"], [datetime(2026, 11, 1, 10, 5), 1500, 1500.5, None], [None] * 4, ["0012", 7.0, "x, y", "z"]])).decode()
    assert text == 'a,b,c,d\n2026-11-01 10:05:00,1500,1500.5,\n0012,7,"x, y",z\n'


@pytest.mark.parametrize("content, message", [
    (b"PK\x03\x04 broken", "не получилось прочитать"),
    (b"\xd0\xcf\x11\xe0" + b"0" * 600, "старый формат"),
    (book([]), "нет строк"),
    (book([["a", "b"]]), "нет строк"),
    (book([["account"], [4400123412341234]]), "длиннее 15 цифр"),
])
def test_clear_message(content, message):
    with pytest.raises(DataError, match=message):
        plain(content)
    answer = app_module.app.test_client().post("/api/excel", data=content)
    assert answer.status_code == 400 and message in answer.get_json()["error"]


def test_too_big(monkeypatch):
    monkeypatch.setattr("trace_lite.excel.MAX_ROWS", 2)
    with pytest.raises(DataError, match="слишком большая"):
        plain(book([["a"], ["1"], ["2"], ["3"]]))
    monkeypatch.setattr("trace_lite.excel.MAX_UNPACKED", 100)
    with pytest.raises(DataError, match="слишком большая"):
        plain(book([["a"], ["1"]]))
