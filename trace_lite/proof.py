"""Доказательство для каждого признака: что пропадёт без него и почему выбран такой порог.

Запуск: python -m trace_lite.proof. Считает около минуты и пишет data/proof.json, страница «Признаки» показывает его.
Выключаем правила по одному и двигаем пороги на 20 придуманных файлах со схемами и 20 с честными похожими случаями.
"""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
import json
from pathlib import Path

from . import rules
from .advice import advise, look_back
from .cases import build_cases
from .loader import load_csv
from .quality import FRESH, HONEST, SCHEMES, cases_with_high_risk, make_world
from .rules import Context
from .scoring import analyze

ROOT = Path(__file__).parent.parent
FILE = ROOT / "data" / "proof.json"
SEEDS = range(FRESH, FRESH + 20)

# Почему столько баллов. Три ступени вместо случайных чисел: чем больше независимых фактов сошлось, тем выше
POINTS = [
    {"points": "80", "name": "Виден весь путь денег", "why": "Несколько переводов подтверждают друг друга: время, сумма и счета сходятся в одну схему. Случайно так совпадает редко."},
    {"points": "75", "name": "Странное поведение одного счёта", "why": "Фактов тоже несколько, но честное объяснение найти легче: взломанная карта и поездка родственника выглядят похоже."},
    {"points": "70", "name": "Одна операция", "why": "Есть только сравнение с прошлым счёта. Проверить стоит, но после целых схем, поэтому это нижняя граница высокого риска."},
    {"points": "5–65", "name": "Просто необычно", "why": "Ночь, новый счёт или крупная сумма бывают у всех. Сколько бы их ни сложилось, без сильного признака выше 65 не будет."},
    {"points": "до +15", "name": "Дополнительные признаки", "why": "К сильному признаку прибавляем пятую часть остальных баллов. Они меняют очередь внутри красных, но не делают операцию красной."},
]

