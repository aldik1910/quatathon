"""Сверка с файлом ответов: в нём банк или жюри уже отметили, какие операции подозрительные.

Ответы только сравниваем. Ни баллы, ни пороги от них не меняются, иначе проверка была бы нечестной.
"""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
import pandas as pd

from .loader import DataError, read_text_table

IDS = ("transaction_id", "tx_id", "txn_id", "id", "операция")
ANSWERS = ("label", "is_suspicious", "suspicious", "is_fraud", "fraud", "is_illicit", "is_laundering", "target", "class", "y", "answer", "ответ", "подозрительно")
SCORES = ("risk_score", "score", "риск")
YES = {"1", "1.0", "true", "yes", "да", "y", "fraud", "suspicious", "illicit", "high", "высокий", "подозрительно"}
NO = {"0", "0.0", "false", "no", "нет", "n", "", "normal", "legit", "licit", "low", "medium", "низкий", "средний", "обычный"}
HIGH = 70
LIMITS = (40, 50, 60, 70, 75, 80)   # что было бы при другой границе высокого риска
SHOWN = 30


def read_answers(content: bytes) -> tuple[pd.Series, str]:
    """{номер операции: подозрительна ли} и как мы поняли файл."""
    raw, _ = read_text_table(content)
    ids = next((name for name in IDS if name in raw.columns), None)
    if not ids:
        raise DataError("В файле ответов нет колонки transaction_id с номерами операций.")
    values = raw.assign(**{ids: raw[ids].str.strip()}).drop_duplicates(ids, keep="last").set_index(ids)
    column = next((name for name in ANSWERS if name in values.columns), None)
    if column:
        text = values[column].str.strip().str.lower()
        unknown = sorted(set(text) - YES - NO)
        if unknown:
            raise DataError(f"В колонке {column} непонятный ответ: {unknown[0][:40]}. Пишите 1, если операция подозрительная, и 0, если обычная.")
        return text.isin(YES), f"Ответы взяли из колонки {column}."
    column = next((name for name in SCORES if name in values.columns), None)
    if column:
        scores = pd.to_numeric(values[column], errors="coerce")
        if scores.isna().any():
            raise DataError(f"В колонке {column} должны быть числа от 0 до 100.")
        return scores >= HIGH, f"Подозрительными посчитали операции, у которых в колонке {column} 70 и больше."
    if len(values.columns):
        raise DataError("Не нашли колонку с ответами. Назовите её label и пишите 1, если операция подозрительная, и 0, если обычная.")
    return pd.Series(True, index=values.index), "В файле только номера, поэтому все эти операции посчитали подозрительными, а остальные обычными."


def _measure(scores: pd.Series, answers: pd.Series, limit: int) -> dict:
    flagged = scores >= limit
    hits = int((flagged & answers).sum())
    return {"limit": limit, "flagged": int(flagged.sum()), "hits": hits, "missed": int(answers.sum()) - hits, "false": int(flagged.sum()) - hits}


def compare(tx: pd.DataFrame, content: bytes) -> dict:
    answers, how = read_answers(content)
    table = tx.set_index("transaction_id")
    common = table.index.intersection(answers.index)
    if not len(common):
        raise DataError("Ни один номер из файла ответов не совпал с операциями открытого файла. Проверьте, что это ответы к нему.")
    only_ids = how.startswith("В файле только номера")
    asked = table if only_ids else table.loc[common]
    truth = pd.Series(asked.index.isin(answers.index[answers]), index=asked.index)
    scores = asked["risk_score"]
    flagged = scores >= HIGH
    missed = asked[truth & ~flagged].sort_values("risk_score", ascending=False, kind="stable")
    false = asked[~truth & flagged].sort_values("risk_score", ascending=False, kind="stable")
    return {"how": how, "operations": len(asked), "suspicious": int(truth.sum()), "unknown": int(len(answers) - len(common)),
            "now": _measure(scores, truth, HIGH), "limits": [_measure(scores, truth, limit) for limit in LIMITS],
            "missed": missed.index[:SHOWN].tolist(), "false": false.index[:SHOWN].tolist()}
