"""ИИ-ассистент и крипта: что уходит модели, как проверяется ответ, какие связи находим."""
import io
import json
import threading
import time
from pathlib import Path
from urllib.error import HTTPError

import pytest

import app as app_module
from trace_lite import assistant
from trace_lite.crypto import find_links, load_crypto, study
from trace_lite.loader import DataError, load_csv

ROOT = Path(__file__).parent.parent
SAMPLE = (ROOT / "data/crypto_demo.csv").read_bytes()


@pytest.fixture(scope="module")
def work():
    return app_module.demo()


def facts_of(work, account):
    info = next(work.accounts[work.accounts["account"] == account].itertuples(index=False))
    return assistant.collect(account, info, work.account_rows(account), work.cases)


def test_draft_without_key_is_made_by_rules(work, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    for account in work.scores:
        draft = assistant.explain(facts_of(work, account), ask=lambda text: pytest.fail("без ключа модель не зовём"))
        assert not draft.by_ai and draft.note and draft.text.count("\n\n") == 2
        assert not assistant.ACCUSING.search(draft.text)


def test_model_gets_only_codes(work, monkeypatch):
    """Настоящие номера счетов и операций модели не передаём, а в ответе ставим обратно."""
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    seen = []

    def model(text):
        seen.append(text)
        return "Операция [О1] была со счётом [С1].\n\nРиск высокий.\n\nРешает аналитик."

    draft = assistant.explain(facts_of(work, "ACC0188"), ask=model)
    assert draft.by_ai and "ACC0188" in draft.text and "[" not in draft.text
    assert "ACC0" not in seen[0] and "T000" not in seen[0]


@pytest.mark.parametrize("answer", [
    "", "Смотрите [О99].", "Счёт [С1] без операций.", "В [О1] ушло 123 456 789 ₸.",
    "[О1]: владелец виновен.", "[О1]: счёт нужно заблокировать."])
def test_wrong_answer_is_replaced(work, monkeypatch, answer):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    draft = assistant.explain(facts_of(work, "ACC0188"), ask=lambda text: answer)
    assert not draft.by_ai and "не прошёл проверку" in draft.note


def test_draft_when_model_is_unavailable(work, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")

    def broken(text):
        raise ConnectionError

    draft = assistant.explain(facts_of(work, "ACC0188"), ask=broken)
    assert not draft.by_ai and "не отвечает" in draft.note


def reply(text, reason="STOP"):
    return {"candidates": [{"content": {"parts": [{"text": "мысли", "thought": True}, {"text": text}]}, "finishReason": reason}]}


def fake_gemini(monkeypatch, *answers):
    """Вместо Google отвечает заготовка: число означает код ошибки."""
    monkeypatch.setenv("GEMINI_API_KEY", " secret\n")
    queue, asked = list(answers), []

    def urlopen(request, timeout):
        asked.append(request)
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, int):
            raise HTTPError(request.full_url, answer, "ошибка", {}, None)
        return io.BytesIO(json.dumps(answer).encode())

    monkeypatch.setattr(assistant, "urlopen", urlopen)
    return asked


def test_gemini_request_and_second_model(work, monkeypatch):
    asked = fake_gemini(monkeypatch, 429, reply("Операция [О1] со счётом [С1]."))
    draft = assistant.explain(facts_of(work, "ACC0188"))
    assert draft.by_ai and "ACC0188" in draft.text and "мысли" not in draft.text
    assert [model in request.full_url for model, request in zip(assistant.MODELS, asked)] == [True, True]
    sent = asked[0].data.decode() + asked[0].full_url
    assert asked[0].get_header("X-goog-api-key") == "secret" and "secret" not in sent and "ACC0" not in sent


def test_slow_model_is_replaced(work, monkeypatch):
    """Первая модель думает слишком долго: справку пишет вторая."""
    asked = fake_gemini(monkeypatch, TimeoutError(), reply("Операция [О1] со счётом [С1]."))
    assert assistant.explain(facts_of(work, "ACC0188")).by_ai and len(asked) == 2


def test_second_model_does_not_wait_for_first(work, monkeypatch):
    """Первая модель молчит: через несколько секунд спрашиваем вторую и берём её ответ, не дожидаясь первой."""
    monkeypatch.setenv("GEMINI_API_KEY", "secret")
    monkeypatch.setattr(assistant, "SECOND_AFTER", 0.05)
    first_may_end = threading.Event()

    def urlopen(request, timeout):
        if assistant.MODELS[0] in request.full_url:
            first_may_end.wait(10)
        return io.BytesIO(json.dumps(reply("Операция [О1] со счётом [С1].")).encode())

    monkeypatch.setattr(assistant, "urlopen", urlopen)
    started = time.monotonic()
    assert assistant.explain(facts_of(work, "ACC0188")).by_ai and time.monotonic() - started < 5
    first_may_end.set()


def test_busy_gemini_is_asked_again(work, monkeypatch):
    """Обе модели отказали: через секунду спрашиваем ещё раз, а не сдаёмся."""
    monkeypatch.setattr(assistant, "PAUSE", 0.01)
    asked = fake_gemini(monkeypatch, 503, TimeoutError(), 503, reply("Операция [О1] со счётом [С1]."))
    assert assistant.explain(facts_of(work, "ACC0188")).by_ai and len(asked) == 4


def test_many_drafts_at_once(work, monkeypatch):
    """Пять справок сразу, а Gemini берёт только две: лишним отказывает, один запрос зависает. Все пять справок всё равно от ИИ."""
    monkeypatch.setenv("GEMINI_API_KEY", "secret")
    monkeypatch.setattr(assistant, "SECOND_AFTER", 0.1)
    monkeypatch.setattr(assistant, "PAUSE", 0.1)
    lock, busy, calls, free = threading.Lock(), [0], [0], threading.Event()

    def urlopen(request, timeout):
        with lock:
            calls[0] += 1
            first, full = calls[0] == 1, busy[0] >= 2
            busy[0] += not first and not full
        if first:
            free.wait(10)
            raise TimeoutError
        if full:
            raise HTTPError(request.full_url, 503, "занято", {}, None)
        time.sleep(0.05)
        with lock:
            busy[0] -= 1
        return io.BytesIO(json.dumps(reply("Операция [О1] со счётом [С1].")).encode())

    monkeypatch.setattr(assistant, "urlopen", urlopen)
    facts, drafts = facts_of(work, "ACC0188"), []
    threads = [threading.Thread(target=lambda: drafts.append(assistant.explain(facts))) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    free.set()
    assert [draft.by_ai for draft in drafts] == [True] * 5


def test_correction_shares_the_time(work, monkeypatch):
    """Первый ответ с ошибкой, а на просьбу исправить Gemini молчит: обе попытки вместе не дольше PATIENCE."""
    monkeypatch.setattr(assistant, "PATIENCE", 0.6)
    monkeypatch.setenv("GEMINI_API_KEY", "secret")
    free, calls = threading.Event(), []

    def urlopen(request, timeout):
        calls.append(request)
        if len(calls) > 1:
            free.wait(10)
        time.sleep(0.4)
        return io.BytesIO(json.dumps(reply("Операция [О1]: владелец мошенник.")).encode())

    monkeypatch.setattr(assistant, "urlopen", urlopen)
    started = time.monotonic()
    draft = assistant.explain(facts_of(work, "ACC0188"))
    spent = time.monotonic() - started
    free.set()
    assert not draft.by_ai and len(calls) == 2 and spent < 0.9


def test_gemini_silence_has_an_end(work, monkeypatch):
    """Молчат все: отдаём справку по правилам, а не ждём без конца."""
    for name, seconds in (("SECOND_AFTER", 0.02), ("PATIENCE", 0.2)):
        monkeypatch.setattr(assistant, name, seconds)
    monkeypatch.setenv("GEMINI_API_KEY", "secret")
    free = threading.Event()
    monkeypatch.setattr(assistant, "urlopen", lambda request, timeout: free.wait(10))
    started = time.monotonic()
    draft = assistant.explain(facts_of(work, "ACC0188"))
    free.set()
    assert not draft.by_ai and "не отвечает" in draft.note and time.monotonic() - started < 3


@pytest.mark.parametrize("answers, calls, note", [
    ([TimeoutError()] * 4, 4, "не отвечает"),
    ([403], 1, "не принял ключ"), ([429, 429], 2, "лимит"), ([reply("Операция [О1]", "MAX_TOKENS")], 1, "не отвечает"),
    ([{"promptFeedback": {"blockReason": "SAFETY"}}], 1, "не отвечает")])
def test_gemini_failure_gives_rules(work, monkeypatch, answers, calls, note):
    monkeypatch.setattr(assistant, "PAUSE", 0.01)
    asked = fake_gemini(monkeypatch, *answers)
    draft = assistant.explain(facts_of(work, "ACC0188"))
    assert not draft.by_ai and note in draft.note and len(asked) == calls


def test_crypto_sample_links(work):
    found = study(work.tx, work.accounts, SAMPLE)
    assert {(link["account"], link["wallet"]) for link in found["links"]} == {
        ("ACC0060", "W-1007"), ("ACC0137", "W-1023"), ("ACC0160", "W-1040")}
    assert {scheme["kind"] for scheme in found["schemes"]} == {"Цепочка посредников", "Кольцо"}
    for link in found["links"]:
        assert sum(edge["guess"] for edge in link["graph"]["edges"]) == 1


def test_crypto_sample_shows_solana(work):
    found = study(work.tx, work.accounts, SAMPLE)
    data, _ = load_crypto(SAMPLE)
    assert (data["amount"] / data["sol"]).sub(27_000).abs().lt(10).all()  # примерный курс, о нём написано на странице
    assert all("SOL" in link["text"] for link in found["links"])
    assert found["total_sol"] == pytest.approx(found["total"] / 27_000, abs=0.01)


def test_solana_column_is_optional(work):
    header = "timestamp,to_wallet,amount_kzt,amount_sol\n"
    found = study(work.tx, work.accounts, (header + "2026-11-15 16:08:20,W1,658900,\n").encode())
    assert len(found["links"]) == 1 and "SOL" not in found["links"][0]["text"] and found["total_sol"] is None


def test_crypto_does_not_change_bank_scores(work):
    before = work.tx["risk_score"].tolist(), work.accounts["risk_score"].tolist()
    study(work.tx, work.accounts, SAMPLE)
    assert before == (work.tx["risk_score"].tolist(), work.accounts["risk_score"].tolist())


def test_crypto_file_with_three_columns(work):
    """Хватает кошелька, суммы и времени, как в условии кейса."""
    data, _ = load_crypto("кошелёк;сумма;время\nW1;658 900;15.11.2026 16:08\n".encode())
    links, _ = find_links(work.tx, data)
    assert [(link.account, link.wallet) for link in links] == [("ACC0060", "W1")]


@pytest.mark.parametrize("content", [b"", b"a,b\n1,2", b"wallet,amount,timestamp\nW1,-5,2026-11-15 16:08",
                                     b"wallet,amount,timestamp,currency\nW1,1400,2026-11-15 16:08,USDT",
                                     b"\x89PNG\x00"])
def test_bad_crypto_file_gives_message(content):
    with pytest.raises(DataError):
        load_crypto(content)


def test_bonus_requests(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    client = app_module.app.test_client()
    assert client.post("/api/explain", json={"account": "ACC0060"}).get_json()["by_ai"] is False
    assert client.post("/api/explain", json={"account": "нет"}).status_code == 404
    assert client.post("/api/explain", json=[1]).status_code == 400
    assert len(client.post("/api/crypto").get_json()["links"]) == 3
    bad = client.post("/api/crypto", data={"crypto": (io.BytesIO(b"a,b\n1,2"), "x.csv")})
    assert bad.status_code == 400 and "не хватает колонок" in bad.get_json()["error"]


def test_mixed_up_files_say_where_to_go():
    client = app_module.app.test_client()
    bank = (app_module.ROOT / "data" / "transactions.csv").read_bytes()
    answer = client.post("/api/crypto", data={"crypto": (io.BytesIO(bank), "bank.csv")})
    assert answer.status_code == 400 and "банковский файл" in answer.get_json()["error"]
    example = client.get("/api/crypto-example.csv").data
    with pytest.raises(DataError, match="ссылка «Открыть «Крипту»»"):
        load_csv(example)
    assert len(client.post("/api/crypto", data={"crypto": (io.BytesIO(example), "c.csv")}).get_json()["links"]) == 3


@pytest.mark.parametrize("answer, good", [
    ("[О1]: отправитель является новым контрагентом.", False), ("[О1]: новый отправитель [С1].", False),
    ("[О1]: отправитель [С2] перевёл деньги, получатель новый.", True),
    ("[О1]: отправитель новому получателю раньше не платил.", True)])
def test_mixed_up_sides_are_rejected(work, monkeypatch, answer, good):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    assert assistant.explain(facts_of(work, "ACC0007"), ask=lambda text: answer).by_ai is good


def test_quick_draft_comes_before_ai(monkeypatch):
    """Пока ИИ думает, страница уже показывает черновик по правилам. Без ключа ждать нечего."""
    asked = fake_gemini(monkeypatch, reply("Операция [О1] со счётом [С1]."))
    client = app_module.app.test_client()
    body = {"account": "ACC0144"}
    quick = client.post("/api/explain", json={**body, "quick": True}).get_json()
    assert quick["waiting"] and not quick["by_ai"] and "ACC0144" in quick["text"] and not asked
    assert client.post("/api/explain", json=body).get_json()["by_ai"] and len(asked) == 1
    monkeypatch.delenv("GEMINI_API_KEY")
    assert "waiting" not in client.post("/api/explain", json={"account": "ACC0060", "quick": True}).get_json()


def test_short_day_compares_the_same_files():
    """Времени только на 10 проверок: у обоих способов одинаковое число проверок, схем и денег."""
    from trace_lite.quality import short_day
    day = short_day(worlds=3)
    for way in (day["cases"], day["biggest"]):
        assert way["checks"] == 30 and 0 <= way["right"] <= 30
        assert way["schemes"] <= day["schemes"] and way["money"] <= day["money"]
    assert day["cases"]["money"] > day["biggest"]["money"] and day["cases"]["right"] > day["biggest"]["right"]
