"""Текст вопросов клиенту: только его операции, без баллов, схемы и обвинений."""
import json
import re
from pathlib import Path

import pytest

import app as app_module
from trace_lite.advice import ASK
from trace_lite.assistant import ACCUSING
from trace_lite.cases import Case
from trace_lite.lang import kazakh, known
from trace_lite.questions import client_questions

ROOT = Path(__file__).parent.parent
SECRET = re.compile(r"риск|балл|подозр|схем|посредник|дело\b|проверк|запрещ|закон", re.IGNORECASE)


@pytest.fixture(scope="module")
def work():
    return app_module.demo()


def texts(work, cases=None):
    for case in cases or work.cases:
        for one in client_questions(work.context, case):
            yield case, one


def every_kind(work):
    """Все схемы, даже те, которых нет в файле кейса: берём переводы настоящего дела и меняем название."""
    base = next(case for case in work.cases if case.kind == "Сбор и вывод")
    return [Case(**{**base.__dict__, "kind": kind}) for kind in ASK]


def test_every_case_has_neutral_text(work):
    seen = set()
    for case, one in texts(work, work.cases + every_kind(work)):
        whole = " ".join(one["facts"] + one["ask"])
        seen.add(case.kind)
        assert one["facts"] and 2 <= len(one["ask"]) <= 5 and len(set(one["ask"])) == len(one["ask"])
        assert not SECRET.search(whole) and not ACCUSING.search(whole), whole
    assert seen == set(ASK)


def test_only_own_operations(work):
    """Чужих счетов и сумм в тексте нет: банк не рассказывает одному клиенту о переводах другого."""
    for case, one in texts(work):
        rows = work.rows(case.tx_ids)
        mine = rows[(rows.sender_account == one["account"]) | (rows.receiver_account == one["account"])]
        allowed = set(mine.sender_account) | set(mine.receiver_account)
        assert set(re.findall(r"ACC\d+", " ".join(one["facts"]))) <= allowed
        sums = {int(re.sub(r"\D", "", text)) for text in re.findall(r"([\d\u00a0]+)\u00a0₸", " ".join(one["facts"]))}
        sent, got = mine[mine.sender_account == one["account"]].amount, mine[mine.receiver_account == one["account"]].amount
        assert sums <= {round(sent.sum()), round(got.sum())}
        for day in re.findall(r"\d\d\.\d\d\.\d{4}", " ".join(one["facts"])):
            assert day in set(mine.timestamp.dt.strftime("%d.%m.%Y"))


def test_people_depend_on_scheme(work):
    """В «Кольце» спрашиваем отправителя, в «Сборе» ещё и тех, кто прислал деньги: у каждого своя сумма и дата."""
    ring = next(case for case in work.cases if case.accounts[:1] == ["ACC0071"] and case.kind == "Кольцо")
    only, = client_questions(work.context, ring)
    assert only["account"] == "ACC0071" and "250\u00a0000" in only["facts"][0] and "245\u00a0000" in only["facts"][1]
    gather = next(case for case in work.cases if case.accounts[0] == "ACC0089")
    people = client_questions(work.context, gather)
    assert [one["role"] for one in people] == ["Отправитель"] * 3 + ["Получатель"] and people[-1]["account"] == "ACC0089"
    assert len({one["facts"][0] for one in people}) == 4 and all("ушёл перевод" in one["facts"][0] for one in people[:3])
    assert all("получатель ACC0089" in one["facts"][0] for one in people[:3])


def test_kazakh_text(work):
    for _, one in texts(work, work.cases + every_kind(work)):
        for text in one["facts"] + one["ask"] + [one["role"]]:
            assert known(text), text
            assert set(re.findall(r"[\d.:]*\d", text)) == set(re.findall(r"[\d.:]*\d", kazakh(text))), text


def test_page_gets_questions(work):
    client = app_module.app.test_client()
    got = client.get("/api/case", query_string={"key": work.cases[0].key}).get_json()["advice"]["questions"]
    assert got == json.loads(json.dumps(client_questions(work.context, work.cases[0])))
    page = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    assert "Коды из SMS и пароли мы не спрашиваем" in page
