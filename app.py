"""Outflow: сервер. Запуск: python app.py, потом открыть http://localhost:8501

Страница лежит в папке web, а здесь только ответы на её запросы. Все расчёты в папке trace_lite.
"""
import hashlib
import json
import os
from collections import OrderedDict
from functools import cached_property, lru_cache
from pathlib import Path
from threading import Lock

from flask import Flask, Response, abort, jsonify, request
from werkzeug import serving

from trace_lite.assistant import collect, explain
from trace_lite.cases import STATUSES, build_cases
from trace_lite.crypto import study
from trace_lite.groups import build_groups
from trace_lite.graph import build_graph, describe, layout_account, layout_flow, money_steps, neighborhood
from trace_lite.loader import DataError, load_csv
from trace_lite.quality import check
from trace_lite.report import make_file_report, make_report
from trace_lite.rules import BIG_AMOUNT
from trace_lite.scoring import analyze, level, results_csv
from trace_lite.trace import Tracer

ROOT = Path(__file__).parent
MAX_FILES = 5     # столько последних файлов держим в памяти
MAX_PATHS = 300   # столько крупных переводов показываем в списке путей
MAX_NOTE = 2000
MAX_DRAFTS = 200  # столько готовых справок ИИ помним, чтобы не тратить лимит на одну и ту же дважды

