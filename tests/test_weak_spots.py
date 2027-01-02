"""Слабые места признаков: чего они раньше не видели и что не должно стать красным."""
import pytest

import app
from trace_lite import duel
from trace_lite.cases import build_cases
from trace_lite.loader import REQUIRED, load_csv
from trace_lite.scoring import analyze


def risk(*rows, age=500):
    """rows: (номер, время, от кого, кому, сумма). У A, P0-P4 и F0-F4 есть обычное прошлое."""
    people = ["A", *(f"P{i}" for i in range(5)), *(f"F{i}" for i in range(5))]
    lines = [f"L{a}{d},2026-01-0{d} 12:00:00,{a},SHOP,9000,mobile,Актобе,500" for a in people for d in range(1, 7)]
    lines += [f"{i},2026-02-{when}:00,{a},{b},{amount},mobile,Актобе,{500 if a in people else age}" for i, when, a, b, amount in rows]
    result = analyze(load_csv("\n".join([",".join(REQUIRED), *lines]).encode())[0]).transactions
    return result.set_index("transaction_id")["risk_score"], result.set_index("transaction_id")["reasons"]


def gather(count, *out):
    return [(f"I{i}", f"01 1{i}:00", f"P{i}", "HUB", 50000) for i in range(count)] + list(out)


@pytest.mark.parametrize("count, age, caught", [(3, 7, True), (3, 400, False), (2, 7, False)])
def test_three_senders_are_enough_only_for_a_new_account(count, age, caught):
    score, _ = risk(*gather(count, ("OUT", "01 20:00", "HUB", "END", 50000 * count * .95)), age=age)
    assert (score["I0"] >= 70) == caught


def test_cash_out_in_parts():
    score, reasons = risk(*gather(5, ("O1", "01 20:00", "HUB", "E1", 120000), ("O2", "01 21:00", "HUB", "E2", 110000)), age=400)
    assert min(score[["I0", "I4", "O1", "O2"]]) >= 70 and "частями" in reasons["O1"][0]


def test_honest_collector_pays_old_friends():
    """Собрал с пятерых и заплатил двум знакомым с обычной историей: не сбор и вывод."""
    score, reasons = risk(*gather(5, ("O1", "01 20:00", "HUB", "F1", 120000), ("O2", "01 21:00", "HUB", "F2", 110000)), age=400)
    assert score["I0"] < 70


def test_split_through_empty_accounts_may_wait():
    rows = [("S", "01 10:00", "A", "HUB", 600000)]
    for i in range(3):
        rows += [(f"M{i}", f"01 1{i + 5}:00", "HUB", f"MID{i}", 195000), (f"C{i}", f"02 0{i + 7}:00", f"MID{i}", "END", 190000)]
    score, _ = risk(*rows)
    assert min(score[["S", "M0", "C0", "C2"]]) >= 70


def test_slow_ring_with_big_fee():
    score, reasons = risk(("R1", "01 10:00", "A", "F1", 300000), ("R2", "03 10:00", "F1", "F2", 225000),
                          ("R3", "05 10:00", "F2", "F3", 170000), ("R4", "06 10:00", "F3", "A", 130000))
    assert min(score[["R1", "R2", "R3", "R4"]]) >= 70 and "кругу" in " ".join(reasons["R3"])


def test_three_friends_lending_for_days_are_only_medium():
    score, reasons = risk(("R1", "01 10:00", "A", "F1", 90000), ("R2", "03 10:00", "F1", "F2", 80000), ("R3", "05 10:00", "F2", "A", 75000))
    assert all(40 <= score[i] < 70 for i in ("R1", "R2", "R3")) and "занимали" in " ".join(reasons["R3"])


