"""Блокчейн-модуль: второй CSV с криптопереводами и связи между счетами и кошельками.

Связь предполагаемая: на счёт пришли деньги, и вскоре похожая сумма появилась на кошельке. Доказать её может
только биржа, поэтому на риск-скор банковских операций модуль не влияет.
"""
import re
from bisect import bisect_left
from dataclasses import dataclass
from datetime import timedelta

import pandas as pd

from .cases import build_cases
from .graph import build_graph, describe, layout_flow, money_steps
from .loader import MAX_AMOUNT, MAX_NAME, DataError, parse_amounts, parse_dates, read_text_table
from .rules import minutes, money
from .scoring import analyze
from .trace import Tracer

LINK_WINDOW = timedelta(hours=3)   # тот же запас, что и у шага цепочки
LINK_SHARE = (0.90, 1.00)          # до 10% могут забрать комиссия и курс
LINK_MIN_AMOUNT = 50_000           # мелкие суммы слишком часто совпадают случайно
MAX_ROWS = 20_000
MAX_SHOWN = 30                     # столько связей и схем показываем
OUTSIDE = "внешний кошелёк"

NAMES = {
    "to": ["to_wallet", "to", "receiver_wallet", "receiver", "wallet", "кошелек", "кошелёк"],
    "from": ["from_wallet", "from", "sender_wallet", "sender"],
    "amount": ["amount_kzt", "amount", "sum", "value", "сумма"],
    "time": ["timestamp", "time", "datetime", "date", "время", "дата"],
    "id": ["transaction_id", "transfer_id", "tx_id", "tx_hash", "hash", "id"],
    "account": ["bank_account", "account", "счет", "счёт"],
    "currency": ["currency", "token", "валюта"],
    "sol": ["amount_sol", "sol"],   # монеты Solana: только показываем, считаем по тенге
}


@dataclass
class Link:
    account: str
    wallet: str
    bank_ids: list[str]    # деньги, которые пришли на счёт
    crypto_id: str         # перевод, который принёс похожую сумму на кошелёк
    text: str
    sure: bool             # счёт указан в самом файле


def load_crypto(content: bytes) -> tuple[pd.DataFrame, list[str]]:
    """Таблица в том же виде, что и банковская, чтобы искать в ней те же схемы."""
    raw, broken = read_text_table(content)
    columns = {}
    for field, names in NAMES.items():
        columns[field] = next((name for name in names if name in raw.columns), None)
    if not columns["to"] and {"sender_account", "receiver_account"} <= set(raw.columns):
        raise DataError("Вы выбрали банковский файл: в нём счета, а не кошельки. Для него есть кнопка «Загрузить CSV» "
                        "вверху справа. Сюда нужен другой файл, с переводами на криптокошельки.")
    needed = {"to": "to_wallet (кошелёк, куда пришли деньги)", "amount": "amount (сумма в тенге)",
              "time": "timestamp (дата и время)"}
    missing = [text for field, text in needed.items() if not columns[field]]
    if missing:
        raise DataError("В файле с криптопереводами не хватает колонок: " + ", ".join(missing) + ".")
    if len(raw) > MAX_ROWS:
        raise DataError(f"В файле больше {MAX_ROWS} криптопереводов. Разделите его на части.")

    def column(field, empty=""):
        return raw[columns[field]].fillna("").str.strip() if columns[field] else pd.Series(empty, index=raw.index, dtype=str)

    dates, has_zone = parse_dates(column("time"))
    df = pd.DataFrame({
        "transaction_id": column("id"), "timestamp": dates, "sender_account": column("from").replace("", OUTSIDE),
        "receiver_account": column("to"), "amount": parse_amounts(column("amount")), "channel": "crypto",
        "city": "не указан", "sender_account_age_days": float("nan"), "bank_account": column("account"),
        "sol": parse_amounts(column("sol"))})
    unnamed = df["transaction_id"].eq("")
    df.loc[unnamed, "transaction_id"] = [f"крипто-{i + 1}" for i in df.index[unnamed]]
    foreign = ~column("currency").str.upper().isin(["", "KZT", "ТЕНГЕ", "₸"])
    problems = {
        "нет кошелька получателя": df["receiver_account"].eq(""),
        "слишком длинный номер": df[["transaction_id", "sender_account", "receiver_account"]].apply(lambda c: c.str.len() > MAX_NAME).any(axis=1),
        "непонятная дата или нет времени": df["timestamp"].isna(),
        "непонятная или неположительная сумма": ~df["amount"].between(0, MAX_AMOUNT, inclusive="right"),
        "сумма не в тенге": foreign,
    }
    bad = pd.concat(problems, axis=1).any(axis=1)
    details = [f"{name}: {mask.sum()}" for name, mask in problems.items() if mask.any()]
    if broken:
        details.append(f"лишние поля в строке: {broken}")
    repeated = df["transaction_id"].duplicated() & ~bad
    df = df[~bad & ~repeated]
    if df.empty:
        raise DataError("В файле нет ни одного корректного криптоперевода." + (f" Причины: {'; '.join(details)}." if details else ""))
    warnings = []
    if details:
        warnings.append(f"Пропущено строк с ошибками: {bad.sum() + broken}. Причины: {'; '.join(details)}.")
    if repeated.any():
        warnings.append(f"Пропущено повторов номера перевода: {repeated.sum()}.")
    if has_zone:
        warnings.append("В датах указан часовой пояс. Мы его не учитываем и берём время как написано.")
    return df.sort_values("timestamp", kind="stable").reset_index(drop=True), warnings


def _coins(value: float) -> str:
    """Сколько это монет Solana, если такая колонка есть в файле."""
    return f" ({value:.2f} SOL)".replace(".", ",") if value > 0 else ""


