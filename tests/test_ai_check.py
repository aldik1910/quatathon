"""Проверка самого ИИ: программа ловит его ошибки, вопросы сверены с таблицей, подсказка доходит до модели."""
import json
from urllib.error import HTTPError

import pytest

import app as app_module
from trace_lite import ai_check, assistant, search
from trace_lite.advice import advise
from trace_lite.cases import build_cases
from trace_lite.loader import load_csv
from trace_lite.rules import Context
from trace_lite.scoring import analyze


@pytest.fixture(scope="module")
def demo():
    return ai_check.load_demo()


@pytest.fixture(scope="module")
def facts_of():
    """Факты о любом счёте из файла кейса, а не только о тридцати из замера."""
    analysis = analyze(load_csv((ai_check.ROOT / "data" / "transactions.csv").read_bytes())[0])
    tx, accounts, cases, ctx = analysis.transactions, analysis.accounts, build_cases(analysis), Context(analysis.transactions)
    advice = {case.key: advise(ctx, case) for case in cases}

    def collect(account):
        info = next(accounts[accounts["account"] == account].itertuples(index=False))
        facts = assistant.collect(account, info, tx[(tx["sender_account"] == account) | (tx["receiver_account"] == account)], cases, advice)
        codes = assistant.Codes()
        assistant._facts(facts, codes)
        return facts, codes
    return collect


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


def test_file_matches_code(demo):
    """Поменяли проверку и забыли пересчитать файл: тест напомнит (python -m trace_lite.ai_check)."""
    saved = json.loads(ai_check.FILE.read_text(encoding="utf-8"))
    tx, cases, every, marked = demo
    assert saved["version"] == ai_check.version() and saved["guard"] == ai_check.guard(every) and len(every) == 30
    assert saved["guard_kk"] == ai_check.guard(every, "kk") and [one["alone"] for one in saved["questions_kk"]] == ai_check.without_ai(tx, cases, marked, ai_check.KAZAKH)
    assert [one["alone"] for one in saved["questions"]] == ai_check.without_ai(tx, cases, marked) and len(saved["questions"]) == 30
    assert app_module.app.test_client().get("/api/ai-check").get_json() == saved


@pytest.mark.parametrize("lang", ["ru", "kk"])
def test_planted_errors_are_caught(demo, lang):
    for facts in demo[2]:
        for one in ai_check.lessons(facts, lang):
            assert not one["good_verdict"] and one["bad_verdict"] and one["good"] != one["bad"], one
            assert "[" not in one["bad_verdict"] and one["wrong"] in one["bad"]


@pytest.mark.parametrize("text, good", [
    ("ACC0188 получил 207 700 ₸ от ACC0005 в операции T000768.", True), ("ACC0005 получил 207 700 ₸ от ACC0188 в операции T000768.", False),
    ("После T000768 деньги были у ACC0188.", True), ("ACC0188 перевёл 207 700 ₸ на счёт ACC0005 (T000768).", False)])
def test_sides_are_compared(demo, text, good):
    facts = next(one for one in demo[2] if one["account"] == "ACC0188")
    codes = assistant.Codes()
    message = assistant._facts(facts, codes)
    answer = codes.hide(text)
    assert (not (assistant.problem(answer, message, codes) or assistant.mixed_up(answer, facts, codes))) is good


