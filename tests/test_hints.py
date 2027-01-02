"""Подсказки внутри «Дел»: почерк, совет по решениям аналитика и спор двух ИИ."""
import json
from dataclasses import replace

import pytest

import app as app_module
from trace_lite import assistant, debate
from trace_lite.style import Style, find_alike


@pytest.fixture
def client():
    return app_module.app.test_client()


CALM = "Операция-T000507"


def test_same_hand_in_case_file():
    alike = app_module.demo().alike
    chains = {f"Цепочка посредников-{name}" for name in ("T000552", "T000743", "T000619", "T000921")}
    assert set(alike) == chains | {"Сбор и вывод-T000659", "Сбор и вывод-T000274"}
    assert all(set(alike[key]["cases"]) == chains - {key} for key in chains)   # пятая цепочка сделана иначе
    assert alike["Сбор и вывод-T000659"]["words"].startswith("Деньги присылали 11 человек")


def test_shared_account_is_not_a_style():
    """Дела с общим счётом уже связывает группа."""
    work = app_module.demo()
    cases = [case for case in work.cases if case.key in work.alike and case.kind == "Сбор и вывод"]
    cases[0] = replace(cases[0], accounts=[*cases[0].accounts, cases[1].accounts[0]])
    assert find_alike(work.tx, cases) == {}


@pytest.mark.parametrize("change", [{"share": .07}, {"minutes": 60}, {"spread": .2}, {"age": 1}, {"kind": "Кольцо"}])
def test_one_difference_is_enough(change):
    one = Style("Цепочка посредников", .05, .01, 20, 0, 0)
    assert one.like(replace(one, share=.045, minutes=25)) and not one.like(replace(one, **change))


def test_hints_do_not_touch_risk(client):
    data = client.get("/api/file").json
    assert [case["risk"] for case in data["cases"]] == [case.risk for case in app_module.demo().cases]
    assert {case["key"] for case in data["cases"] if case["alike"]} == set(app_module.demo().alike)
    seen = {(one["kind"], one["plain"]): one for one in data["habits"]}
    usual = seen["Необычная сумма", True]
    assert usual["honest"] > 9 * usual["schemes"] > 0   # опускать советуем, но честно пишем, сколько было схем
    assert seen["Кольцо", True]["honest"] == 0          # а такие дела вниз не советуем


def sides(client, key=CALM):
    return client.post("/api/debate", json={"file": None, "case": key})


def test_debate_without_key_shows_facts(client, monkeypatch):
    monkeypatch.delenv(assistant.KEY, raising=False)
    monkeypatch.setattr(app_module, "prepared", lambda file: {})
    answer = sides(client).json
    assert not any(one["by_ai"] for one in answer["sides"]) and all(one["text"] and "правила" in one["note"] for one in answer["sides"])
    assert sides(client, "нет такого").status_code == 404


def ask_debate(monkeypatch, answer):
    monkeypatch.setenv(assistant.KEY, "проверка")
    work = app_module.demo()
    case = next(c for c in work.cases if c.key == CALM)
    return debate.debate(work.case_facts(case), work.advice[CALM], work.main_reasons(case), ask=answer)


def test_debate_checks_both_sides(monkeypatch):
    def answer(text, rules, until):
        assert "ACC" not in text and "T000" not in text   # номеров ИИ не видит
        return "Возможно, [С1] сделал подарок. Это перевод [О1]." if "за клиента" in rules else "Перевод [О1] сделал мошенник."
    against, client_side = ask_debate(monkeypatch, answer)
    assert client_side.by_ai and "T000507" in client_side.text and "1 операция" in client_side.checked
    assert not against.by_ai and "мошенник" not in against.text and "не прошёл проверку" in against.note


@pytest.mark.parametrize("client, text, good", [
    (True, "Это перевод [О1], он был оплатой услуг.", False), (True, "Возможно, перевод [О1] был оплатой услуг.", True),
    (False, "Перевод [О1] сделан под давлением.", False), (False, "У перевода [О1] новый получатель.", True),
    (False, "Перевод [О1] похож на схему «Необычная сумма».", False)])
def test_guess_is_not_a_fact(client, text, good):
    work = app_module.demo()
    facts, codes = work.case_facts(next(c for c in work.cases if c.key == CALM)), assistant.Codes()
    message = debate.message(facts, codes)
    assert (debate.wrong(text, message, facts, codes, "ru", client) == "") == good


@pytest.mark.parametrize("text", ["Возможно, [О1] аударымы сыйлық болған шығар.", "[О1] аударымы «Әдеттен тыс сома» деп аталатын схемаға жатады.", "[О1] аударымында «Әдеттен тыс сома» атты схема байқалады."])
def test_kazakh_answer_mistakes(text):
    work = app_module.demo()
    facts, codes = work.case_facts(next(c for c in work.cases if c.key == CALM)), assistant.Codes()
    assert debate.wrong(text, debate.message(facts, codes), facts, codes, "kk", False)


def test_ai_does_not_see_file_period():
    """Срок выгрузки ИИ принимал за возраст счёта, а «не переслал дальше» приписывал отправителю."""
    work = app_module.demo()
    codes = assistant.Codes()
    text = debate.message(work.case_facts(next(c for c in work.cases if c.key == CALM)), codes)
    assert "Все переводы счёта" not in text and "Отправил " not in text
    assert f"получатель {codes.code['С', 'ACC0069']} не переслал" in text


def test_debate_survives_silence(monkeypatch):
    def answer(text, rules, until):
        raise TimeoutError
    assert all(not one.by_ai and one.text for one in ask_debate(monkeypatch, answer))


def test_prepared_answers_are_still_true():
    """Правила изменились, а готовые ответы остались старыми: тест напомнит получить их заново."""
    if not debate.FILE.exists():
        pytest.skip("готовых ответов пока нет")
    work, saved = app_module.demo(), json.loads(debate.FILE.read_text(encoding="utf-8"))
    assert saved["file"] == work.id and debate.prepared("другой файл") == {}
    for lang, cases in saved["answers"].items():
        for key, both in cases.items():
            case = next(c for c in work.cases if c.key == key)
            facts, codes = work.case_facts(case), assistant.Codes()
            text = debate.message(facts, codes)
            assert len(both) == 2
            for client, one in enumerate(both):
                assert one["by_ai"] and not debate.wrong(codes.hide(one["text"]), text, facts, codes, lang, bool(client))