def _passed_on(row, incoming: dict) -> bool:
    """Кошелёк переслал дальше то, что только что получил: это шаг внутри крипты, а не вход из банка."""
    return any(timedelta(0) <= row.timestamp - earlier.timestamp <= LINK_WINDOW and earlier.amount >= row.amount
               for earlier in incoming.get(row.sender_account, []))


def _left_in_bank(moves: list, sent: list, moment) -> bool:
    """Счёт уже переслал большую часть этих денег на другой счёт: на кошелёк они уйти не могли."""
    gone = sum(move.amount for move in sent if moves[0].timestamp <= move.timestamp <= moment)
    return gone > sum(move.amount for move in moves) / 2


def find_links(bank: pd.DataFrame, crypto: pd.DataFrame) -> tuple[list[Link], int]:
    """Связи счёта с кошельком и число случаев, где подошло сразу несколько счетов."""
    rows = list(bank.itertuples(index=False))
    times, accounts = [row.timestamp for row in rows], set(bank["sender_account"]) | set(bank["receiver_account"])
    sent = {}
    for move in rows:
        sent.setdefault(move.sender_account, []).append(move)
    incoming = {}
    for row in crypto.itertuples(index=False):
        incoming.setdefault(row.receiver_account, []).append(row)
    links, unclear = [], 0
    for row in crypto.itertuples(index=False):
        if row.bank_account in accounts:
            links.append(Link(row.bank_account, row.receiver_account, [], row.transaction_id,
                              f"Счёт {row.bank_account} указан в файле криптопереводов рядом с кошельком {row.receiver_account}.", True))
            continue
        if row.amount < LINK_MIN_AMOUNT or _passed_on(row, incoming):
            continue
        near = {}  # счёт и деньги, которые пришли на него незадолго до криптоперевода
        for move in rows[bisect_left(times, row.timestamp - LINK_WINDOW):bisect_left(times, row.timestamp)]:
            near.setdefault(move.receiver_account, []).append(move)
        found = []
        for account, moves in near.items():
            if _left_in_bank(moves, sent.get(account, []), row.timestamp):
                continue
            # сумма могла прийти одним переводом или частями
            for part in [[move] for move in reversed(moves)] + ([moves] if len(moves) > 1 else []):
                total = sum(move.amount for move in part)
                if LINK_SHARE[0] <= row.amount / total <= LINK_SHARE[1]:
                    found.append((account, part, total))
                    break
        if len(found) > 1:
            unclear += 1
        elif found:
            account, part, total = found[0]
            wait = minutes(row.timestamp - max(move.timestamp for move in part))
            links.append(Link(account, row.receiver_account, [move.transaction_id for move in part], row.transaction_id,
                              f"На счёт {account} пришло {money(total)}. Через {wait} мин на кошельке {row.receiver_account} "
                              f"появилась похожая сумма: {money(row.amount)}{_coins(row.sol)}.", False))
    return links, unclear


def _wallet_words(story: str) -> str:
    """Правила общие с банком, а в крипте вместо счетов кошельки."""
    ends = {"": "кошелёк", "а": "кошелька", "ов": "кошельков", "ом": "кошельком"}
    return re.sub(r"\bсч[её]т(а|ов|ом|)\b", lambda match: ends[match.group(1)], story)


def study(bank: pd.DataFrame, bank_accounts: pd.DataFrame, content: bytes) -> dict:
    """Всё для раздела «Крипта»: связи со счетами и схемы между кошельками, каждая со своим графом."""
    crypto, warnings = load_crypto(content)
    analysis = analyze(crypto.drop(columns=["bank_account", "sol"]))
    moves = analysis.transactions
    wallets = set(moves["sender_account"]) | set(moves["receiver_account"])
    everyone = pd.concat([bank_accounts, analysis.accounts]).drop_duplicates("account")
    only_wallets = wallets - set(bank_accounts["account"])
    bank_tracer, crypto_tracer = Tracer(bank), Tracer(moves)

    def picture(rows, guess=None):
        graph = build_graph(rows)
        data = {**describe(graph, layout_flow(graph), everyone), "steps": money_steps(rows)}
        for node in data["nodes"]:
            node["wallet"] = node["id"] in only_wallets
        for edge in data["edges"]:
            edge["guess"] = (edge["from"], edge["to"]) == guess
        return data

    links, unclear = find_links(bank, crypto)
    shown = []
    for link in links[:MAX_SHOWN]:
        before = {i for start in link.bank_ids for i in bank_tracer.trace(start).tx_ids} | set(link.bank_ids)
        after = crypto_tracer.onward(link.crypto_id)
        rows = moves[moves["transaction_id"].isin(after)].copy()
        # кошелёк биржи на графе заменяем счётом: это и есть предполагаемая связь
        rows.loc[rows["transaction_id"] == link.crypto_id, "sender_account"] = link.account
        rows = pd.concat([bank[bank["transaction_id"].isin(before)], rows])
        shown.append({"account": link.account, "wallet": link.wallet, "text": link.text, "sure": link.sure,
                      "graph": picture(rows, (link.account, link.wallet))})

    schemes = [case for case in build_cases(analysis) if case.scheme_index is not None]
    return {"count": len(moves), "wallets": len(wallets), "total": float(moves["amount"].sum()),
            # сумму в SOL показываем, только если она указана в каждой строке
            "total_sol": round(float(crypto["sol"].sum()), 2) if crypto["sol"].gt(0).all() else None, "warnings": warnings,
            "links": shown, "links_total": len(links), "unclear": unclear, "schemes_total": len(schemes),
            "schemes": [{"kind": case.kind, "risk": case.risk, "text": _wallet_words(case.story),
                         "graph": picture(moves[moves["transaction_id"].isin(case.tx_ids)])} for case in schemes[:MAX_SHOWN]]}