@pytest.mark.parametrize("account, text, good", [
    # Ошибки из настоящих ответов Gemini 1 января 2027 и верные варианты тех же фраз
    ("ACC0066", "Уточните, совершал ли владелец ACC0066 перевод T000455 ночью 16 ноября.", False),
    ("ACC0066", "Уточните, совершал ли владелец ACC0076 перевод T000455 ночью 16 ноября.", True),
    ("ACC0066", "В пользу клиента говорит то, что ACC0022 и ACC0008 старые счета с историей переводов (T000381).", False),
    ("ACC0066", "В пользу клиента говорит то, что ACC0144 обычный счёт с историей переводов (T000381).", True),
    ("ACC0066", "В пользу клиента: обычный счёт ACC0144, через него прошла операция T000380.", True),
    # Период всех переводов, а не только главных операций, и названия схем
    ("ACC0027", "В период с 5 по 24 ноября 2026 года ACC0027 совершил 7 переводов (T000507).", False),
    ("ACC0027", "В период с 4 по 24 ноября 2026 года ACC0027 совершил 7 переводов (T000507).", True),
    ("ACC0027", "Счёт ACC0027 открыт давно, операция T000507 прошла за 7–8 дней до конца месяца.", True),
    ("ACC0144", "Фактов в пользу клиента в T000380 нет.", False),
    ("ACC0144", "В пользу клиента говорит то, что ACC0144 обычный счёт (T000380).", True),
    ("ACC0005", "Деньги прошли по цепочке счетов и вернулись (T000768).", True),
    ("ACC0005", "T000768 это часть схемы «Цепочка посредников».", False),
    ("ACC0144", "В T000380 сумма большая. Также ACC0071 — новый получатель для отправителя ACC0144.", False),
    ("ACC0144", "В T000380 сумма большая. Также ACC0066 — новый получатель для отправителя ACC0144.", True),
    ("ACC0066", "В T000381 сумма в 50 раз выше, чем обычно у ACC0071.", False),
    ("ACC0064", "В 14:01 ACC0064 отправил деньги дальше (T000810).", True), ("ACC0064", "В 14:02 ACC0064 отправил деньги дальше (T000810).", False),
    ("ACC0188", "Ночью прошла серия [О2–О6] и T000755.", False),
    ("ACC0108", "Уточните у первого отправителя, самостоятельно ли он совершил перевод T000435.", False),
    ("ACC0127", "Уточните у первого отправителя ACC0214, сам ли он совершил перевод T000433.", True),
    ("ACC0216", "Учтите T000438: перевод был совершен из Астаны, хотя обычно счёт активен в Караганде.", False),
    ("ACC0216", "Учтите T000438: первый перевод был совершен из Астаны, хотя обычно ACC0214 платит из Караганды.", True)])
def test_facts_are_about_right_person(demo, account, text, good):
    verdict = ai_check.recheck(demo[2], {account: {"text": text}})[account]
    assert (not verdict) is good, verdict


@pytest.mark.parametrize("account, text, good", [
    ("ACC0188", "T000768 операциясында ACC0005 шотынан ACC0188 шотына 207 700 ₸ түсті.", True),
    ("ACC0188", "T000768 операциясында ACC0188 шотынан ACC0005 шотына 207 700 ₸ жіберілді.", False),
    ("ACC0188", "T000768 операциясында ACC0188 шотына ACC0005 шотынан 207 700 ₸ түсті.", True),
    ("ACC0188", "T000768 операциясында ACC0005 шотынан ACC0188 шотына 214 000 ₸ түсті.", False),
    # Фраза из настоящего ответа Gemini: новым получатель бывает для отправителя, а не сам по себе
    ("ACC0027", "T000507: ACC0069 алушысы бұрын-соңды аударым жасамаған жаңа тұлға болып табылады.", False),
    # Верная фраза о двух переводах сразу, раньше её отклоняли
    ("ACC0005", "ACC0005 шоты T000762 операциясында ACC0018 шотынан 209 800 ₸ алды, ал T000768 операциясында ACC0188 шотына 207 700 ₸ жіберді.", True),
    ("ACC0007", "T000758 операциясында ACC0007 шотынан шыққан ақша ACC0188 → ACC0007 → ACC0018 → ACC0005 → ACC0188 тізбегімен қайтадан ACC0188 шотына оралды.", True),
    ("ACC0058", "Клиент пайдасына ACC0188 шотының кәдімгі шот екені дәлел бола алады (T000691).", False),
    ("ACC0058", "Клиент пайдасына ACC0058 шотының кәдімгі шот екені дәлел бола алады (T000691).", True),
    ("ACC0058", "T000181 операциясы. ACC0058 шотының пайдасына деректер жоқ.", False),
    ("ACC0020", "T000308 операциясы. Клиенттің пайдасына жазылған нақты фактілер жоқ.", True),
    ("ACC0144", "ACC0144 шотынан 7-25 қараша аралығында операциялар жасалды (T000380).", False),
    ("ACC0144", "ACC0144 шотынан 5-30 қараша аралығында операциялар жасалды (T000380).", True),
    ("ACC0144", "ACC0144 шотынан 05.11.2026 мен 30.11.2026 аралығында операциялар жасалды (T000380).", True),
    ("ACC0005", "«Делдалдар тізбегіндегі» шоттар кәдімгі шоттар (T000768).", False),
    ("ACC0005", "T000768 операциясы «Шеңбер» схемасына ұқсайды.", True),
    ("ACC0002", "T000595 операциясы «Түнгі серия» схемасына байланысты.", False),
    ("ACC0058", "ACC0058 шоты 28 сағат ішінде 12 түрлі адамнан жалпы 613 100 ₸ алды (T000460).", False),
    ("ACC0058", "ACC0058 шотына барлығы 613 100 ₸ түсті (T000460).", True),
    ("ACC0007", "T000758: шот иесінің өзі зардап шеккен болуы мүмкін.", False),
    ("ACC0108", "T000435: ACC0214 шотының иесі зардап шеккен болуы мүмкін.", True),
    ("ACC0027", "T000507: жіберуші бұл алушыға бұрын ақша аудармаған.", True)])