app = Flask(__name__, static_folder=str(ROOT / "web"), static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024
app.json.ensure_ascii = False
app.json.sort_keys = False


class Workspace:
    """Один загруженный файл и всё, что мы по нему посчитали."""

    def __init__(self, content: bytes):
        data, self.warnings = load_csv(content)
        self.id = file_id(content)
        self.analysis = analyze(data)
        self.tx, self.accounts = self.analysis.transactions, self.analysis.accounts
        self.cases = build_cases(self.analysis)
        self.tracer = Tracer(self.tx)
        self.graph = build_graph(self.tx)
        self.scores = dict(zip(self.accounts["account"], self.accounts["risk_score"]))
        self.groups = build_groups(self.tx, self.cases, self.scores)
        self.drafts = {}

    def rows(self, tx_ids):
        return self.tx[self.tx["transaction_id"].isin(tx_ids)]

    def account_rows(self, account):
        return self.tx[(self.tx["sender_account"] == account) | (self.tx["receiver_account"] == account)]

    def flow(self, tx_ids) -> dict:
        """Граф схемы или пути вместе с шагами для проигрывания."""
        rows = self.rows(tx_ids)
        graph = build_graph(rows)
        return {**describe(graph, layout_flow(graph), self.accounts), "steps": money_steps(rows)}

    @cached_property
    def paths(self) -> list[dict]:
        """Крупные переводы: сначала те, где деньги пошли дальше, затем по сумме."""
        big = self.tx[self.tx["amount"] >= BIG_AMOUNT].nlargest(MAX_PATHS, "amount")
        found = [{"id": i, "length": len(self.tracer.trace(i).tx_ids)} for i in big["transaction_id"]]
        return sorted(found, key=lambda path: path["length"] == 1)


def file_id(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()[:16]


_opened: OrderedDict[str, Workspace] = OrderedDict()
_lock = Lock()


def open_file(content: bytes) -> Workspace:
    key = file_id(content)
    with _lock:
        if key not in _opened:
            _opened[key] = Workspace(content)
            while len(_opened) > MAX_FILES:
                _opened.popitem(last=False)
        _opened.move_to_end(key)
        return _opened[key]


def demo() -> Workspace:
    return open_file((ROOT / "data" / "transactions.csv").read_bytes())


def current(key: str | None) -> Workspace:
    """Файл, который открыт на странице. Без номера берём демо-файл.

    На Vercel серверов несколько, и файл помнит только тот, куда его загрузили. Остальные отвечают 410,
    и страница повторяет запрос, приложив сам CSV.
    """
    if not key:
        return demo()
    with _lock:
        if key in _opened:
            return _opened[key]
    demo_file = demo()
    if key == demo_file.id:
        return demo_file
    sent = request.files.get("csv")
    if sent:
        content = sent.read()
        if file_id(content) == key:
            return open_file(content)
    abort(410, "Сервер перезапускался и забыл этот файл. Загрузите CSV ещё раз.")


def as_json(work: Workspace) -> Response:
    transactions = work.tx.assign(timestamp=work.tx["timestamp"].dt.strftime("%Y-%m-%dT%H:%M:%S"))
    # to_json сам превращает пустой возраст в null
    tables = [json.loads(table.to_json(orient="records")) for table in (transactions, work.accounts)]
    return jsonify(
        file=work.id, warnings=work.warnings, transactions=tables[0], accounts=tables[1],
        big_amount=BIG_AMOUNT, statuses=STATUSES,
        cases=[{"key": c.key, "kind": c.kind, "risk": c.risk, "amount": float(c.amount), "accounts": c.accounts,
                "tx_ids": c.tx_ids, "story": c.story, "start": c.start.isoformat(), "end": c.end.isoformat()}
               for c in work.cases],
        groups=[{"cases": [c.key for c in g.cases], "accounts": g.accounts,
                 "links": [{"account": link.account, "roles": link.roles} for link in g.links]}
                for g in work.groups])


@app.get("/")
def page():
    return app.send_static_file("index.html")


@app.get("/api/file")
def get_file():
    return as_json(current(request.args.get("file")))


@app.post("/api/file")
def upload():
    try:
        return as_json(open_file(request.files["csv"].read() if "csv" in request.files else request.get_data()))
    except DataError as error:
        abort(400, str(error))


@app.route("/api/case", methods=["GET", "POST"])
def get_case():
    work, key = current(request.args.get("file")), request.args.get("key")
    case = next((c for c in work.cases if c.key == key), None) or abort(404, "Такого дела нет в этом файле.")
    return jsonify(work.flow(case.tx_ids))


@app.route("/api/paths", methods=["GET", "POST"])
def get_paths():
    return jsonify(current(request.args.get("file")).paths)


@app.route("/api/path", methods=["GET", "POST"])
def get_path():
    work, tx_id = current(request.args.get("file")), request.args.get("tx")
    if tx_id not in work.tracer.rows:
        abort(404, "Такой операции нет в этом файле.")
    path = work.tracer.trace(tx_id)
    return jsonify(**work.flow(path.tx_ids), tx_ids=path.tx_ids, sources=path.sources, middle=path.middle,
                   receivers=[{"account": a, "amount": total} for a, total in path.receivers.items()],
                   returned=path.returned)


@app.route("/api/account", methods=["GET", "POST"])
def get_account():
    work, account = current(request.args.get("file")), request.args.get("account")
    if account not in work.scores:
        abort(404, "Такого счёта нет в этом файле.")
    steps = 2 if request.args.get("steps") == "2" else 1
    graph, hidden = neighborhood(work.graph, account, steps, work.scores)
    return jsonify(**describe(graph, layout_account(graph, account), work.accounts), hidden=hidden,
                   tx_ids=work.account_rows(account)["transaction_id"].tolist())


def question() -> dict:
    """Запрос в виде JSON. Если страница приложила забытый файл, JSON лежит в поле формы."""
    try:
        asked = json.loads(request.form["asked"]) if "asked" in request.form else request.get_json()
    except ValueError:
        asked = None
    return asked if isinstance(asked, dict) else abort(400, "Непонятный запрос.")


@app.post("/api/explain")
def explain_account():
    """Справка по счёту: пишет ИИ, а без ключа или сети её собирают правила."""
    asked = question()
    work, account = current(asked.get("file")), asked.get("account")
    if account not in work.scores:
        abort(404, "Такого счёта нет в этом файле.")
    draft = work.drafts.get(account)
    if not draft:
        info = next(work.accounts[work.accounts["account"] == account].itertuples(index=False))
        draft = explain(collect(account, info, work.account_rows(account), work.cases))
        if draft.by_ai and len(work.drafts) < MAX_DRAFTS:
            work.drafts[account] = draft
    return jsonify(text=draft.text, by_ai=draft.by_ai, note=draft.note)


@app.post("/api/crypto")
def crypto():
    """Второй CSV: криптопереводы. Файл не храним, ответ сразу со всеми графами."""
    work = current(request.form.get("file"))
    sample = request.files.get("crypto")
    content = sample.read() if sample else (ROOT / "data" / "crypto_demo.csv").read_bytes()
    try:
        return jsonify(study(work.tx, work.accounts, content))
    except DataError as error:
        abort(400, str(error))


@app.get("/api/crypto-example.csv")
def crypto_example():
    return Response((ROOT / "data" / "crypto_demo.csv").read_bytes(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=crypto_demo.csv"})


@app.post("/api/report")
def report():
    asked = question()
    work = current(asked.get("file"))
    note = str(asked.get("note") or "")[:MAX_NOTE]
    status = asked.get("status") if asked.get("status") in STATUSES else ""
    if "case" in asked:
        case = next((c for c in work.cases if c.key == asked["case"]), None) or abort(404, "Такого дела нет.")
        title, score, lines, rows = f"{case.kind}: {case.accounts[0]}", case.risk, [case.story], work.rows(case.tx_ids)
        graph = build_graph(rows)
        places = layout_flow(graph)
    else:
        account = asked.get("account")
        if account not in work.scores:
            abort(404, "Такого счёта нет в этом файле.")
        row = work.accounts.set_index("account").loc[account]
        title, score, lines, rows = f"Счёт {account}", int(row.risk_score), row.reasons, work.account_rows(account)
        graph = build_graph(rows)
        places = layout_account(graph, account)
    levels = dict(zip(work.accounts["account"], work.accounts["risk_level"]))
    pdf = make_report(title, score, level(score), lines, rows.sort_values("timestamp"), graph, places,
                      levels, status, note)
    return Response(pdf, mimetype="application/pdf")


@app.route("/api/summary.pdf", methods=["GET", "POST"])
def get_summary():
    work = current(request.args.get("file"))
    name = str(request.args.get("name") or "")[:120]
    pdf = make_file_report(name, work.tx, work.accounts, work.cases, work.warnings)
    return Response(pdf, mimetype="application/pdf",
                    headers={"Content-Disposition": "attachment; filename=outflow-summary.pdf"})


@app.route("/api/results.csv", methods=["GET", "POST"])
def get_results():
    return Response(results_csv(current(request.args.get("file")).analysis), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=results.csv"})


@lru_cache(maxsize=1)
def quality() -> dict:
    totals, table = check()
    return {**{name: float(value) for name, value in totals.items()},
            "schemes": [{"kind": kind, "found": int(found), "planted": int(planted)}
                        for kind, found, planted in table.itertuples(index=False)]}


@app.get("/api/check")
def get_check():
    return jsonify(quality())


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(410)
@app.errorhandler(413)
@app.errorhandler(500)
def show_error(error):
    texts = {413: "Файл больше 50 МБ. Разделите его на части.", 500: "Ошибка на сервере. Попробуйте ещё раз."}
    return jsonify(error=texts.get(error.code, error.description)), error.code


@app.after_request
def protect(response):
    """Страница загружает только свои файлы: чужой код из имени счёта не запустится."""
    response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'"
    response.headers["Cache-Control"] = "no-cache"
    return response


if __name__ == "__main__":
    # Цветные строки журнала сбрасывают цвет окна, который задаёт start.bat
    serving._log_add_style = False
    port = int(os.environ.get("PORT", 8501))
    print(f"Outflow открыт: http://localhost:{port}")
    app.run(host="127.0.0.1", port=port)