def test_three_at_night_and_two_near_limit_are_only_medium():
    """Так поступают и честные люди, поэтому жёлтый, а не красный."""
    night, _ = risk(*[(f"N{i}", f"01 02:0{i}", "A", f"F{i}", 48000) for i in range(3)])
    assert all(40 <= night[f"N{i}"] < 70 for i in range(3))
    usual = [(f"U{d}", f"0{d} 09:00", "A", "SHOP", 20000) for d in range(1, 9)]  # обычные платежи крупнее: 99 000 ₸ не в 10 раз больше
    two, _ = risk(*usual, ("T1", "01 12:00", "A", "MASTER", 49500), ("T2", "01 15:00", "A", "MASTER", 49500))
    assert all(40 <= two[i] < 70 for i in ("T1", "T2"))


def test_big_amount_is_not_new_for_the_account():
    """Счёт уже платил почти столько же: перевод обычному человеку не красный."""
    before = ("OLD", "01 12:00", "A", "SHOP", 80000)
    score, _ = risk(before, ("NEW", "05 12:00", "A", "F1", 150000))
    assert score["NEW"] < 70
    score, reasons = risk(("NEW", "05 12:00", "A", "F1", 150000))
    assert 40 <= score["NEW"] < 70 and "за залог" in reasons["NEW"][0]
    score, _ = risk(("NEW", "05 12:00", "A", "NOBODY", 150000))
    assert score["NEW"] >= 70


def test_gathering_case_is_named_after_the_collector():
    """В списке дел «Сбор и вывод» аналитик видит счёт, где собрали деньги, а не случайного отправителя."""
    lines = [f"I{i},2026-02-01 1{i}:00:00,P{i},HUB,50000,mobile,Актобе,500" for i in range(5)]
    lines.append("OUT,2026-02-01 20:00:00,HUB,END,240000,mobile,Актобе,400")
    cases = build_cases(analyze(load_csv("\n".join([",".join(REQUIRED), *lines]).encode())[0]))
    assert [case.accounts[0] for case in cases if case.kind == "Сбор и вывод"] == ["HUB"]


def test_unusual_sum_needs_a_second_fact_or_a_bigger_growth():
    """В 7 раз выше обычной: днём жёлтый. Красный, если ночью на пустой счёт или получатель сразу всё переслал."""
    day, _ = risk(("X", "05 12:00", "A", "NOBODY", 63000))
    night, _ = risk(("X", "05 02:00", "A", "NOBODY", 63000))
    moved, reasons = risk(("X", "05 12:00", "A", "DROP", 63000), ("Y", "05 17:00", "DROP", "END", 60000))
    assert 40 <= day["X"] < 70 <= min(night["X"], moved["X"]) and "отправил дальше 95%" in reasons["X"][0]
    usual_person, _ = risk(("X", "05 12:00", "A", "F1", 110000))
    empty, _ = risk(("X", "05 12:00", "A", "NOBODY", 110000))
    assert usual_person["X"] < 70 <= empty["X"]


def test_money_sent_for_this_payment_is_not_a_theft():
    """Родители прислали на учёбу, человек оплатил: недавний приход объясняет крупную сумму."""
    score, reasons = risk(("IN", "04 12:00", "P1", "A", 200000), ("PAY", "05 12:00", "A", "F1", 190000))
    assert 40 <= score["PAY"] < 70 and "недавно пришли" in reasons["PAY"][0]
    score, _ = risk(("IN", "04 12:00", "P1", "A", 200000), ("PAY", "05 12:00", "A", "NOBODY", 190000))
    assert score["PAY"] >= 70
    score, _ = risk(("IN", "05 09:00", "P1", "A", 200000), ("PAY", "05 12:00", "A", "F1", 190000))
    assert score["PAY"] >= 70   # через 3 часа так передают и посредники


def test_relatives_pass_everything_but_mules_keep_a_fee():
    def path(second, third):
        return risk(("C1", "01 10:00", "A", "F1", 300000), ("C2", "01 11:30", "F1", "F2", second), ("C3", "01 13:00", "F2", "F3", third))[0][["C1", "C2", "C3"]]
    assert max(path(300000, 300000)) < 70 <= min(path(285000, 270000))