# help: чем помогает аналитику. limit: почему порог такой. sweep: какой порог двигаем и как подписать его значения
ABOUT = {
    "Цепочка посредников": dict(points="40–80", own=False, rule="От 3 переводов подряд, каждый раз почти вся сумма уходит дальше. До 3 часов и от 70% суммы это 80 баллов, дальше баллы плавно падают до 40 при паузе в сутки.",
        help="Вместо нескольких обычных на вид строк аналитик видит один путь и конечного получателя, у которого деньги ещё можно искать.",
        limit="Обычный человек редко отправляет дальше почти всё за три часа. Дольше тоже бывает, поэтому баллы падают плавно: лишняя минута не прячет схему, а слабая связь не попадает в срочные.",
        sweep=("SLOW_CHAIN_WINDOW", "паузы до {} ч", [6, 12, 24])),
    "Кольцо": dict(points="80", own=True, rule="До 10 счетов, за 72 часа 85–105% суммы каждый раз идёт дальше и возвращается к отправителю.",
        help="Показывает, что настоящей оплаты не было: деньги вернулись к началу. Спрашивать нужно первого отправителя, а не последнего получателя.",
        limit="Трое суток захватывают выходные, когда переводы задерживают.",
        sweep=("RING_WINDOW", "за {} ч", [24, 72, 168])),
    "Разделили и собрали": dict(points="80", own=True, rule="Сумма от 100 000 ₸ разошлась по 2 и более счетам и снова сошлась на одном, каждый шаг до 3 часов.",
        help="Каждая часть меньше и не выделяется. Правило называет счёт, где деньги снова собрались, с него и начинают проверку.",
        limit="Шаг такой же, как у цепочки: это та же быстрая передача, только по нескольким веткам.",
        sweep=("SPLIT_WINDOW", "шаг до {} ч", [1, 3, 6])),
    "Сбор и вывод": dict(points="75", own=False, rule="Деньги пришли от 5 и более человек, и за 36 часов 70–105% ушло одним переводом. Если в магазин, баллов 50.",
        help="Находит сразу всех, кто прислал деньги: это возможные пострадавшие, которым нужно позвонить.",
        limit="Двое или трое часто скидываются на такси. Пять человек и быстрый вывод вместе бывают редко.",
        sweep=("FAN_IN_SENDERS", "от {} отправителей", [3, 5, 8])),
    "Ночная серия": dict(points="75", own=False, rule="С 0 до 6 часов за 30 минут деньги ушли 4 и более людям, всего от 50 000 ₸.",
        help="Подсказывает, что счётом мог управлять кто-то другой, пока владелец спал. Поэтому сам счёт красным не становится.",
        limit="Два или три ночных перевода бывают у многих. Меньше 50 000 ₸ похоже на друзей, которые делят счёт.",
        sweep=("NIGHT_RECEIVERS", "от {} получателей", [3, 4, 6])),
    "Дробление": dict(points="75", own=False, rule="За сутки 3 и более суммы на 0–5% ниже круглого порога одному получателю, и это не магазин.",
        help="Складывает части обратно: аналитик видит настоящую сумму, а не несколько мелких переводов.",
        limit="Одна сумма 99 000 ₸ ничего не значит, поэтому за неё баллов нет. Три за сутки одному человеку уже похожи на обход проверки.",
        sweep=("SAME_RECEIVER_PARTS", "от {} переводов", [2, 3, 5])),
    "Раздача": dict(points="75", own=True, rule="За 72 часа 4 и более новых человека получили по 20 000–100 000 ₸ или чуть ниже круглого порога, каждая сумма в 5 раз выше обычной. Если у всех получателей нет других операций, хватает 3 человек и суммы в 3 раза выше обычной, а части могут быть и крупнее, если ушли не одной пачкой, как зарплата.",
        help="Каждая часть небольшая и сама не попадёт в красный список. Правило собирает их в одно дело с общей суммой.",
        limit="Рост в 5 раз отделяет раздачу от обычных переводов друзьям. Пустые счета сами по себе второй факт, поэтому для них порог ниже. Так же может выглядеть честная оплата трём мастерам, у которых в файле нет других операций.",
        sweep=("SPREAD_RATIO", "выше обычной в {} раз", [3, 5, 8])),
    "Карта в двух городах": dict(points="75", own=True, rule="За время между оплатами нельзя доехать на машине или долететь самолётом, и одна из сумм в 2 раза больше обычной или соседней. Отмечаем крупную оплату, даже если она была первой.",
        help="Находит небольшие суммы, на которые другие правила не смотрят, и сразу даёт проверяемый факт: два города и время.",
        limit="Для машины берём 130 км/ч по прямой, для самолёта 900 км/ч и час на аэропорт. Второй факт нужен, потому что один город не может быть причиной высокого риска.",
        sweep=("TRAVEL_RATIO", "сумма больше в {} раза", [1.5, 2, 3])),
    "Необычная сумма": dict(points="70", own=False, rule="Сумма от 50 000 ₸ в 10 раз выше обычной для счёта, получатель новый и не магазин.",
        help="Ловит кражу одним переводом, у которой схемы ещё нет. Аналитик видит, во сколько раз сумма выше обычной.",
        limit="Рост в 5 раз бывает от покупки телефона или ремонта. При 10 честных случаев меньше. Это самый шумный признак: честный крупный перевод новому человеку выглядит так же, поэтому баллов у него меньше всех.",
        sweep=("UNUSUAL_RATIO", "выше обычной в {} раз", [5, 10, 20])),
}

REMOVED = [
    {"name": "Дробление на разных людей", "why": "В «Дуэли» не поймало ни одного варианта сверх «Раздачи». Объединили с ней: раздача теперь видит и суммы чуть ниже порога."},
    {"name": "Новый получатель", "why": "5 баллов ни разу не изменили уровень риска. Новый получатель остался условием внутри «Необычной суммы»."},
    {"name": "Дневная серия переводов", "why": "Срабатывала только на честных выплатах, например на зарплате: 48 операций в примере и ни одной подозрительной."},
    {"name": "Одна сумма чуть ниже порога", "why": "Цена 99 000 ₸ обычна для магазина. На уровень риска в примере не влияла. Серия таких сумм осталась."},
]


