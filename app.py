"""Outflow: сервер. Запуск: python app.py, потом открыть http://localhost:8501

Страница лежит в папке web, а здесь только ответы на её запросы. Все расчёты в папке trace_lite.
"""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
import gzip
import hashlib
import io
import json
import os
import re
import time
import zlib
from collections import OrderedDict, defaultdict, deque
from functools import cached_property, lru_cache
from pathlib import Path
from threading import Lock

from flask import Flask, Request, Response, abort, jsonify, redirect, request, send_from_directory
from werkzeug import serving

from trace_lite.advice import advice_lines, advise, first_signal, live, what_clears
from trace_lite.ai_check import FILE as AI_CHECK, lessons
from trace_lite.assistant import MAX_OPERATIONS, Draft, by_rules, collect, explain, has_key
from trace_lite.cases import NEED_PAPERS, OUTCOMES, STATUSES, build_cases, known_history
from trace_lite.compare import compare
from trace_lite.crypto import study
from trace_lite.debate import debate, prepared
from trace_lite.duel import AMOUNT, FEES, PAUSES, PEOPLE, blind_spots, make_arena, play, weak_spot
from trace_lite.field import field_test
from trace_lite.groups import build_groups
from trace_lite.graph import build_graph, describe, layout_account, layout_flow, money_steps, neighborhood
from trace_lite.loader import DataError, NeedColumns, load_csv, plain
from trace_lite.outside import FILE as OUTSIDE
from trace_lite.proof import FILE as PROOF
from trace_lite.questions import client_questions
from trace_lite.quality import check, check_habits, check_honest, check_small, short_day
from trace_lite.lang import kazakh
from trace_lite.robot import battle
from trace_lite.rules import BIG_AMOUNT, Context
from trace_lite.scoring import analyze, level, results_csv
from trace_lite.search import MAX_QUESTION, answer
from trace_lite.second import second_look
from trace_lite.style import find_alike
from trace_lite.trace import Tracer

ROOT = Path(__file__).parent


def make_report(*args, **more) -> bytes:
    """Библиотеки для PDF загружаем, только когда нужен отчёт: без них сайт просыпается почти вдвое быстрее."""
    from trace_lite.report import make_report as make
    return make(*args, **more)


def make_file_report(*args, **more) -> bytes:
    from trace_lite.report import make_file_report as make
    return make(*args, **more)


CHECK = ROOT / "data" / "check.json"
MAX_FILES = 5     # столько последних файлов держим в памяти
MAX_PATHS = 300   # столько крупных переводов показываем в списке путей
MAX_NOTE = 2000
MAX_FILE = 50 * 1024 * 1024
PACK_FROM = 1024  # ответы крупнее сжимаем: Vercel не отдаёт больше 4,5 МБ, а таблица операций сжимается примерно в 10 раз
AI_PER_VISITOR = (10, 60)      # запросов к ИИ с одного адреса за столько секунд
AI_FOR_ALL = (300, 24 * 3600)  # и со всех вместе за сутки, чтобы никто не сжёг бесплатный лимит
HEAVY_PER_VISITOR = (60, 60)     # загрузок файлов и отчётов PDF с одного адреса: человек столько не успеет, а скрипт упрётся
LONG_LIVED = ("/three.js", "/fonts/")  # меняются редко, браузер может не спрашивать о них каждый раз
MAX_DRAFTS = 200  # столько готовых справок ИИ помним, чтобы не тратить лимит на одну и ту же дважды


class InMemory(Request):
    """Загруженный файл держим только в памяти. Обычно Flask кладёт большие файлы из форм во временную папку на диске."""
    def _get_file_stream(self, *args, **kwargs):
        return io.BytesIO()


class Site(Flask):
    request_class = InMemory

    def send_static_file(self, filename):
        """Метку версии считаем по содержимому. На Vercel у всех файлов одна дата, и по дате с размером браузер оставил бы себе старый файл."""
        response = send_from_directory(self.static_folder, filename, conditional=False, etag=False)
        response.direct_passthrough = False
        response.headers.pop("Last-Modified", None)
        response.set_etag(file_id(response.get_data()))
        return response.make_conditional(request, accept_ranges=True, complete_length=response.content_length)