@pytest.mark.parametrize("rows, ids", [
    ([(f"N{i}", f"05 02:0{i}", "A", f"E{i}", 48000) for i in range(3)], ["N0", "N1", "N2"]),
    ([("T1", "05 12:00", "A", "MASTER", 49500), ("T2", "05 15:00", "A", "MASTER", 49500)], ["T1", "T2"]),
    ([(f"S{i}", f"0{i + 5} 12:00", "A", f"E{i}", 28000) for i in range(3)], ["S0", "S1", "S2"]),
    ([*gather(4), ("OUT", "02 20:00", "HUB", "END", 190000)], ["I0", "I3", "OUT"]),
])
def test_empty_account_is_the_second_fact(rows, ids):
    """Три ночью, два под порогом, раздача мелкими частями и четыре отправителя: хватает, если счета пустые."""
    score, _ = risk(*rows, age=400)
    assert min(score[ids]) >= 70


def test_student_pays_from_money_parents_keep_sending():
    help_ = [(f"H{i}", f"0{i + 1} 10:00", "P0", "A", 60000) for i in range(4)]
    score, reasons = risk(*help_, ("RENT", "20 12:00", "A", "F1", 200000))
    assert 40 <= score["RENT"] < 70 and "постоянно присылают" in " ".join(reasons["RENT"])
    score, _ = risk(*help_, ("RENT", "20 12:00", "A", "NEW", 200000))   # счёт без прошлого: помощь родителей не оправдание
    assert score["RENT"] >= 70
    score, reasons = risk(*help_[:2], ("RENT", "20 12:00", "A", "F1", 200000))   # присылали всего дважды
    assert 40 <= score["RENT"] < 70 and "постоянно" not in " ".join(reasons["RENT"])


def test_flatmates_send_the_same_sum():
    share = [(f"S{i}", f"10 1{i}:00", f"P{i}", "F1", 150000) for i in range(3)]
    score, reasons = risk(*share)
    assert all(40 <= score[f"S{i}"] < 70 for i in range(3)) and "складчину" in " ".join(reasons["S0"])
    score, _ = risk(*[(i, when, a, "NEW", amount) for i, when, a, _, amount in share])   # то же самое пустому счёту
    assert score["S0"] >= 70


@pytest.mark.parametrize("out", [[("OUT", "12 15:00", "F1", "NEW", 290000)], [("OUT", "10 15:00", "F1", "NEW", 150000), ("OU2", "10 16:00", "F1", "NE2", 140000)]])
def test_same_sums_cashed_out_to_an_empty_account_stay_red(out):
    """Обманутые люди тоже могут прислать одинаковые суммы. Если деньги ушли на пустой счёт, это не складчина."""
    score, _ = risk(*[(f"S{i}", f"10 1{i}:00", f"P{i}", "F1", 150000) for i in range(2)], *out)
    assert min(score[["S0", "S1", "OUT"]]) >= 70


@pytest.mark.parametrize("amount, calm", [(300000, True), (285000, False)])
def test_relatives_pass_the_whole_sum(amount, calm):
    """Передали целиком: семья. Каждый оставил себе часть: посредники."""
    score, reasons = risk(("C1", "10 10:00", "A", "F1", 300000), ("C2", "10 12:00", "F1", "F2", amount), ("C3", "10 14:00", "F2", "F3", amount * .95 if not calm else amount))
    assert (max(score[["C1", "C2", "C3"]]) < 70) == calm


def small_split(amount=60000, life=(), age=14):
    parts = [(f"M{i}", f"01 10:{30 + i}", "HUB", f"MID{i}", amount * 0.3) for i in range(3)]
    return risk(("S", "01 10:00", "A", "HUB", amount), *parts,
                *[(f"C{i}", f"01 11:0{i}", f"MID{i}", "END", amount * 0.27) for i in range(3)], *life, age=age)[0]


def test_small_split_through_empty_accounts():
    """Меньше 100 000 ₸, но посредники ничего больше не делали. Если у них или у того, кто делил, есть своя жизнь, это не схема."""
    assert min(small_split()[["S", "M0", "M2", "C0", "C2"]]) >= 70
    assert small_split(45000)["M0"] < 70
    for life in ([("L", "01 09:00", "B", "HUB", 7000)], [("L", "02 09:00", "MID1", "B", 3000)]):
        assert small_split(life=life)["M0"] < 70