def without(name: str) -> tuple:
    """Медленная цепочка это продолжение обычной, поэтому выключаем их вместе."""
    return (name, "Медленная цепочка") if name == "Цепочка посредников" else (name,)


def demo_effect() -> dict:
    """{правило: сколько операций и дел в файле кейса держится на нём}. Считается быстро, тест сверяет с proof.json."""
    data, _ = load_csv((ROOT / "data" / "transactions.csv").read_bytes())
    full = analyze(data)
    kinds = [case.kind for case in build_cases(full)]
    result = {}
    for name in ABOUT:
        less = analyze(data, without=without(name)).transactions["risk_score"]
        result[name] = {"cases": kinds.count(name), "lost": int(((full.transactions["risk_score"] >= 70) & (less < 70)).sum())}
    return result


def measure(worlds: list, honest: list, without: tuple = ()) -> tuple[dict, int]:
    """Сколько случаев каждого вида нашли и сколько честных операций отметили зря."""
    found, wrong = dict.fromkeys(SCHEMES, 0), 0
    for data in worlds:
        scores = analyze(data.drop(columns="label"), without).transactions["risk_score"]
        for kind, (hits, _) in cases_with_high_risk(data, scores).items():
            found["Цепочка посредников" if kind == "Медленная цепочка" else kind] += hits
        wrong += int(((scores >= 70).to_numpy() & (data["label"] == "").to_numpy()).sum())
    for data in honest:
        wrong += int((analyze(data.drop(columns="label"), without).transactions["risk_score"] >= 70).sum())
    return found, wrong


def measure_advice(worlds: list, honest: list) -> dict:
    """Как часто отметка «Возможно, обычный перевод» стоит на честных делах и как часто ошибочно на схемах."""
    data, _ = load_csv((ROOT / "data" / "transactions.csv").read_bytes())
    analysis = analyze(data)
    result = {"demo": look_back(data, Context(data), build_cases(analysis))}
    for name, files in (("honest", honest), ("schemes", worlds)):
        marked = total = 0
        for data in files:
            kinds = dict(zip(data["transaction_id"], data["label"]))
            analysis = analyze(data.drop(columns="label"))
            ctx = Context(analysis.transactions)
            for case in build_cases(analysis):
                if any(kinds[i] for i in case.tx_ids):
                    marked, total = marked + advise(ctx, case)["calm"], total + 1
        result[name] = [marked, total]
    return result


def _with_threshold(name: str, value, action):
    """Временно меняем порог. Только для этого скрипта: сайт пороги не трогает."""
    before = getattr(rules, name)
    setattr(rules, name, rules.timedelta(hours=value) if isinstance(before, rules.timedelta) else value)
    try:
        return action()
    finally:
        setattr(rules, name, before)


def build() -> dict:
    worlds, honest = [make_world(seed) for seed in SEEDS], [make_world(seed, HONEST) for seed in SEEDS]
    demo = demo_effect()
    found, wrong = measure(worlds, honest)
    signs = []
    for name, about in ABOUT.items():
        less, less_wrong = measure(worlds, honest, without=without(name))
        threshold, text, values = about["sweep"]
        now = getattr(rules, threshold)
        now = now.total_seconds() / 3600 if isinstance(now, rules.timedelta) else now
        sweep = []
        for value in values:
            hits, false = (found, wrong) if value == now else _with_threshold(threshold, value, lambda: measure(worlds, honest))
            sweep.append({"text": text.format(str(value).replace(".", ",")), "found": hits[name], "false": false, "now": value == now})
        signs.append({"name": name, **{key: about[key] for key in ("points", "own", "rule", "help", "limit")}, "demo": demo[name],
                      "planted": (4 if name == "Цепочка посредников" else 2) * len(SEEDS), "found": found[name], "without": less[name], "false_added": wrong - less_wrong, "sweep": sweep})
    return {"points": POINTS, "signs": signs, "removed": REMOVED, "false": wrong, "advice": measure_advice(worlds, honest)}


if __name__ == "__main__":
    FILE.write_text(json.dumps(build(), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"Записано: {FILE}")
