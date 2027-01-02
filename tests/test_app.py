"""Проверяем ответы сервера без браузера."""
import io
import json
from pathlib import Path

import pytest

import app as app_module
from app import app
from trace_lite.cases import decision_text
from trace_lite.graph import MAX_NODES, build_graph, layout_account, layout_flow, neighborhood
from trace_lite.loader import REQUIRED, load_csv
from trace_lite.quality import FRESH, HONEST, make_world
from trace_lite.scoring import analyze

ROOT = Path(__file__).parent.parent
ONE = ",".join(REQUIRED) + "\nT1,2026-01-01 10:00:00,A,B,100,web,Актобе,"


@pytest.fixture(scope="module")
def client():
    return app.test_client()


@pytest.fixture(scope="module")
def demo(client):
    return client.get("/api/file").json


def test_page_and_its_files_open(client):
    html = client.get("/").text
    for name in ("style.css", "fonts.css", "theme.js", "graph.js", "app.js", "icon.svg"):
        assert client.get("/" + name).status_code == 200
        assert name in html
    assert client.get("/app.py").status_code == 404


def test_scores_on_page_match_results_csv(client, demo):
    saved = (ROOT / "results.csv").read_text(encoding="utf-8")
    assert client.get("/api/results.csv").text == saved
    on_page = {t["transaction_id"]: t["risk_score"] for t in demo["transactions"]}
    lines = [line.split(",") for line in saved.splitlines()[1:]]
    assert {tx: int(score) for tx, score in lines} == on_page and len(lines) == 1000


def test_every_case_has_graph_and_report(client, demo):
    assert len(demo["cases"]) == 26
    for case in demo["cases"]:
        graph = client.get("/api/case", query_string={"key": case["key"]}).json
        assert len(graph["steps"]) == len(case["tx_ids"])
        assert {n["id"] for n in graph["nodes"]} >= {s["to"] for s in graph["steps"]}
    pdf = client.post("/api/report", json={"case": case["key"], "status": "Закрыто", "note": "Проверил"})
    assert pdf.data.startswith(b"%PDF")
    assert client.post("/api/report", json={"account": "ACC0109"}).data.startswith(b"%PDF")


def test_outcome_gets_into_report(client, demo, monkeypatch):
    """Вывод аналитика доходит до отчёта, а чужое значение отбрасываем."""
    seen = []
    monkeypatch.setattr(app_module, "make_report", lambda *args, **say: seen.append(args[-1]) or b"%PDF")
    for outcome in (*demo["outcomes"], "<b>что угодно</b>", ["Подозрительно"], None):
        assert client.post("/api/report", json={"case": demo["cases"][0]["key"], "outcome": outcome}).status_code == 200
    assert seen == ["Подозрительно", "Всё в порядке", "Нужны документы", "", "", ""]
    assert demo["need_papers"] in demo["outcomes"]


def test_money_path(client):
    paths = client.get("/api/paths").json
    path = client.get("/api/path", query_string={"tx": "T000803"}).json
    assert paths[0]["length"] > 1
    assert path["sources"] == ["ACC0217"] and [r["account"] for r in path["receivers"]] == ["ACC0137"]


def test_account_neighbors(client):
    near = client.get("/api/account?account=ACC0109").json
    far = client.get("/api/account?account=ACC0109&steps=2").json
    assert len(near["nodes"]) < len(far["nodes"]) <= MAX_NODES and far["hidden"] > 0


@pytest.mark.parametrize("url", ["/api/account?account=нет", "/api/path?tx=нет", "/api/case?key=нет"])
def test_unknown_item_gives_message(client, url):
    answer = client.get(url)
    assert answer.status_code == 404 and "нет" in answer.json["error"]


def test_upload_new_file(client, demo):
    new = client.post("/api/file", data=ONE.encode()).json
    assert new["file"] != demo["file"] and new["transactions"][0]["sender_account_age_days"] is None
    assert "Возраст" in new["warnings"][0]
    assert client.get("/api/paths", query_string={"file": new["file"]}).json == []


def test_broken_file_shows_message_not_crash(client):
    answer = client.post("/api/file", data=b"a,b\n1,2")
    assert answer.status_code == 400 and "не таблица с транзакциями" in answer.json["error"]


def test_forgotten_file_asks_to_upload_again(client):
    answer = client.get("/api/file?file=abc")
    assert answer.status_code == 410 and "ещё раз" in answer.json["error"]