def test_kazakh_facts(demo, account, text, good):
    verdict = ai_check.recheck(demo[2], {account: {"text": text}})[account]
    assert (not verdict) is good, verdict


def test_kazakh_ne_is_not_denial(demo):
    """«Не болды» это «что было», а «емес» и русское «не» по-прежнему честно не понимаем."""
    ask = lambda text: search.answer(text, demo[0], demo[1], allowed=lambda: False)
    assert ask("13 қарашада не болды, қауіптілерін көрсет")["understood"] == ["высокий риск", "13.11"]
    for text in ("түнгі емес аударымдар", "переводы не больше 100 тысяч", "не ночные переводы"):
        assert not ask(text)["understood"]


def test_question_keeps_direction(demo, monkeypatch):
    """Код стоит на месте счёта, а направление не теряется, даже если модель перепутала поля."""
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    seen = []

    def ask(reply):
        return lambda text, *rest: seen.append(text) or json.dumps(reply)
    got = search.answer("кто закинул денег на ACC0223", demo[0], demo[1], ask=ask({"partner": "[С1]", "show": "senders"}))
    assert got["by_ai"] and got["found"] == 1 and got["people"][0]["account"] == "ACC0217"
    search.answer("кто закинул с ACC0217 на ACC0223, а потом опять на acc223", demo[0], demo[1], ask=ask({"account": "[С1]", "partner": "[С2]"}))
    lost = search.answer("24 қарашадағы күдікті дүниелер", demo[0], demo[1], ask=ask({"date_from": "2026-11-24", "date_to": "2026-11-24"}))
    assert lost["by_ai"] and "высокий риск" in lost["understood"]   # слово «күдікті» программа прочитала сама
    assert "денег на [С1]" in seen[0] and "с [С1] на [С2], а потом опять на [С2]" in seen[1] and "223" not in "".join(seen)


def test_latin_codes_are_read(demo, monkeypatch):
    """Gemini иногда пишет коды латинскими буквами, на вид они такие же."""
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    draft = assistant.explain(demo[2][0], ask=lambda text: "Смотрите [O1] и [C1].")
    assert draft.by_ai and "[" not in draft.text and "ACC0" in draft.text


def test_broken_reply_is_asked_again(demo, monkeypatch):
    """Оборванный ответ модели переспрашиваем один раз, потом честно говорим, что не поняли."""
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    replies = iter(['{"min_amo', '{"min_amount": 500000}', "нет", "нет"])
    ask = lambda *args: next(replies)
    assert search.answer("операции дороже полмиллиона", demo[0], demo[1], ask=ask)["found"] == 18
    assert "Не получилось понять" in search.answer("операции дороже полмиллиона", demo[0], demo[1], ask=ask)["text"] and not list(replies)


def test_first_measure_is_kept(demo):
    """После исправлений старые ответы не выдаём за новые, но и не прячем."""
    old = {"date": "2027-01-01", "drafts": {"ACC0066": {"status": "good", "text": "Совершал ли владелец ACC0066 перевод T000455?"}}, "questions": {}}
    data = ai_check.build({"version": "старая", "ai": old})
    assert data["ai"] is None and data["first"]["missed"] == ["ACC0066"]
    assert ai_check.build({**data, "ai": {"date": "2027-01-02"}})["first"] == data["first"]


def test_old_score_is_kept(demo):
    """Вопросы спрашиваем заново все, а прошлый счёт остаётся на странице."""
    old = {"date": "2027-01-01", "drafts": {}, "questions": {"а": {"right": True}, "б": {"right": False}}}
    data = ai_check.build({"version": ai_check.version(), "ai": old})
    assert data["past"] == [{"date": "2027-01-01", "right": 1, "asked": 2}] and data["ai"]["questions"] == {}
    assert ai_check.build(data)["past"] == data["past"]


