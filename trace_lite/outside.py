"""Проверка на чужих данных: переводы и ответы к ним придумали не мы.

Три открытых набора с Hugging Face. Все переводы в них вымышленные, но схемы спрятали другие люди, и правила мы писали без них.
Сами файлы в репозиторий не кладём, они большие. Как повторить:
  1. скачайте с https://huggingface.co/datasets/<набор> папки fintech и credit_union (aletheon/aml-synthetic-transactions)
     и файлы transactions.csv, accounts.csv, labels.csv (sarimahsan101/pakistan-financial-mule-network);
  2. python -m trace_lite.outside ПАПКА_ALETHEON ПАПКА_PAKISTAN
Считает около трёх минут и печатает числа. В data/outside.json они лежат вместе с результатом прежних правил, страница «Проверка» показывает их.
"""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
import sys
import zlib
from pathlib import Path

import pandas as pd

from .loader import load_csv
from .scoring import analyze

FILE = Path(__file__).parent.parent / "data" / "outside.json"
DOLLAR, RUPEE = 520, 1.8   # примерный курс к тенге: пороги правил заданы в тенге
HIGH = 70


def aletheon(folder: Path) -> tuple[pd.DataFrame, pd.Series]:
    """Один перевод записан двумя строками, для каждого счёта своя. Собираем их в одну."""
    read = lambda name: pd.read_csv(folder / f"{name}.csv", dtype=str)
    rows = read("transactions").merge(read("transaction_labels")[["transaction_id", "is_illicit"]], on="transaction_id")
    opened = read("accounts").set_index("account_id")["open_date"]
    rows["bad"] = rows["is_illicit"] == "true"
    groups = rows.groupby("transfer_id", sort=False)
    one = groups.first()
    # У наличных второго счёта нет. Без своего имени все вносы выглядели бы одним отправителем
    other = one["counterparty_account_id"].fillna(one["counterparty_id"]).where(one["channel"] != "cash_deposit", "CASH-" + one["account_id"])
    out, when = one["direction"] == "debit", pd.to_datetime(one["timestamp"]).dt.tz_localize(None)
    sender = one["account_id"].where(out, other)
    table = pd.DataFrame({
        "transaction_id": one.index, "timestamp": when.dt.strftime("%Y-%m-%d %H:%M:%S"), "sender_account": sender, "receiver_account": other.where(out, one["account_id"]),
        "amount": (one["amount"].astype(float) * DOLLAR).round(2), "channel": one["channel"].map({"card": "card", "cash_withdrawal": "atm", "atm": "atm"}).fillna("mobile"),
        "city": "", "sender_account_age_days": (when - pd.to_datetime(sender.map(opened))).dt.days.clip(lower=0).astype("Int64")})
    return table.reset_index(drop=True), groups["bad"].any()


def pakistan(folder: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    rows, accounts = pd.read_csv(folder / "transactions.csv"), pd.read_csv(folder / "accounts.csv").set_index("account_id")
    day = (pd.to_datetime(rows["timestamp"]) - pd.Timestamp("2026-05-01")).dt.days
    table = pd.DataFrame({
        "transaction_id": rows["txn_id"], "timestamp": rows["timestamp"], "sender_account": rows["sender_id"], "receiver_account": rows["receiver_id"],
        "amount": (rows["amount"] * RUPEE).round(2), "channel": rows["channel"].map({"atm": "atm"}).fillna("mobile"), "city": "",
        "sender_account_age_days": (day - rows["sender_id"].map(accounts["opened_day"])).clip(lower=0).fillna(0).astype(int)})
    return table, pd.read_csv(folder / "labels.csv").set_index("account_id")


def scored(table: pd.DataFrame):
    data, _ = load_csv(table.to_csv(index=False).encode("utf-8"))
    return analyze(data)


def count(high: pd.Series, bad: pd.Series) -> dict:
    return {"flagged": int(high.sum()), "hits": int((high & bad).sum()), "bad": int(bad.sum())}


def main(first: Path, second: Path):
    for name in ("credit_union", "fintech"):
        table, bad = aletheon(first / name)
        result = scored(table).transactions.set_index("transaction_id")["risk_score"]
        print(name, len(table), count(result >= HIGH, bad.reindex(result.index)))
    table, labels = pakistan(second)
    risk = scored(table).accounts.set_index("account")["risk_score"]
    labels = labels.loc[labels.index.isin(risk.index)]
    # Каждую группу мошенников целиком относим к одной половине. Пороги смотрели только на половине 0
    alone = labels["cluster_id"].isin(["cl_normal", "cl_legit"])
    half = labels["cluster_id"].where(~alone, labels.index.to_series()).map(lambda name: zlib.crc32(name.encode()) % 2)
    for number in (0, 1):
        part = labels[half == number]
        print("pakistan", "половина", number, len(table), count(risk.loc[part.index] >= HIGH, part["is_mule"].astype(bool)))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
