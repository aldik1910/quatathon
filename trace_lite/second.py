"""Второе мнение: что правила могли пропустить.

Модель (лес случайных делений, Isolation Forest) ничего не знает о схемах. Она смотрит, какие операции проще всего отделить от остальных.
Показываем только операции ниже 70 баллов и словами говорим, что в них необычно. Баллы и results.csv модель не меняет.
"""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
import numpy as np
import pandas as pd

from .rules import NIGHT_END_HOUR, duration, money, times as multiple

TREES, SAMPLE, SEED = 100, 256, 1
SHOWN = 10
DAY = np.timedelta64(24, "h")
CALM_GAP = 30 * 24 * 3600   # прошлого перевода нет или он был давно
RARE = 0.97                 # признак редкий, если он выше, чем у 97% операций файла
QUICK = 3600


def features(df: pd.DataFrame) -> pd.DataFrame:
    """Восемь чисел про каждую операцию. Оценок и причин правил среди них нет, поэтому мнение независимое."""
    sent = df.groupby("sender_account")["amount"]
    gap = df.sort_values("timestamp", kind="stable").groupby("sender_account")["timestamp"].diff().dt.total_seconds().reindex(df.index)
    incoming = {account: (rows["timestamp"].to_numpy(), np.r_[0, rows["amount"].cumsum().to_numpy()])
                for account, rows in df.sort_values("timestamp", kind="stable").groupby("receiver_account")[["timestamp", "amount"]]}
    got = np.zeros(len(df))
    for place, (sender, time) in enumerate(zip(df["sender_account"], df["timestamp"].to_numpy())):
        if sender in incoming:
            times, total = incoming[sender]
            got[place] = total[np.searchsorted(times, time)] - total[np.searchsorted(times, time - DAY)]
    hour = df["timestamp"].dt.hour
    return pd.DataFrame({
        "amount": np.log(df["amount"].clip(lower=1)), "ratio": np.log((df["amount"] / sent.transform("median")).clip(lower=1e-6)),
        "sent": np.log1p(sent.transform("size")), "received": np.log1p(df.groupby("receiver_account")["amount"].transform("size")),
        "pair": df.groupby(["sender_account", "receiver_account"])["amount"].transform("size"),
        "gap": np.log(gap.fillna(CALM_GAP).clip(1, CALM_GAP)), "got": np.log1p(got), "hour": (hour - 14).abs().clip(upper=12),
    }).astype(float)


def _usual_depth(size: int) -> float:
    """Сколько делений в среднем нужно, чтобы отделить одну из size операций."""
    return 0.0 if size <= 1 else 2 * (np.log(size - 1) + 0.5772) - 2 * (size - 1) / size


def strangeness(table: np.ndarray) -> np.ndarray:
    """0–1: чем быстрее случайные деления отделяют операцию от остальных, тем она необычнее."""
    luck, depth = np.random.default_rng(SEED), np.zeros(len(table))
    sample = min(SAMPLE, len(table))
    deepest = int(np.ceil(np.log2(max(sample, 2))))
    for _ in range(TREES):
        stack = [(luck.choice(len(table), sample, replace=False), np.arange(len(table)), 0)]
        while stack:
            known, asked, level = stack.pop()
            if not len(asked):
                continue
            low, high = (table[known].min(0), table[known].max(0)) if len(known) else (np.zeros(table.shape[1]),) * 2
            possible = np.flatnonzero(high > low)
            if level >= deepest or len(known) <= 1 or not len(possible):
                depth[asked] += level + _usual_depth(len(known))
                continue
            column = luck.choice(possible)
            border = luck.uniform(low[column], high[column])
            left, here = table[known, column] < border, table[asked, column] < border
            stack += [(known[left], asked[here], level + 1), (known[~left], asked[~here], level + 1)]
    return 2 ** (-depth / TREES / max(_usual_depth(sample), 1))


def _words(row, line, ranks) -> list[str]:
    """Что в операции редкого, словами. Не больше трёх, сначала самое редкое."""
    times, came, gap = np.exp(line.ratio), np.expm1(line.got), np.exp(line.gap)
    options = [
        (ranks.ratio, times >= 3, f"Сумма в {multiple(times)} больше обычной для этого счёта"),
        (ranks.amount, ranks.amount >= RARE, "Одна из самых крупных сумм в файле"),
        (ranks.got, ranks.got >= RARE and came >= 1, f"За сутки до этого на счёт отправителя пришло {money(came)}"),
        (1 - ranks.gap, gap < QUICK, f"Прошлый перевод с этого счёта был всего {duration(row.timestamp - pd.Timedelta(seconds=gap), row.timestamp)} назад"),
        (ranks.pair, ranks.pair >= 0.9 and line.pair >= 3, f"Переводов между этими двумя счетами: {line.pair:.0f}, обычно меньше"),
        (ranks.hour, row.timestamp.hour < NIGHT_END_HOUR, f"Перевод сделан ночью, в {row.timestamp:%H:%M}"),
        (1 - ranks.received, np.expm1(line.received) <= 1.5, "Получателю больше никто не присылал денег"),
    ]
    found = [text for _, fits, text in sorted(options, key=lambda one: -one[0]) if fits]
    return found[:3] or ["Редкое сочетание времени, суммы и получателя"]


def second_look(df: pd.DataFrame, shown: int = SHOWN) -> list[dict]:
    """Самые необычные операции из тех, которые правила не сделали красными."""
    table = features(df)
    odd = pd.Series(strangeness(table.to_numpy()), index=df.index)
    best = odd[df["risk_score"] < 70].nlargest(shown).index
    ranks = table.rank(pct=True)
    return [{"id": row.transaction_id, "words": _words(row, line, rank)} for row, line, rank in
            zip(df.loc[best].itertuples(index=False), table.loc[best].itertuples(index=False), ranks.loc[best].itertuples(index=False))]