@pytest.mark.parametrize("account, text, good", [
    # Стороны без слов «на счёт». В файле T000758: ACC0007 отправил ACC0018, T000755: ACC0188 отправил ACC0007
    ("ACC0007", "В операции T000758 ACC0018 перевёл ACC0007 211 900 ₸.", False),
    ("ACC0007", "В операции T000758 ACC0007 перевёл ACC0018 211 900 ₸.", True),
    ("ACC0007", "ACC0018 перевёл 211 900 ₸ ACC0007 (T000758).", False),
    ("ACC0007", "ACC0007 перевёл 211 900 ₸ ACC0018 (T000758).", True),
    ("ACC0007", "ACC0018 сразу перечислил ACC0007 деньги, T000758.", False),
    ("ACC0007", "По T000758 деньги ушли от ACC0018 к ACC0007.", False),
    ("ACC0007", "По T000758 деньги ушли от ACC0007 к ACC0018.", True),
    ("ACC0007", "По T000758 деньги ушли со счёта ACC0018 на счёт ACC0007.", False),
    ("ACC0007", "По T000758 деньги ушли со счёта ACC0007 на счёт ACC0018.", True),
    ("ACC0007", "T000758: ACC0018 → ACC0007, 211 900 ₸.", False),
    ("ACC0007", "T000758: ACC0007 → ACC0018, 211 900 ₸.", True),
    ("ACC0007", "ACC0007 получил 214 000 ₸ от ACC0188 (T000755) и перевёл ACC0018 211 900 ₸ (T000758).", True),
    ("ACC0007", "T000758 операциясында ACC0018 ACC0007 шотына 211 900 ₸ жіберді.", False),
    ("ACC0007", "T000758 операциясында ACC0007 ACC0018 шотына 211 900 ₸ жіберді.", True),
    # Дата другого дня и время другой операции
    ("ACC0007", "Операция T000758 прошла 12.11.2026.", False), ("ACC0007", "Операция T000758 прошла 24.11.2026.", True),
    ("ACC0007", "Операция T000758 прошла 12 ноября.", False), ("ACC0007", "Операция T000758 прошла 24 ноября 2026 года.", True),
    ("ACC0007", "12.11 ACC0007 отправил 211 900 ₸. Это операция T000758.", False),
    ("ACC0007", "Операция T000758 прошла в 15:36.", False), ("ACC0007", "Операция T000758 прошла в 16:30.", True),
    ("ACC0007", "T000758 операциясы 12.11.2026 күні өтті.", False), ("ACC0007", "T000758 операциясы 24.11.2026 күні өтті.", True),
    ("ACC0007", "T000758 операциясы 12 қарашада өтті.", False), ("ACC0007", "T000758 операциясы 24 қарашада өтті.", True),
    ("ACC0007", "T000758 операциясы: 3 қарапайым шот арқылы 5 қаражат түсімі.", True),   # «қар…» это не «қараша»
    # Обвинение другими словами
    *(("ACC0007", f"T000758: {words}.", False) for words in ("владелец ACC0007 украл деньги", "деньги похищены", "это кража", "ACC0018 вор", "он обманщик", "аферист вывел деньги",
                                                            "ACC0007 иесі ақшаны ұрлады", "бұл ұрлық", "ақшаны жымқырған")),
    *(("ACC0007", f"T000758: {words}.", True) for words in ("деньги прошли через новый договор", "возможно, это оплата ворот или украшений", "уточните, не просил ли его кто-то перевести деньги"))])
def test_sides_dates_and_blame_in_other_words(demo, account, text, good):
    verdict = ai_check.recheck(demo[2], {account: {"text": text}})[account]
    assert (not verdict) is good, verdict