def test_foreign_code_is_blocked(client):
    assert "default-src 'self'" in client.get("/").headers["Content-Security-Policy"]
    for name in ("app.js", "graph.js"):  # имена счетов вставляем только как текст
        assert "innerHTML" not in (ROOT / "web" / name).read_text(encoding="utf-8")


def test_every_graph_has_place_for_every_account():
    analysis = analyze(load_csv((ROOT / "data/transactions.csv").read_bytes())[0])
    tx, graph = analysis.transactions, build_graph(analysis.transactions)
    scores = dict(zip(analysis.accounts["account"], analysis.accounts["risk_score"]))
    for account in scores:
        for steps in (1, 2):
            small, _ = neighborhood(graph, account, steps, scores)
            places = layout_account(small, account)
            assert set(places) == set(small) and len(set(places.values())) == len(small)
    for scheme in analysis.schemes:
        flow = build_graph(tx[tx["transaction_id"].isin(scheme.tx_ids)])
        places = layout_flow(flow)
        assert set(places) == set(flow) and len(set(places.values())) == len(flow)


def test_summary_report_for_uploaded_file(client):
    """Общий PDF строится по загруженному файлу, а не по демо."""
    assert client.get("/api/summary.pdf").data.startswith(b"%PDF")
    uploaded = client.post("/api/file", data=(ROOT / "data/demo.csv").read_bytes()).get_json()
    pdf = client.get("/api/summary.pdf", query_string={"file": uploaded["file"], "name": "demo.csv"})
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")
    assert client.get("/api/summary.pdf", query_string={"file": "0000000000000000"}).status_code == 410


def test_example_file_opens(client):
    """Пример из подсказки можно сразу загрузить, и в нём есть что смотреть."""
    example = client.get("/api/example.csv").data
    assert set(example.decode().splitlines()[0].split(",")) == set(REQUIRED)
    opened = client.post("/api/file", data=example).get_json()
    assert opened["cases"] and not opened["warnings"] and len(opened["transactions"]) == 913


def test_optional_cells_may_be_empty():
    """Подсказка обещает: канал, город и возраст счёта можно не заполнять."""
    rows, _ = load_csv((",".join(REQUIRED) + "\nT000001,2026-11-14 03:12,ACC0144,ACC0066,247500,,,").encode())
    assert len(rows) == 1


def test_decisions_get_into_summary(client, demo, monkeypatch):
    """Выводы доходят до общего отчёта, чужие дела и неизвестные слова отбрасываем."""
    first, second, third, *_ = [case["key"] for case in demo["cases"]]
    sent = {first: {"status": "Закрыто", "outcome": "Подозрительно"}, second: {"status": "Закрыто", "outcome": "<b>"},
            third: "мусор", "Чужое дело": {"status": "Закрыто", "outcome": "Подозрительно"}}
    pdf = client.post("/api/summary.pdf", json={"file": demo["file"], "decisions": sent})
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")
    seen = []
    monkeypatch.setattr(app_module, "make_file_report", lambda *args, **say: seen.append(args[-1]) or b"%PDF")
    client.post("/api/summary.pdf", json={"file": demo["file"], "decisions": sent})
    client.post("/api/summary.pdf", json={"file": demo["file"], "decisions": ["не словарь"]})
    client.get("/api/summary.pdf")
    texts = [[decision_text(*pair) for pair in one.values()] for one in seen]
    assert texts[0][:3] == ["Подозрительно", "Закрыто без вывода", "Не разобрано"] and len(texts[0]) == len(demo["cases"])
    assert set(texts[1]) == set(texts[2]) == {"Не разобрано"}


def test_server_restores_forgotten_file(client):
    """Сервер перезапустился: страница повторяет запрос и прикладывает файл, номер файла не меняется."""
    csv = (ROOT / "data/demo.csv").read_bytes()
    key = client.post("/api/file", data=csv).get_json()["file"]
    saved = client.get(f"/api/results.csv?file={key}").data

    def again(url, **fields):
        app_module._opened.clear()
        return client.post(url, data={"csv": (io.BytesIO(csv), "own.csv"), **fields})

    assert again(f"/api/results.csv?file={key}").data == saved
    opened = again(f"/api/file?file={key}").get_json()
    account = opened["cases"][0]["accounts"][0]
    assert opened["file"] == key
    for url in (f"/api/case?file={key}&key={opened['cases'][0]['key']}", f"/api/paths?file={key}",
                f"/api/account?file={key}&account={account}", f"/api/summary.pdf?file={key}"):
        assert again(url).status_code == 200, url
    asked = json.dumps({"file": key, "decisions": {opened["cases"][0]["key"]: {"status": "Закрыто", "outcome": "Подозрительно"}}})
    assert again("/api/summary.pdf", asked=asked).data.startswith(b"%PDF")
    asked = json.dumps({"file": key, "account": account})
    assert again("/api/report", asked=asked).data.startswith(b"%PDF")