def test_slow_chain_may_shrink_below_50_000():
    """Начали с 50 000 ₸, посредники берут долю и ждут 8 часов: следующие звенья меньше 50 000, но путь тот же."""
    score, _ = risk(("C1", "01 09:00", "A", "N1", 50000), ("C2", "01 17:00", "N1", "N2", 45000),
                    ("C3", "02 01:00", "N2", "N3", 40500), ("C4", "02 09:00", "N3", "N4", 36500))
    assert min(score[["C1", "C2", "C3", "C4"]]) >= 70


@pytest.mark.parametrize("plan", ["chain", "split", "ring"])
def test_duel_catches_small_sums(plan):
    """50 000 ₸ и обычные ползунки «Дуэли»: маленькая сумма не должна прятать схему."""
    arena = app.demo().arena
    assert all(duel.play(arena, plan, 50000, people, 30, 10)["verdict"] == "caught" for people in range(2, duel.PEOPLE[plan][1] + 1))


def test_split_is_seen_with_big_fee_and_long_waits():
    """Посредники только передали эти деньги: ни два дня ожидания, ни комиссия 30% схему не прячут."""
    rows = [("S", "01 10:00", "A", "HUB", 300000)]
    for i in range(3):
        rows += [(f"M{i}", f"03 09:0{i}", "HUB", f"MID{i}", 70000), (f"C{i}", f"05 08:0{i}", f"MID{i}", "END", 49000)]
    assert min(risk(*rows)[0][["S", "M0", "C0", "C2"]]) >= 70


@pytest.mark.parametrize("count, amount, seen", [(4, 12500, True), (12, 4200, True), (2, 25000, False), (4, 9000, False)])
def test_small_parts_to_empty_accounts_are_only_medium(count, amount, seen):
    """50 000 ₸ раздали по 12 500: каждая часть обычная, вместе в 5 раз больше обычного. Так дарят и подарки, поэтому жёлтый, а не красный."""
    score, reasons = risk(*[(f"D{i}", f"01 1{i // 4}:{i % 4 * 15:02}", "A", f"N{i}", amount) for i in range(count)])
    parts = score[[f"D{i}" for i in range(count)]]
    assert (parts >= 40).all() == seen and parts.max() < 70
    assert ("подарки" in " ".join(reasons["D0"])) == seen


@pytest.mark.parametrize("days, channel, seen", [(1, "mobile", True), (2, "mobile", False), (1, "card", False)])
def test_rare_payments_and_card_purchases_are_not_handing_out(days, channel, seen):
    """Мастерам платят раз в пару дней, а картой платят в магазине: вместе это не раздача, даже если счета в файле видны один раз."""
    lines = [f"L{d},2026-01-0{d} 12:00:00,A,SHOP,9000,mobile,Актобе,500" for d in range(1, 7)]
    lines += [f"D{i},2026-02-{1 + i * days:02} 10:00:00,A,N{i},16000,{channel},Актобе,500" for i in range(4)]
    score = analyze(load_csv("\n".join([",".join(REQUIRED), *lines]).encode())[0]).transactions.set_index("transaction_id")["risk_score"]
    assert (score[[f"D{i}" for i in range(4)]] >= 40).all() == seen


def test_duel_has_no_all_blind_maps():
    """Ни при какой сумме карта не должна быть сплошной слепой зоной, но выиграть всё ещё можно."""
    arena, slipped = app.demo().arena, 0
    for plan, (low, _) in duel.PEOPLE.items():
        for amount in duel.AMOUNTS:
            cells = [cell["verdict"] for line in duel.blind_spots(arena, plan, amount, low)["cells"] for cell in line]
            assert cells.count("slipped") <= len(cells) / 3, (plan, amount)
            slipped += cells.count("slipped")
    assert slipped


