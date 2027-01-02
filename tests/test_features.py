from pathlib import Path

import pytest

import app as app_module
from trace_lite.cases import build_cases
from trace_lite.graph import build_graph, layout_account, layout_flow, money_steps
from trace_lite.groups import build_groups
from trace_lite.loader import load_csv
from trace_lite.quality import SCHEMES, check, make_world
from trace_lite.report import make_report
from trace_lite.rules import Context
from trace_lite.scoring import analyze

ROOT = Path(__file__).parent.parent


@pytest.fixture(scope="module")
def analysis():
    return analyze(load_csv((ROOT / "data/transactions.csv").read_bytes())[0])


def test_every_high_risk_operation_is_in_exactly_one_case(analysis):
    tx = analysis.transactions
    inside = [i for case in build_cases(analysis) for i in case.tx_ids]
    assert len(inside) == len(set(inside))
    high = set(tx.loc[tx["risk_score"] >= 70, "transaction_id"])
    assert high | set(analysis.doubts) == set(inside) and not high & set(analysis.doubts)   # жёлтые дела: крупная сумма обычному человеку


def test_steps_follow_time_and_match_arrows(analysis):
    tx = analysis.transactions
    for scheme in analysis.schemes:
        rows = tx[tx["transaction_id"].isin(scheme.tx_ids)]
        steps, graph = money_steps(rows), build_graph(rows)
        assert len(steps) == len(rows)
        assert {(step["from"], step["to"]) for step in steps} == set(graph.edges)


def test_report_for_every_case(analysis):
    tx = analysis.transactions
    levels = dict(zip(analysis.accounts["account"], analysis.accounts["risk_level"]))
    for case in build_cases(analysis):
        rows = tx[tx["transaction_id"].isin(case.tx_ids)]
        graph = build_graph(rows)
        pdf = make_report(case.kind, case.risk, "высокий", [case.story], rows, graph,
                          layout_flow(graph), levels, "Проверяется", "Заметка")
        assert pdf.startswith(b"%PDF")


def test_report_for_busy_account(analysis):
    tx = analysis.transactions
    rows = tx[tx["receiver_account"] == "ACC0109"]
    graph = build_graph(rows)
    levels = dict(zip(analysis.accounts["account"], analysis.accounts["risk_level"]))
    assert make_report("Счёт", 0, "низкий", ["Нет"], rows, graph, layout_account(graph, "ACC0109"), levels)


def test_quality_is_repeatable_and_honest():
    assert make_world(3).equals(make_world(3))
    totals, table = check(worlds=2)
    assert totals["hits"] + totals["false"] == totals["flagged"]
    assert list(table["Схема"]) == list(SCHEMES) and (table["Подбросили"] == 4).all()


def test_groups_connect_cases_through_shared_accounts(analysis):
    """Дела связаны только общими счетами, магазин их не объединяет, оценки не меняются."""
    before = analysis.transactions["risk_score"].tolist()
    cases = build_cases(analysis)
    scores = dict(zip(analysis.accounts["account"], analysis.accounts["risk_score"]))
    groups = build_groups(analysis.transactions, cases, scores)
    assert [len(g.cases) for g in groups] == [9, 3, 3, 2, 2]
    assert groups[0].links[0].account == "ACC0188" and len(groups[0].links[0].roles) == 3
    keys = [c.key for g in groups for c in g.cases]
    assert len(keys) == len(set(keys))
    shops = Context(analysis.transactions).shops
    for group in groups:
        for link in group.links:
            assert len(link.roles) >= 2
            assert link.account not in shops or "получил" not in link.roles.values()
    assert before == analysis.transactions["risk_score"].tolist()


def test_possible_victims_are_not_red():
    """Необычная сумма, ночная серия или карта в двух городах без других схем не делают счёт красным."""
    work = app_module.demo()
    scores = work.scores
    assert max(scores[a] for a in ("ACC0026", "ACC0047", "ACC0078", "ACC0206")) <= 65
    risky = work.tx[work.tx["transaction_id"].isin({i for case in work.cases for i in case.tx_ids})]
    assert {"ACC0026", "ACC0047", "ACC0078"} <= set(risky["sender_account"])


def test_transit_reason_names_the_right_side():
    reasons = app_module.demo().tx.set_index("transaction_id")["reasons"]
    assert "Получатель отправил почти всю сумму дальше в течение часа" in reasons["T000380"]


def test_single_operations_have_clear_names():
    kinds = [case.kind for case in app_module.demo().cases if len(case.tx_ids) == 1]
    assert sorted(set(kinds)) == ["Карта в двух городах", "Необычная сумма"]
    assert kinds.count("Карта в двух городах") == 4 and len(kinds) == 10