def test_forgotten_file_is_sent_again(client):
    """Другой сервер файла не видел: страница прикладывает CSV к тому же запросу и получает ответ."""
    content = (ROOT / "data/demo.csv").read_bytes()
    data = client.post("/api/file", data=content).get_json()
    file, case, account = data["file"], data["cases"][0]["key"], data["accounts"][0]["account"]
    tx = client.get("/api/paths", query_string={"file": file}).get_json()[0]["id"]

    def again(name, params=None, csv=content, **form):
        app_module._opened.clear()
        return client.post(f"/api/{name}", query_string=params, data={"csv": (io.BytesIO(csv), "file.csv"), **form})

    for name, extra in (("case", {"key": case}), ("paths", {}), ("path", {"tx": tx}), ("account", {"account": account}),
                        ("summary.pdf", {}), ("results.csv", {})):
        params = {"file": file, **extra}
        app_module._opened.clear()
        assert client.get(f"/api/{name}", query_string=params).status_code == 410
        assert again(name, params).status_code == 200, name
    asked = json.dumps({"file": file, "case": case, "note": "Проверил"})
    assert again("report", asked=asked).data.startswith(b"%PDF")
    assert again("paths", {"file": file}, csv=content[:-50]).status_code == 410


def test_self_check_shows_the_same_signs_as_the_proof(client):
    """Медленная цепочка это часть «Цепочки посредников»: на странице «Проверка» названия в двух списках совпадают."""
    shown = {line["kind"]: line["planted"] for line in client.get("/api/check").get_json()["schemes"]}
    assert set(shown) == {sign["name"] for sign in client.get("/api/signs").get_json()["signs"]} and shown["Цепочка посредников"] == 80


def test_quality_panel_counts_real_mistakes(client):
    """Числа панели «Качество проверки» сходятся между собой, а трудная проверка совпадает с пересчётом."""
    data = client.get("/api/check").get_json()
    assert data["precision"] == data["hits"] / (data["hits"] + data["false"]) and data["recall"] == data["hits"] / data["planted"]
    wrong = 0
    for seed in range(FRESH, FRESH + 20):
        honest = make_world(seed, HONEST)
        wrong += int((analyze(honest.drop(columns="label")).transactions["risk_score"] >= 70).sum())
    assert data["hard"]["false"] == data["false"] + wrong
    assert data["hard"]["precision"] == data["hits"] / (data["hits"] + data["hard"]["false"])


def test_two_people_open_one_case_at_once(monkeypatch):
    """Второй человек открывает дело, пока для первого оно ещё считается. Половину фактов он получить не должен."""
    work = app_module.Workspace((Path(app_module.ROOT) / "data" / "transactions.csv").read_bytes())
    case, seen, count = work.cases[0], [], app_module.what_clears

    def slow(*args):
        if not seen:
            seen.append(None)  # второй запрос приходит ровно посреди первого
            seen.append(dict(work.case_advice(case)))
        return count(*args)

    monkeypatch.setattr(app_module, "what_clears", slow)
    work.case_advice(case)
    assert {"signal", "answers", "questions"} <= set(seen[1])


def test_check_page_numbers_are_fresh(client):
    """Раздел «Проверка» открывается сразу, но числа в нём те же, что даёт настоящий расчёт."""
    assert client.get("/api/check").json == json.loads(json.dumps(app_module.quality())), "Запустите python make_check.py"


def test_small_sums_are_checked_apart(client):
    """Небольшие схемы ловим, а честные переводы на такие же суммы красными чаще не становятся."""
    small = client.get("/api/check").get_json()["small"]
    add = lambda name, color: sum(line[color] for line in small[name])
    assert all(line["red"] + line["yellow"] <= line["total"] == 40 for name in small for line in small[name])
    assert add("schemes", "red") >= 100 and add("schemes", "red") + add("schemes", "yellow") >= 125 and add("honest", "red") <= 29
