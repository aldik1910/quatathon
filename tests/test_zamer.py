"""Страница замера «вручную против Outflow»: задания верные, похожие и решаются по одному и тому же файлу."""
import csv
import re
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree

import app as app_module

WEB = Path(app_module.ROOT) / "web"
SCRIPT = (WEB / "zamer.js").read_text(encoding="utf-8")
CHAINS = [(start, end, re.findall(r"ACC\d{4}", answer))
          for start, end, answer in re.findall(r'from: "([\d-]+)", to: "([\d-]+)", answer: \[(.+?)\]', SCRIPT)]


def test_page_opens_and_is_not_in_menu():
    client = app_module.app.test_client()
    for name in ("zamer.html", "zamer.js", "zamer.css", "zamer.xlsx"):
        assert client.get("/" + name).status_code == 200
    assert "zamer" not in (WEB / "index.html").read_text(encoding="utf-8")
    assert "innerHTML" not in SCRIPT


def test_each_period_has_exactly_one_chain():
    work = app_module.demo()
    assert len(CHAINS) == 2
    for start, end, answer in CHAINS:
        begin, finish = datetime.fromisoformat(start), datetime.fromisoformat(end) + timedelta(days=1)
        inside = work.tx[(work.tx["timestamp"] >= begin) & (work.tx["timestamp"] < finish)]
        found = set()
        for tx_id in inside[inside["amount"] >= 30_000]["transaction_id"]:
            path = work.tracer.trace(tx_id)
            if path.middle:
                found.add((*path.sources, *path.middle, *path.receivers))
        assert found == {tuple(answer)}


def test_chains_are_alike_and_match_the_task_text():
    work = app_module.demo()
    for _, _, answer in CHAINS:
        case = next(case for case in work.cases if case.accounts == answer)
        rows = work.rows(case.tx_ids).sort_values("timestamp")
        assert [*rows["sender_account"], rows["receiver_account"].iloc[-1]] == answer
        assert len(rows) == 4 and rows["amount"].iloc[0] > 700_000
        assert rows["timestamp"].diff().dropna().max() < timedelta(hours=1)
        assert (rows["amount"] / rows["amount"].shift()).dropna().min() > 0.9


def test_excel_file_has_the_same_operations_and_no_scores():
    space = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(WEB / "zamer.xlsx") as book:
        sheet = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
    table = []
    for row in sheet.iter(space + "row"):
        cells = {re.match("[A-Z]", cell.get("r"))[0]: "".join(cell.itertext()) for cell in row}
        table.append([cells.get(letter, "") for letter in "ABCDEFGH"])
    with open(Path(app_module.ROOT) / "data" / "transactions.csv", encoding="utf-8-sig", newline="") as file:
        source = list(csv.reader(file))
    assert table[0] == source[0] and len(table) == len(source) == 1001
    for ours, row in zip(table[1:], source[1:]):
        moment = datetime(1899, 12, 30) + timedelta(days=float(ours[1]))
        assert abs(moment - datetime.fromisoformat(row[1])) < timedelta(seconds=1)
        assert float(ours[4]) == float(row[4]) and ours[7] == row[7]
        assert [ours[i] for i in (0, 2, 3, 5, 6)] == [row[i] for i in (0, 2, 3, 5, 6)]
