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
SHIFTS = [(datetime.fromisoformat(start), datetime.fromisoformat(end) + timedelta(days=1), [re.findall(r"ACC\d{4}", line) for line in answers.strip().splitlines()])
          for start, end, answers in re.findall(r'from: "([\d-]+)", to: "([\d-]+)", answers: \[\n(.+?)\n  \] \}', SCRIPT, re.S)]


def test_page_opens_and_is_not_in_menu():
    client = app_module.app.test_client()
    for name in ("zamer.html", "zamer.js", "zamer.css", "zamer.xlsx"):
        assert client.get("/" + name).status_code == 200
    assert "zamer" not in (WEB / "index.html").read_text(encoding="utf-8")
    assert "innerHTML" not in SCRIPT


def chains_by_hand(rows) -> set:
    """Все цепочки по словам задания, без наших правил: три перевода и больше, один день, дальше ушло не меньше 80%."""
    found = set()

    def go(path):
        last = path[-1]
        nexts = [row for row in rows if row.sender_account == last.receiver_account and timedelta(0) < row.timestamp - last.timestamp <= timedelta(days=1)
                 and 0.8 * last.amount <= row.amount <= last.amount]
        for row in nexts:
            go([*path, row])
        if not nexts and len(path) >= 3:
            found.add((path[0].sender_account, *(row.receiver_account for row in path)))

    for row in rows:
        go([row])
    return {one for one in found if not any(one != other and one == other[-len(one):] for other in found)}


def test_each_shift_has_exactly_these_chains():
    work = app_module.demo()
    assert len(SHIFTS) == 2
    for begin, finish, answers in SHIFTS:
        inside = work.tx[(work.tx["timestamp"] >= begin) & (work.tx["timestamp"] < finish)]
        assert chains_by_hand(list(inside.itertuples())) == {tuple(one) for one in answers}
        for answer in answers:   # на сайте каждая из них тоже есть отдельным делом
            assert any(case.accounts == list(dict.fromkeys(answer)) for case in work.cases)


def test_shifts_are_alike_and_task_does_not_give_the_answer():
    work, sizes = app_module.demo(), []
    for begin, finish, answers in SHIFTS:
        inside = work.tx[(work.tx["timestamp"] >= begin) & (work.tx["timestamp"] < finish)]
        sizes.append((len(inside), finish - begin, len(answers), sum(one[0] == one[-1] for one in answers)))
    assert sizes[0] == sizes[1] and f"const ALL = {sizes[0][2]};" in SCRIPT
    task = re.search(r'class: "task" \}, `(.+?)`', SCRIPT)[1]
    assert "₸" not in task and not re.search(r"\d", task.replace("SHIFTS[chain]", ""))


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


def test_personal_links_share_the_orders_evenly():
    orders = re.search(r"const ORDERS = \[\n(.+?)\n\];", SCRIPT, re.S)[1].strip().splitlines()
    links = int(re.search(r"LINKS = (\d+)", SCRIPT)[1])
    assert links % len(orders) == 0 and f"/^[1-{links}]$/" in SCRIPT
    assert "order: (NUMBER - 1) % ORDERS.length" in SCRIPT