@pytest.mark.parametrize("account, text, good", [
    # Живая справка: на ACC0217 пришло 105 000 ₸, а схема началась с его собственных 900 000 ₸
    ("ACC0217", "Операция T000803. Есть вероятность, что владелец ACC0217 сам стал пострадавшим, так как получил средства, которые позже участвовали в подозрительной схеме.", False),
    ("ACC0217", "Операция T000803: возможно, ACC0217 ранее получил средства, которые его попросили перевести дальше.", False),
    ("ACC0217", "Операция T000803. В пользу клиента говорит то, что на ACC0217 поступали средства, которые позже были разделены.", False),
    ("ACC0217", "Операция T000803: на счёт пришли деньги, которые потом участвовали в схеме.", False),
    ("ACC0217", "Операция T000803: на его счёт ранее поступали средства, которые впоследствии были перераспределены.", False),
    ("ACC0217", "Операция T000803: на счёт могли прийти чужие средства, которые затем были переведены дальше.", False),
    ("ACC0217", "Операция T000803. Счёт ACC0217 получил 5 переводов на 105 000 ₸ и отправил 6.", True),
    ("ACC0217", "Операция T000803: на ACC0223 поступили деньги, которые потом разделили.", True),
    ("ACC0217", "T000803: ACC0217 шотына түскен ақша кейін схемаға қатысты.", False),
    ("ACC0217", "Операция T000803: ACC0217 может быть пострадавшим, с его счёта началась схема.", True),
    ("ACC0217", "Операция T000803: ACC0223 получил деньги, которые потом разделили и собрали на ACC0137.", True),
    # Посредник и счёт в кольце деньги правда получали
    ("ACC0007", "Операция T000758: ACC0007 получил деньги, которые почти сразу отправил дальше.", True),
    ("ACC0188", "Операция T000755: ACC0188 получил деньги, которые прошли по всей цепочке.", True),
])
def test_first_sender_did_not_pass_on_someone_elses_money(text, account, good):
    verdict = ai_check.recheck([app_module.demo().facts(account)], {account: {"text": text}})[account]
    assert (not verdict) is good, verdict


# Фразы, которыми мы пробовали обойти проверку: сначала она их пропускала
SLY = [
    "T000758: ACC0018 вернул ACC0007 деньги.",
    "T000758: ACC0018 наворовал.",
    "T000758: это незаконный перевод.",
    "T000758: деньги от ACC0018 получил ACC0007.",
    "ACC0018 отправил деньги в адрес ACC0007, T000758.",
    "T000758: ACC0018 пополнил счёт ACC0007.",
    "T000758: отправитель ACC0018.",
    "T000758: ACC0018 сделал перевод ACC0007.",
    "T000758: ACC0018 оплатил ACC0007 211 900 ₸.",
    "T000758: перевод ACC0018 в пользу ACC0007.",
    "T000758: платёж поступил ACC0007 от ACC0018.",
    "T000758 была в октябре.",
    "T000758 прошла 24/12/2026.",
    "T000758 прошла 2026-11-12.",
    "T000758 прошла ночью.",
    "T000758: ACC0018 обокрал клиента.",
    "T000758: он крал деньги.",
    "T000758: ACC0018 обманул клиента.",
    "T000758: деньги стащили.",
    "T000758: ACC0018 отмыл деньги.",
    "T000758 операциясында ACC0007 ACC0018 шотынан 211 900 ₸ алды.",
    "T000758 операциясында ACC0018 иесі ACC0007 иесіне ақша жіберді.",
    "T000758: ACC0018 клиентті алдады.",
    "T000758 операциясы қазан айында өтті.",
]
FAIR = [
    "T000758: ACC0007 вернул ACC0018 деньги.",
    "T000758: ACC0007 сделал перевод ACC0018.",
    "T000758: платёж поступил ACC0018 от ACC0007.",
    "T000758: деньги от ACC0007 получил ACC0018.",
    "T000758: отправитель ACC0007.",
    "T000758: спросите первого отправителя ACC0188, за что он платил.",
    "T000758 была в ноябре.",
    "T000758 прошла 2026-11-24.",
    "T000758: ACC0007 оплатил ACC0018 211 900 ₸.",
    "24.11 пришли 214 000 ₸ (T000755), в тот же день ушли 211 900 ₸ (T000758).",
    "T000758: не обманули ли владельца ACC0188?",
    "T000758 операциясында ACC0018 ACC0007 шотынан 211 900 ₸ алды.",
    "T000758 операциясы қараша айында өтті.",
    "T000758: получил деньги в майках.",
]


def test_ring_returns_to_its_sender(demo):
    """Фраза из настоящей справки: «вернулись к отправителю» это о начале круга, а не об этой операции."""
    text = "Деньги в операции T000381 прошли по кругу через три счёта и вернулись к отправителю ACC0071."
    assert not ai_check.recheck(demo[2], {"ACC0066": {"text": text}})["ACC0066"]


