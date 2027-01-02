"""Складывает сигналы в оценку 0-100, уровень и 1-3 причины."""
from dataclasses import dataclass, field

import pandas as pd

from .rules import Scheme, Signal, run_rules

WEAK_LIMIT = 65   # без сильного сигнала высокий риск не ставим
EXTRA_SHARE = 0.2  # остальные признаки добавляют к самому сильному пятую часть своих баллов
EXTRA_LIMIT = 15   # и не больше 15, поэтому максимум 95: полной уверенности у системы нет
NO_SIGNS = "Явных признаков риска не найдено"


@dataclass
class Analysis:
    transactions: pd.DataFrame
    accounts: pd.DataFrame
    schemes: list[Scheme]
    doubts: list[str] = field(default_factory=list)


def level(score: int) -> str:
    return "высокий" if score >= 70 else "средний" if score >= 40 else "низкий"


def combine(signals: list[Signal]) -> tuple[int, list[str]]:
    best = {}  # одно правило считаем один раз, даже если оно сработало несколько раз
    for signal in signals:
        if signal.rule not in best or signal.points > best[signal.rule].points:
            best[signal.rule] = signal
    ordered = sorted(best.values(), key=lambda s: (s.strong, s.points), reverse=True)
    total = sum(s.points for s in ordered)
    if ordered and ordered[0].strong:
        main = ordered[0].points
        score = main + min(EXTRA_LIMIT, round((total - main) * EXTRA_SHARE))
    else:
        score = min(WEAK_LIMIT, total)
    return score, [s.text for s in ordered[:3]] or [NO_SIGNS]


def analyze(df: pd.DataFrame, without: tuple = ()) -> Analysis:
    findings = run_rules(df, without=without)

    transactions = df.copy()
    results = [combine(findings.transactions.get(i, [])) for i in df["transaction_id"]]
    transactions["risk_score"] = [score for score, _ in results]
    transactions["risk_level"] = [level(score) for score, _ in results]
    transactions["reasons"] = [reasons for _, reasons in results]

    sent, received = ({name: (count, total) for name, count, total in
                       df.groupby(side)["amount"].agg(["count", "sum"]).itertuples()} for side in ("sender_account", "receiver_account"))
    rows = []
    for account in sorted(set(df["sender_account"]) | set(df["receiver_account"])):
        score, reasons = combine(findings.accounts.get(account, []))
        out_count, out_sum = sent.get(account, (0, 0))
        in_count, in_sum = received.get(account, (0, 0))
        rows.append({
            "account": account, "risk_score": score, "risk_level": level(score), "reasons": reasons,
            "sent_count": int(out_count), "sent_sum": out_sum,
            "received_count": int(in_count), "received_sum": in_sum,
        })
    accounts = pd.DataFrame(rows).sort_values("risk_score", ascending=False, kind="stable")
    return Analysis(transactions, accounts.reset_index(drop=True), findings.schemes, findings.doubts)


def results_csv(analysis: Analysis) -> str:
    """Файл для жюри: ровно две колонки, те же оценки, что в интерфейсе."""
    table = analysis.transactions[["transaction_id", "risk_score"]].sort_values("transaction_id")
    # Номер вида «=ССЫЛКА(...)» Excel выполнил бы как формулу, с апострофом это просто текст
    table["transaction_id"] = table["transaction_id"].str.replace(r"^(?=[=+\-@\t\r])", "'", regex=True)
    return table.to_csv(index=False, lineterminator="\n")