def test_duel_draw_when_rules_only_doubt():
    game = duel.play(app.demo().arena, "spread", 50000, 4, 30, 0)
    assert game["verdict"] == "partial" and game["caught"] == 0 and all(40 <= move["risk"] < 70 for move in game["moves"])


def test_big_sum_to_an_ordinary_person_is_yellow_and_still_a_case():
    """Машина, залог, возврат долга. Получатель живёт обычной жизнью, поэтому дело есть, но жёлтое и после красных."""
    people = ["A", "F1", "B"]
    lines = [f"L{a}{d},2026-01-0{d} 12:00:00,{a},SHOP,9000,mobile,Актобе,500" for a in people for d in range(1, 7)]
    lines += ["CAR,2026-02-05 12:00:00,A,F1,4500000,mobile,Актобе,500", "OUT,2026-02-06 12:00:00,B,NOBODY,300000,mobile,Актобе,500"]
    result = analyze(load_csv("\n".join([",".join(REQUIRED), *lines]).encode())[0])
    assert [(case.tx_ids, case.risk >= 70) for case in build_cases(result)] == [(["OUT"], True), (["CAR"], False)]


@pytest.mark.parametrize("more", [
    [("ON", "05 12:30", "F1", "F2", 145000)],                                          # за час ушли дальше
    [("ON", "07 12:00", "F1", "NOBODY", 90000)],                                        # за трое суток ушли на пустой счёт
    [("IN", "05 10:00", "P1", "A", 155000)],                                            # отправитель сам только что их получил
])
def test_second_fact_keeps_it_red(more):
    score, _ = risk(("X", "05 12:00", "A", "F1", 150000), *more)
    assert score["X"] >= 70
    assert risk(("X", "05 02:00", "A", "F1", 150000))[0]["X"] >= 70   # или ночь


def test_account_that_only_hands_out_this_money_is_not_ordinary():
    """Лазейка, которую нашёл «Робот»: делитель раздал полученное через неделю, и его переводы выглядели как своя жизнь."""
    score, _ = risk(("X", "01 12:00", "A", "HUB", 900000), *[(f"D{i}", f"09 1{i}:00", "HUB", f"F{i}", 180000) for i in range(5)])
    assert score["X"] >= 70


def gift(shop_channel="card", same=True):
    lines = [f"L{a}{d},2026-01-0{d} 12:00:00,{a},SHOP,9000,mobile,Актобе,500" for a in [*(f"P{i}" for i in range(8)), "HOST"] for d in range(1, 7)]
    lines += [f"G{i},2026-02-01 10:1{i}:00,P{i},HOST,{15000 if same else 11000 + 1000 * i},mobile,Актобе,500" for i in range(8)]
    lines.append(f"BUY,2026-02-01 18:00:00,HOST,NEWSHOP,112000,{shop_channel},Актобе,500")
    result = analyze(load_csv("\n".join([",".join(REQUIRED), *lines]).encode())[0]).transactions.set_index("transaction_id")
    return result["risk_score"][["G0", "G7", "BUY"]], result["reasons"]["BUY"]


def test_friends_buy_a_gift_in_a_new_shop():
    score, reasons = gift()
    assert score.between(40, 69).all() and "складчину" in " ".join(reasons)
    assert gift(same=False)[0].min() >= 70 and gift(shop_channel="mobile")[0].min() >= 70   # разные суммы или простой перевод: сбор и вывод


def test_tiny_chain_through_empty_accounts():
    """30 000 ₸ через счета, которые больше ничего не делали. Если у них есть своя жизнь, красным это не станет."""
    path = [("C1", "01 08:00", "A", "N1", 30000), ("C2", "01 08:30", "N1", "N2", 29100), ("C3", "01 09:00", "N2", "N3", 28200)]
    assert risk(*path)[0][["C1", "C2", "C3"]].min() >= 70
    friends = [(i, when, a.replace("N", "F"), b.replace("N", "F"), amount) for i, when, a, b, amount in path]
    assert risk(*friends)[0][["C1", "C2", "C3"]].max() < 70