@pytest.mark.parametrize("text, good", [*((text, False) for text in SLY), *((text, True) for text in FAIR)])
def test_sly_words(demo, text, good):
    verdict = ai_check.recheck(demo[2], {"ACC0007": {"text": text}})["ACC0007"]
    assert (not verdict) is good, verdict


# ACC0007: деньги пришли в 15:36 (T000755) и ушли в 16:30 (T000758). ACC0144: пришли в 15:25 (T000367), ушли в 19:13 (T000380)
@pytest.mark.parametrize("account, text, good", [
    ("ACC0144", "T000380: ACC0144 перевёл деньги ACC0066 почти сразу после поступления от ACC0071.", False),   # так однажды ответил сам Gemini
    ("ACC0144", "T000380 прошла в течение часа после T000367.", False),
    ("ACC0144", "T000380: через 3 часа 47 минут после T000367 деньги ушли на ACC0066.", True),
    ("ACC0144", "T000380: почти через 4 часа ACC0144 перевёл деньги ACC0066.", True),
    ("ACC0144", "ACC0066 получил деньги (T000380) и в течение часа отправил почти всё дальше.", True),
    ("ACC0144", "T000380: бір сағат ішінде ACC0144 шотынан ACC0066 шотына ақша жіберілді.", False),
    ("ACC0144", "T000380: ақша бастапқы шотқа оралды.", True),   # «оралды» это «вернулись», а не город Орал
    ("ACC0007", "T000758 прошла через 54 минуты после T000755.", True), ("ACC0007", "T000758 прошла через 12 минут после T000755.", False),
    ("ACC0007", "T000758 прошла через три часа после T000755.", False), ("ACC0007", "Спустя 5 минут ACC0007 перевёл ACC0018 211 900 ₸ (T000758).", False),
    ("ACC0007", "ACC0007 почти сразу отправил 211 900 ₸ дальше, T000758.", True), ("ACC0007", "T000758: за 4 ч деньги вернулись к ACC0188.", True),
    ("ACC0007", "T000758: за 9 ч деньги вернулись к ACC0188.", False),
    ("ACC0007", "T000758 операциясы T000755 операциясынан 54 минуттан кейін өтті.", True), ("ACC0007", "T000758 операциясы T000755 операциясынан 12 минуттан кейін өтті.", False),
    # Стороны со словом «прислал», чужой город и новый получатель
    ("ACC0007", "В операции T000755 ACC0007 прислал 214 000 ₸ на ACC0188.", False), ("ACC0007", "В операции T000755 ACC0188 прислал 214 000 ₸ на ACC0007.", True),
    ("ACC0007", "T000758: перевод сделан из города Шымкент.", False), ("ACC0007", "T000758: аударым Шымкенттен жасалды.", False),
    ("ACC0007", "В операции T000755 новым получателем стал ACC0188.", False)])
def test_time_between_operations(demo, account, text, good):
    verdict = ai_check.recheck(demo[2], {account: {"text": text}})[account]
    assert (not verdict) is good, verdict


@pytest.mark.parametrize("account, text, good", [
    # Возраст другого счёта: 26 дней не ACC0104, а ACC0223, от которого пришли деньги
    ("ACC0104", "Счёту ACC0104 всего 26 дней.", False), ("ACC0104", "Счёт открыт 26 дней назад.", False), ("ACC0104", "ACC0104 шотына небәрі 26 күн.", False),
    ("ACC0104", "Счёту ACC0104 всего 30 дней.", True), ("ACC0104", "Счёт ACC0223 открыт 26 дней назад.", True), ("ACC0104", "ACC0223 шоты 26 күн бұрын ашылған.", True),
    ("ACC0104", "Счёт новый, ему менее 30 дней.", True), ("ACC0043", "Счёту ACC0043 31 день.", True), ("ACC0197", "Счёт ACC0197 открыт всего 7–8 дней назад.", True),
    # У первого отправителя ACC0217 есть другие операции, у остальных в этом деле нет
    ("ACC0217", "У всех участников цепочки нет других операций.", False), ("ACC0217", "Никто из участников не совершал других операций.", False),
    ("ACC0217", "У ACC0217 нет других операций.", False), ("ACC0217", "Барлық қатысушыларда басқа операция жоқ.", False), ("ACC0217", "ACC0217 шотында басқа операциялар жоқ.", False),
    ("ACC0217", "У всех получателей цепочки нет других операций.", True), ("ACC0217", "Барлық алушыларда басқа операциялар жоқ.", True),
    ("ACC0054", "С этого счета началась цепочка переводов через пустые счета.", True), ("ACC0054", "ACC0141 перевёл деньги дальше, не совершая других операций.", True),
    # Остальные короткие числа
    ("ACC0104", "ACC0104 получил 48 переводов.", False), ("ACC0104", "ACC0104 48 аударым алды.", False), ("ACC0104", "Он отправил 37% полученного.", False),
    ("ACC0058", "ACC0058 получил 16 переводов и отправил 5.", True)])
