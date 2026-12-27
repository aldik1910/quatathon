"""Группы счетов: какие дела связаны между собой через общие счета.

Строим граф, где с одной стороны дела, с другой счета из этих дел. Каждая связная часть графа - группа.
На риск-скор группа не влияет: в неё может попасть и честный человек.
"""
from dataclasses import dataclass

import networkx as nx
import pandas as pd

from .cases import Case
from .rules import SHOP_SENDERS


@dataclass
class Link:
    """Общий счёт группы и что он делал в каждом деле: {номер дела: роль}."""
    account: str
    roles: dict[str, str]


@dataclass
class Group:
    cases: list[Case]   # по порядку времени
    links: list[Link]   # сначала счета, которые встречаются в большем числе дел
    accounts: int


def _role(rows: pd.DataFrame, account: str) -> str:
    sent, received = (rows["sender_account"] == account).any(), (rows["receiver_account"] == account).any()
    return "получил и отправил" if sent and received else "отправил" if sent else "получил"


def build_groups(tx: pd.DataFrame, cases: list[Case], scores: dict) -> list[Group]:
    """Группы из двух и более дел. Первая в списке та, где связано больше всего дел."""
    payers = tx.groupby("receiver_account")["sender_account"].nunique()
    shops = set(payers[payers >= SHOP_SENDERS].index)
    by_id = tx.set_index("transaction_id")
    graph, members = nx.Graph(), {}
    for case in cases:
        rows = by_id.loc[case.tx_ids]
        graph.add_node(("дело", case.key))
        members[case.key] = {account: _role(rows, account) for account in case.accounts}
        for account, role in members[case.key].items():
            # покупатели одного магазина между собой не связаны, поэтому магазин дела не объединяет
            if account not in shops or role != "получил":
                graph.add_edge(("дело", case.key), ("счёт", account))

    groups = []
    for part in nx.connected_components(graph):
        inside = sorted((c for c in cases if ("дело", c.key) in part), key=lambda c: (c.start, c.key))
        if len(inside) < 2:
            continue
        links = [Link(name, {c.key: members[c.key][name] for c in inside if graph.has_edge((kind, name), ("дело", c.key))})
                 for kind, name in part if kind == "счёт" and graph.degree((kind, name)) > 1]
        links.sort(key=lambda link: (-len(link.roles), -scores.get(link.account, 0), link.account))
        groups.append(Group(inside, links, len({a for c in inside for a in members[c.key]})))
    return sorted(groups, key=lambda g: (-len(g.cases), -max(c.risk for c in g.cases), g.cases[0].start, g.cases[0].key))