app = Site(__name__, static_folder=str(ROOT / "web"), static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = MAX_FILE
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
        self.alike = find_alike(self.tx, self.cases)
        self.drafts = {}
        self.context = Context(self.tx)
        self.advice = {case.key: advise(self.context, case) for case in self.cases}

    def rows(self, tx_ids):
        return self.tx[self.tx["transaction_id"].isin(tx_ids)]

    def facts(self, account) -> dict:
        """Посчитанные факты о счёте для справки ИИ."""
        info = next(self.accounts[self.accounts["account"] == account].itertuples(index=False))
        return collect(account, info, self.account_rows(account), self.cases, self.advice)

    def case_facts(self, case) -> dict:
        """То же, но только об одном деле: о его первом отправителе и его операциях."""
        account = self.advice[case.key]["first"]
        info = next(self.accounts[self.accounts["account"] == account].itertuples(index=False))
        facts = collect(account, info, self.account_rows(account), [case], self.advice)
        return {**facts, "rows": list(self.rows(case.tx_ids).nlargest(MAX_OPERATIONS, "amount").sort_values("timestamp").itertuples(index=False))}

    def main_reasons(self, case) -> list[str]:
        return list(max(self.rows(case.tx_ids).itertuples(index=False), key=lambda row: row.risk_score).reasons)

    def account_rows(self, account):
        return self.tx[(self.tx["sender_account"] == account) | (self.tx["receiver_account"] == account)]

    def flow(self, tx_ids) -> dict:
        """Граф схемы или пути вместе с шагами для проигрывания."""
        rows = self.rows(tx_ids)
        graph = build_graph(rows)
        return {**describe(graph, layout_flow(graph), self.accounts), "steps": money_steps(rows)}

    def case_advice(self, case) -> dict:
        """Факты к делу. Когда пришёл бы сигнал, какой ответ клиента снял бы подозрение и что ему написать, считаем только для открытого дела и один раз."""
        advice = self.advice[case.key]
        if "signal" not in advice:
            # Кладём всё сразу: иначе второй человек, открывший это же дело в эту секунду, получит половину фактов
            advice.update({"signal": first_signal(self.tx, self.context, case),
                           "answers": what_clears(self.tx, self.context, case),
                           "questions": client_questions(self.context, case)})
        return advice

    @cached_property
    def second(self) -> list[dict]:
        return second_look(self.tx)

    @cached_property
    def live(self) -> dict:
        return live(self.tx, self.context, self.cases)

    @cached_property
    def arena(self):
        return make_arena(self.analysis)

    @cached_property
    def paths(self) -> list[dict]:
        """Крупные переводы: сначала те, где деньги пошли дальше, затем по сумме."""
        big = self.tx[self.tx["amount"] >= BIG_AMOUNT].nlargest(MAX_PATHS, "amount")
        found = [{"id": i, "length": len(self.tracer.trace(i).tx_ids)} for i in big["transaction_id"]]
        return sorted(found, key=lambda path: path["length"] == 1)


def file_id(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()[:16]


def unpack(content: bytes) -> bytes:
    """Большой файл страница присылает сжатым. Распаковываем не больше разрешённого размера."""
    if not content.startswith(b"\x1f\x8b"):
        return content
    try:
        packed = zlib.decompressobj(wbits=31)
        content = packed.decompress(content, MAX_FILE + 1)
    except zlib.error:
        raise DataError("Файл повреждён. Загрузите его ещё раз.") from None
    if len(content) > MAX_FILE:
        abort(413)
    if not packed.eof:
        raise DataError("Файл загрузился не полностью. Загрузите его ещё раз.")
    return content


_opened: OrderedDict[str, Workspace] = OrderedDict()
_counting: dict[str, Lock] = {}   # файлы, которые считаются прямо сейчас
_lock = Lock()


def remembered(key: str) -> Workspace | None:
    with _lock:
        if key in _opened:
            _opened.move_to_end(key)
        return _opened.get(key)


def open_file(content: bytes) -> Workspace:
    """Считаем файл вне общей очереди: пока идёт большой файл, остальные разделы и люди не ждут."""
    key = file_id(content)
    with _lock:
        turn = _counting.setdefault(key, Lock())
    with turn:  # один и тот же файл дважды одновременно не считаем
        work = remembered(key)
        if work:
            return work
        try:
            work = Workspace(content)
            with _lock:
                _opened[key] = work
                while len(_opened) > MAX_FILES:
                    _opened.popitem(last=False)
        finally:
            with _lock:
                _counting.pop(key, None)
        return work


def demo() -> Workspace:
    # Git на Windows меняет концы строк. Приводим их к одним, чтобы номер файла везде был тем же: по нему находим готовые ответы ИИ
    return open_file((ROOT / "data" / "transactions.csv").read_bytes().replace(b"\r\n", b"\n"))


def current(key: str | None) -> Workspace:
    """Файл, который открыт на странице. Без номера берём демо-файл.

    На Vercel серверов несколько, и файл помнит только тот, куда его загрузили. Остальные отвечают 410,
    и страница повторяет запрос, приложив сам CSV.
    """
    if not key:
        return demo()
    work = remembered(key)
    if work:
        return work
    demo_file = demo()
    if key == demo_file.id:
        return demo_file
    sent = request.files.get("csv")
    if sent:
        try:
            content = unpack(sent.read())
            if file_id(content) == key:
                not_too_often()   # это такая же загрузка, как на главной
                return open_file(content)
        except DataError as error:
            abort(400, str(error))
    abort(410, "Сервер перезапускался и забыл этот файл. Загрузите CSV ещё раз.")


@lru_cache(maxsize=1)
def field_result() -> dict | None:
    """Итог замера для главной. Испорченная таблица не должна ломать сайт, её ловит tests/test_field.py."""
    try:
        return field_test()
    except (KeyError, TypeError, ValueError, OSError):
        return None


def as_json(work: Workspace) -> Response:
    transactions = work.tx.assign(timestamp=work.tx["timestamp"].dt.strftime("%Y-%m-%dT%H:%M:%S"))
    # to_json сам превращает пустой возраст в null
    tables = [json.loads(table.to_json(orient="records")) for table in (transactions, work.accounts)]
    return jsonify(
        file=work.id, warnings=work.warnings, transactions=tables[0], accounts=tables[1],
        big_amount=BIG_AMOUNT, statuses=STATUSES, outcomes=OUTCOMES, need_papers=NEED_PAPERS, field=field_result(), outside=json.loads(OUTSIDE.read_text(encoding="utf-8"))["sets"],
        short_day=json.loads(CHECK.read_text(encoding="utf-8"))["short_day"],
        cases=[{"key": c.key, "kind": c.kind, "risk": c.risk, "amount": float(c.amount), "accounts": c.accounts,
                "tx_ids": c.tx_ids, "story": c.story, "start": c.start.isoformat(), "end": c.end.isoformat(),
                "left": work.advice[c.key]["left"], "calm": work.advice[c.key]["calm"],
                "plain": not work.advice[c.key]["empty"], "alike": work.alike.get(c.key)}
               for c in work.cases],
        habits=json.loads(CHECK.read_text(encoding="utf-8"))["habits"]["types"],
        groups=[{"cases": [c.key for c in g.cases], "accounts": g.accounts,
                 "links": [{"account": link.account, "roles": link.roles} for link in g.links]}
                for g in work.groups])


@app.get("/")
def page():
    """К адресам стилей и программ дописываем версию по содержимому: пока файл не изменился, браузер не спрашивает о нём заново."""
    web = ROOT / "web"
    versioned = lambda found: f'{found[1]}{found[2]}?v={file_id((web / found[2]).read_bytes())}"'
    response = Response(re.sub(r'((?:src|href)=")([\w-]+\.(?:js|css))"', versioned, (web / "index.html").read_text(encoding="utf-8")), mimetype="text/html")
    response.add_etag()
    return response.make_conditional(request)


@app.get("/jury")
def jury():
    """Короткий адрес игры для судьи, у которого камера не читает QR-код."""
    return redirect("/#duel/jury")


@app.get("/api/file")
def get_file():
    return as_json(current(request.args.get("file")))


@app.post("/api/file")
def upload():
    not_too_often()
    try:
        return as_json(open_file(unpack(request.files["csv"].read() if "csv" in request.files else request.get_data())))
    except NeedColumns as error:   # страница спросит человека, какая колонка что значит
        return jsonify(error=str(error), **error.found), 400
    except DataError as error:
        abort(400, str(error))


@app.post("/api/excel")
def from_excel():
    """Страница присылает .xlsx и дальше работает с обычным CSV: так файл не читается заново при каждом вопросе."""
    not_too_often()
    try:
        return Response(plain(unpack(request.get_data())), mimetype="text/csv")
    except DataError as error:
        abort(400, str(error))


@app.route("/api/case", methods=["GET", "POST"])
def get_case():
    work, key = current(request.args.get("file")), request.args.get("key")
    case = next((c for c in work.cases if c.key == key), None) or abort(404, "Такого дела нет в этом файле.")
    return jsonify(**work.flow(case.tx_ids), advice=work.case_advice(case))


@app.route("/api/live", methods=["GET", "POST"])
def get_live():
    return jsonify(current(request.args.get("file")).live)


@app.route("/api/second", methods=["GET", "POST"])
def get_second():
    """Необычные операции, которые правила не сделали красными. На баллы не влияет."""
    return jsonify(current(request.args.get("file")).second)


@app.post("/api/compare")
def compare_answers():
    """Второй CSV: ответы к открытому файлу. Только сравниваем и нигде не храним."""
    work, sent = current(request.form.get("file")), request.files.get("answers")
    if not sent:
        abort(400, "Выберите файл с ответами.")
    try:
        return jsonify(compare(work.tx, unpack(sent.read())))
    except DataError as error:
        abort(400, str(error))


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


def lang() -> str:
    """Язык открытой страницы: его присылает web/app.js."""
    return "kk" if request.headers.get("X-Lang") == "kk" else "ru"


def wording() -> dict:
    """Чем переводить отчёт. Для русского ничего не нужно."""
    return {"say": kazakh} if lang() == "kk" else {}


def question() -> dict:
    """Запрос в виде JSON. Если страница приложила забытый файл, JSON лежит в поле формы."""
    try:
        asked = json.loads(request.form["asked"]) if "asked" in request.form else request.get_json()
    except ValueError:
        asked = None
    if not isinstance(asked, dict) or not all(isinstance(asked.get(name), (str, type(None))) for name in ("file", "account", "case", "plan")):
        abort(400, "Непонятный запрос.")
    return asked


_asked_ai = defaultdict(deque)  # когда спрашивали ИИ: отдельно каждый адрес и все вместе


def ai_allowed() -> bool:
    visitor = request.headers.get("X-Real-IP") or request.remote_addr or ""
    return within((visitor, AI_PER_VISITOR), ("все", AI_FOR_ALL))


def not_too_often() -> None:
    """Загрузка и PDF считаются долго. Адрес посетителя ставит Vercel, а у себя на компьютере ограничения нет."""
    visitor = request.headers.get("X-Real-IP")
    if visitor and not within((f"файлы {visitor}", HEAVY_PER_VISITOR)):
        abort(429, "Слишком много запросов подряд. Подождите минуту и попробуйте ещё раз.")


def within(*limits) -> bool:
    """Считаем в памяти сервера: на Vercel серверов несколько, поэтому это защита от случайного потока, а не точный счётчик."""
    now = time.monotonic()
    with _lock:
        if len(_asked_ai) > 5000:
            for name in [name for name, times in _asked_ai.items() if name != "все" and (not times or now - times[-1] > AI_PER_VISITOR[1])]:
                del _asked_ai[name]
        for name, (_, seconds) in limits:
            while _asked_ai[name] and now - _asked_ai[name][0] > seconds:
                _asked_ai[name].popleft()
        if any(len(_asked_ai[name]) >= count for name, (count, _) in limits):
            return False
        for name, _ in limits:
            _asked_ai[name].append(now)
        return True


@app.post("/api/explain")
def explain_account():
    """Справка по счёту: пишет ИИ, а без ключа или сети её собирают правила.

    На запрос с quick сразу отдаём черновик по правилам. waiting значит, что страница может спросить ещё и ИИ.
    """
    asked = question()
    work, account = current(asked.get("file")), asked.get("account")
    if account not in work.scores:
        abort(404, "Такого счёта нет в этом файле.")
    draft = work.drafts.get((account, lang()))
    if not draft:
        facts = work.facts(account)
        if asked.get("quick") and has_key():  # черновик по правилам готов сразу, лимит запросов к ИИ он не тратит
            return jsonify(text=by_rules(facts), by_ai=False, waiting=True, note="Пока это черновик по правилам сайта.")
        draft = explain(facts, lang=lang()) if ai_allowed() else Draft(by_rules(facts), False, "Слишком много запросов к ИИ подряд, поэтому справку собрали правила сайта.")
        if draft.by_ai and len(work.drafts) < MAX_DRAFTS:
            work.drafts[account, lang()] = draft
    return jsonify(text=draft.text, by_ai=draft.by_ai, note=draft.note, checked=draft.checked, fixed=draft.fixed)


@app.post("/api/debate")
def debate_case():
    """Спорное дело: один ответ ИИ за проверку, другой за клиента. Ответы к делам примера получены заранее."""
    asked = question()
    work, key = current(asked.get("file")), asked.get("case")
    case = next((c for c in work.cases if c.key == key), None) or abort(404, "Такого дела нет в этом файле.")
    ready = prepared(work.id).get(lang(), {}).get(key)
    if ready:
        return jsonify(sides=ready, ready=True)
    sides = work.drafts.get(("спор", key, lang()))
    if not sides:
        found = debate(work.case_facts(case), work.advice[key], work.main_reasons(case), lang(), ai_allowed())
        sides = [{"text": one.text, "by_ai": one.by_ai, "note": one.note, "checked": one.checked} for one in found]
        if all(one.by_ai for one in found) and len(work.drafts) < MAX_DRAFTS:
            work.drafts["спор", key, lang()] = sides
    return jsonify(sides=sides, ready=False)


@app.post("/api/trap")
def trap():
    """Учебный пример: в верное предложение вписываем ошибку и показываем, что ответила та же проверка, через которую идёт ИИ."""
    asked = question()
    work, account = current(asked.get("file")), asked.get("account")
    if account not in work.scores:
        abort(404, "Такого счёта нет в этом файле.")
    found = lessons(work.facts(account), lang())
    return jsonify(traps=list({one["name"]: one for one in reversed(found)}.values())[::-1])  # на экране по одному примеру каждого вида


@app.post("/api/ask")
def ask_file():
    """Вопрос своими словами: ИИ в крайнем случае помогает понять вопрос, а ищет и считает программа."""
    asked = question()
    text = asked.get("question")
    if not isinstance(text, str) or not text.strip():
        abort(400, "Напишите вопрос.")
    if len(text) > MAX_QUESTION:
        abort(400, f"Вопрос длиннее {MAX_QUESTION} знаков. Напишите короче.")
    work = current(asked.get("file"))
    return jsonify(answer(text, work.tx, work.cases, allowed=ai_allowed))


def whole(asked: dict, name: str, low: int, high: int) -> int:
    value = asked.get(name)
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        abort(400, f"Неверное значение {name}: нужно целое число от {low} до {high}.")
    return value


def duel_setup() -> tuple:
    asked = question()
    plan = asked.get("plan")
    if plan not in PEOPLE:
        abort(400, "Такого плана нет.")
    return asked, current(asked.get("file")).arena, plan, whole(asked, "amount", *AMOUNT), whole(asked, "people", *PEOPLE[plan])


@app.post("/api/duel")
def duel():
    """Человек собрал схему: смотрим, поймают ли её правила. В файл она не попадает."""
    asked, *setup = duel_setup()
    setup += [whole(asked, "pause", PAUSES[0], PAUSES[-1]), whole(asked, "fee", FEES[0], FEES[-1])]
    game = play(*setup)
    if asked.get("weak") is True and game["verdict"] != "caught":   # режим для зала: сразу показываем, какое правило усилить
        game["weak"] = weak_spot(*setup)
    return jsonify(game)


@app.post("/api/duel/map")
def duel_map():
    _, *setup = duel_setup()
    return jsonify(blind_spots(*setup))


@app.post("/api/robot")
def robot():
    """Робот сам ищет лазейки в правилах. Бой считается только в ответе: файл и оценки не меняются."""
    not_too_often()
    asked = question()
    work = current(asked.get("file"))
    return jsonify(battle(work.arena, work.tx, work.context, whole(asked, "seed", 0, 999_999)))


@app.post("/api/crypto")
def crypto():
    """Второй CSV: криптопереводы. Файл не храним, ответ сразу со всеми графами."""
    not_too_often()
    work = current(request.form.get("file"))
    sample = request.files.get("crypto")
    content = sample.read() if sample else (ROOT / "data" / "crypto_demo.csv").read_bytes()
    try:
        return jsonify(study(work.tx, work.accounts, content))
    except DataError as error:
        abort(400, str(error))


@app.get("/api/example.csv")
def file_example():
    return Response((ROOT / "data" / "demo.csv").read_bytes(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=outflow_example.csv"})


@app.get("/api/crypto-example.csv")
def crypto_example():
    return Response((ROOT / "data" / "crypto_demo.csv").read_bytes(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=crypto_demo.csv"})


@app.post("/api/report")
def report():
    not_too_often()
    asked = question()
    work = current(asked.get("file"))
    note = str(asked.get("note") or "")[:MAX_NOTE]
    status = asked.get("status") if asked.get("status") in STATUSES else ""
    outcome = asked.get("outcome") if asked.get("outcome") in OUTCOMES else ""
    if "case" in asked:
        case = next((c for c in work.cases if c.key == asked["case"]), None) or abort(404, "Такого дела нет.")
        title, score, lines, rows = f"{case.kind}: {case.accounts[0]}", case.risk, [case.story, *advice_lines(work.case_advice(case), case.risk)], work.rows(case.tx_ids)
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
                      levels, status, note, outcome, history=known_history(asked.get("history")), **wording())
    return Response(pdf, mimetype="application/pdf")


def known_decisions(sent, cases) -> dict[str, tuple[str, str]]:
    """Статус и вывод по каждому делу файла. Чужие дела и неизвестные слова отбрасываем."""
    sent, result = sent if isinstance(sent, dict) else {}, {}
    for case in cases:
        one = sent.get(case.key)
        status, outcome = (one.get("status"), one.get("outcome")) if isinstance(one, dict) else ("", "")
        result[case.key] = (status if status in STATUSES else STATUSES[0], outcome if outcome in OUTCOMES else "")
    return result


@app.route("/api/summary.pdf", methods=["GET", "POST"])
def get_summary():
    """Общий отчёт. Выводы аналитика хранит только браузер, поэтому страница присылает их вместе с запросом."""
    not_too_often()
    asked = question() if request.is_json or "asked" in request.form else request.args
    work = current(asked.get("file") or request.args.get("file"))
    name = str(asked.get("name") or request.args.get("name") or "")[:120]
    pdf = make_file_report(name, work.tx, work.accounts, work.cases, work.warnings, known_decisions(asked.get("decisions"), work.cases), **wording())
    return Response(pdf, mimetype="application/pdf",
                    headers={"Content-Disposition": "attachment; filename=outflow-summary.pdf"})


@app.route("/api/results.csv", methods=["GET", "POST"])
def get_results():
    return Response(results_csv(current(request.args.get("file")).analysis), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=results.csv"})


@lru_cache(maxsize=1)
def quality() -> dict:
    totals, table = check()
    # Медленная цепочка это тот же признак, что и обычная: на странице они одной строкой
    table["Схема"] = table["Схема"].replace("Медленная цепочка", "Цепочка посредников")
    table = table.groupby("Схема", sort=False).sum().reset_index()
    return {**{name: float(value) for name, value in totals.items()},
            "habits": check_habits(),
            "schemes": [{"kind": kind, "found": int(found), "planted": int(planted)}
                        for kind, found, planted in table.itertuples(index=False)],
            "honest": [{"kind": kind, "wrong": wrong, "total": total} for kind, (wrong, total) in check_honest().items()],
            "hard": hard_check(int(totals["hits"])),
            "short_day": short_day(),
            "small": {name: [{"kind": kind, "red": red, "yellow": yellow, "total": total} for kind, (red, yellow, total) in table.items()]
                      for name, table in check_small().items()}}


def hard_check(hits: int) -> dict:
    """То же вместе с честными переводами, похожими на схемы. Ложные тревоги посчитаны заранее: python -m trace_lite.proof"""
    false = json.loads(PROOF.read_text(encoding="utf-8"))["false"]
    return {"false": false, "precision": hits / (hits + false)}


@app.get("/api/check")
def get_check():
    """Как часто система ошибается. Посчитано заранее: python make_check.py"""
    return Response(CHECK.read_bytes(), mimetype="application/json")


@app.get("/api/signs")
def get_signs():
    """Зачем нужен каждый признак и почему такой порог. Посчитано заранее: python -m trace_lite.proof"""
    return Response(PROOF.read_bytes(), mimetype="application/json")


@app.get("/api/ai-check")
def get_ai_check():
    """Насколько можно верить ИИ. Посчитано заранее: python -m trace_lite.ai_check"""
    return Response(AI_CHECK.read_bytes(), mimetype="application/json")


@app.get("/api/outside")
def get_outside():
    """Проверка на чужих наборах данных. Посчитано заранее: python -m trace_lite.outside"""
    return Response(OUTSIDE.read_bytes(), mimetype="application/json")


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(410)
@app.errorhandler(413)
@app.errorhandler(429)
@app.errorhandler(500)
def show_error(error):
    texts = {413: "Файл больше 50 МБ. Разделите его на части.", 500: "Ошибка на сервере. Попробуйте ещё раз.",
             405: "Такой запрос здесь не работает."}
    unknown_page = error.code == 404 and request.endpoint in (None, "static")
    return jsonify(error="Такой страницы нет." if unknown_page else texts.get(error.code, error.description)), error.code


@app.after_request
def protect(response):
    """Страница загружает только свои файлы: чужой код из имени счёта не запустится."""
    response.headers["Content-Security-Policy"] = ("default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; "
                                                   "base-uri 'none'; form-action 'self'; frame-ancestors 'self'")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-cache"
    if response.status_code < 400 and request.path.startswith(LONG_LIVED):
        response.headers["Cache-Control"] = "public, max-age=86400"
    elif response.status_code < 400 and request.args.get("v") and request.args["v"] == response.get_etag()[0]:   # версия в адресе та же, что у файла
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return pack(response)


def pack(response):
    """Сжимаем ответы с данными сами, чтобы большой файл уместился в лимит Vercel."""
    if (response.mimetype not in ("application/json", "text/csv") or response.direct_passthrough or "Content-Encoding" in response.headers
            or "gzip" not in request.accept_encodings or response.content_length is None or response.content_length < PACK_FROM):
        return response
    response.set_data(gzip.compress(response.get_data(), 5))
    response.headers["Content-Encoding"] = "gzip"
    response.vary.add("Accept-Encoding")
    return response


if __name__ == "__main__":
    # Цветные строки журнала сбрасывают цвет окна, который задаёт start.bat
    serving._log_add_style = False
    port = int(os.environ.get("PORT", 8501))
    print(f"Outflow открыт: http://localhost:{port}")
    app.run(host="127.0.0.1", port=port)