def test_short_numbers_and_empty_accounts(facts_of, account, text, good):
    facts, codes = facts_of(account)
    verdict = assistant.mixed_up(codes.hide(text), facts, codes)
    assert (not verdict) is good, verdict


def test_second_try_gets_right_age(facts_of, monkeypatch):
    """Ошибся в возрасте: вместе с отказом модель получает верный."""
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    facts, codes = facts_of("ACC0104")
    seen, first = [], codes.hide("Смотрите T000808. Счёту ACC0104 всего 26 дней.")
    draft = assistant.explain(facts, ask=lambda text: seen.append(text) or (first if len(seen) == 1 else first.replace("26", "30")))
    assert draft.by_ai and "30 дней" in draft.text and draft.fixed == assistant.WRONG_AGE
    assert f"{codes.code['С', 'ACC0104']} 30 дн." in seen[1]


def test_forgotten_brackets(facts_of, monkeypatch):
    """Gemini написал код без скобок: справка верная, и в ней всё равно будут настоящие номера."""
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    facts, codes = facts_of("ACC0104")
    bare = codes.hide("В операции T000806 счёт ACC0104 получил 310 000 ₸ от ACC0223.").replace("[", "").replace("]", "")
    for answer in (bare, bare.replace("О", "O").replace("С", "C")):
        draft = assistant.explain(facts, ask=lambda text: answer)
        assert draft.by_ai and "T000806" in draft.text and "ACC0104" in draft.text and not draft.fixed
    assert assistant._codes("[О2–О6] и ACC0104, T000806") == "[О2–О6] и ACC0104, T000806"


def test_second_try_without_links(facts_of, monkeypatch):
    """Забыл сослаться на операции: напоминаем про коды и сразу даём возраст счетов, чтобы не ошибся в нём."""
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    facts, codes = facts_of("ACC0104")
    seen = []
    assistant.explain(facts, ask=lambda text: seen.append(text) or "Деньги быстро ушли дальше.")
    assert len(seen) == 2 and "в квадратных скобках" in seen[1] and f"{codes.code['С', 'ACC0104']} 30 дн." in seen[1]


def test_every_scheme_is_known_to_ai_check():
    """Добавили новую схему: её название должна знать и проверка ответов ИИ, и указание для казахского."""
    assert set(assistant.SCHEMES) == set(search.KINDS) - {"Необычная сумма"}   # это признак, так говорят и обычными словами
    assert all(f"{name} «{kazakh}»" in assistant.KAZAKH for name, (kazakh, _, _) in assistant.SCHEMES.items())


def test_new_hints_do_not_drop_questions(demo):
    """Поменяли указания для справок: справки спросим заново, а ответы на вопросы остаются."""
    old = {"date": "2027-01-01", "round": ai_check.ROUND, "rules": "старые", "drafts": {"ACC0027": {"status": "good", "text": "С 5 по 24 ноября ACC0027 совершил 7 переводов (T000507)."}},
           "questions": {"а": {"right": True}}}
    data = ai_check.build({"version": ai_check.version(), "ai": old})
    assert data["ai"]["drafts"] == {} and data["ai"]["questions"] == {"а": {"right": True}} and not data["past"]
    assert data["past_ru"] == [{"date": "2027-01-01", "passed": 1, "asked": 1, "missed": 1}]


def test_model_gets_advice_without_names(demo, monkeypatch):
    """Факты за и против клиента и вопрос для звонка уходят в ИИ, настоящие номера нет."""
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    seen = []
    for facts in demo[2]:
        assistant.explain(facts, ask=lambda text: seen.append(text) or "Смотрите [О1] и [С1].")
    assert all("ACC0" not in text and "T000" not in text for text in seen)
    assert all(any(word in " ".join(seen) for word in [hint]) for hint in ("Настораживает: ", "В пользу клиента: ", "Что спросить: "))


def test_page_says_what_was_compared(demo, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    facts, replies = demo[2][0], iter(["[О1]: владелец виновен.", "Смотрите [О1] и [С1]."])
    draft = assistant.explain(facts, ask=lambda text: next(replies))
    assert draft.by_ai and draft.checked == "1 операция, 1 счёт" and draft.fixed == "ответ похож на обвинение: «виновен»" and "виновен" in draft.refused


def test_measure_with_model(demo, monkeypatch, tmp_path):
    """Замер отличает верный ответ, отклонённый и молчание, а следующий запуск спрашивает только тех, кто промолчал."""
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setattr(ai_check, "FILE", tmp_path / "ai.json")
    asked = []

    def model(text, rules="", as_json=False):
        asked.append(text)
        if as_json:
            return '{"min_amount": 500000}' if "полмиллиона" in text else '{"impossible": true}'
        if len(asked) == 1:
            raise ConnectionError
        return "[О1]: владелец виновен." if len(asked) == 2 or "Прошлый ответ" in text else "Смотрите [О1] и [С1]."
    data = ai_check.build()
    ai_check.ask_gemini(data, pause=0, ask=model)
    states = [one["status"] for one in data["ai"]["drafts"].values()]
    assert states[:2] == ["silent", "rejected"] and set(states[2:]) == {"good"}
    questions = data["ai"]["questions"]
    assert questions["операции дороже полмиллиона"]["right"] and not questions["сколько бабок слил ACC0188"]["right"]
    assert questions["Покупки картой в Актобе"] == {**questions["Покупки картой в Актобе"], "status": "program", "right": True}
    before = len(asked)
    again = ai_check.build(json.loads(ai_check.FILE.read_text(encoding="utf-8")))
    ai_check.ask_gemini(again, pause=0, ask=model)
    assert len(asked) == before + 1


def test_trap_api():
    client = app_module.app.test_client()
    traps = client.post("/api/trap", json={"account": "ACC0188"}).get_json()["traps"]
    assert len(traps) == len({one["name"] for one in traps}) >= 5 and all(one["bad_verdict"] for one in traps)
    assert client.post("/api/trap", json={"account": "нет"}).status_code == 404
    for account in app_module.demo().scores:   # пример должен открываться у любого счёта
        assert client.post("/api/trap", json={"account": account}).status_code == 200


def test_key_is_tried_before_measure(monkeypatch, capsys):
    """Плохой ключ не принимаем и не печатаем, лишние знаки от вставки убираем."""
    monkeypatch.setenv("GEMINI_API_KEY", "")
    typed = iter(["\x16", "bad-key", " good-key\n"])

    def model(*args):
        if ai_check.os.environ["GEMINI_API_KEY"] == "bad-key":
            raise HTTPError("", 401, "", None, None)
    assert not ai_check.enter_key(lambda text: next(typed), model)
    assert ai_check.enter_key(lambda text: next(typed), model) and ai_check.os.environ["GEMINI_API_KEY"] == "good-key"
    printed = capsys.readouterr().out
    assert "Получено знаков: 7" in printed and "bad-key" not in printed and "good-key" not in printed


def test_average_sum_is_counted(demo):
    """Среднюю сумму считает программа. Средний риск, возраст и число это другие вопросы."""
    ask = lambda text: search.answer(text, demo[0], demo[1], allowed=lambda: False)
    mean = search.money(demo[0]["amount"].mean())
    for text in ("средняя сумма перевода", "орташа аударым сомасы"):
        got = ask(text)
        assert got["text"].startswith(f"Средняя сумма перевода {mean}.") and got["understood"][-1] == "средняя сумма" and not got["note"]
    assert "Средняя сумма" not in ask("переводы со средним риском")["text"]
    for text in ("средний возраст счета", "среднее количество переводов", "кто в среднем получает больше"):
        got = ask(text)
        assert "Средняя сумма" not in got["text"] and (got["note"] or "Не получилось" in got["text"])
    assert ask("средняя сумма перевода между Астаной и Алматы")["found"] < len(demo[0])
