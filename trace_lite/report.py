"""Отчёт для аналитика в PDF: оценка, причины, картинка графа и таблица операций."""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
import io
from pathlib import Path

import matplotlib
import matplotlib.dates
import networkx as nx
import pandas as pd
from fpdf import FPDF
from fpdf.fonts import FontFace
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from .cases import NEED_PAPERS, OUTCOMES, decision_text, history_line
from .graph import COLORS, INK
from .rules import money

FONTS = Path(matplotlib.get_data_path()) / "fonts" / "ttf"  # DejaVu Sans знает кириллицу и знак тенге
MAX_ROWS = 60


def graph_picture(graph: nx.DiGraph, places: dict, levels: dict) -> io.BytesIO:
    figure = Figure(figsize=(9, 4.2), dpi=160)
    FigureCanvasAgg(figure)
    axes = figure.add_axes((0, 0, 1, 1))
    axes.axis("off")
    points = {node: (x, -y) for node, (x, y) in places.items()}
    risky = [bool(graph.edges[edge]["risk"] >= 70) for edge in graph.edges]
    nx.draw_networkx_edges(graph, points, ax=axes, node_size=1700, arrowsize=13,
                           edge_color=[COLORS["высокий"] if r else "#a9b8d0" for r in risky],
                           width=[1.8 if r else 0.8 for r in risky])
    for node, (x, y) in points.items():
        axes.text(x, y, node, parse_math=False, ha="center", va="center", fontsize=8, color="white",
                  bbox={"boxstyle": "round,pad=0.45", "facecolor": COLORS[levels[node]], "edgecolor": "none"})
    if len(graph.edges) <= 12:
        nx.draw_networkx_edge_labels(
            graph, points, ax=axes, font_size=7, font_color=INK, rotate=False,
            edge_labels={(a, b): money(data["total"]) for a, b, data in graph.edges(data=True)})
    axes.margins(0.12)
    picture = io.BytesIO()
    figure.savefig(picture, format="png")
    picture.seek(0)
    return picture


def make_report(title: str, score: int, level: str, lines: list[str], rows: pd.DataFrame,
                graph: nx.DiGraph, places: dict, levels: dict, status: str = "", note: str = "", outcome: str = "", say=str, history=()) -> bytes:
    """say переводит готовую фразу на язык страницы, сам отчёт собираем по-русски."""
    pdf = FPDF()
    pdf.add_font("Sans", "", FONTS / "DejaVuSans.ttf")
    pdf.add_font("Sans", "B", FONTS / "DejaVuSans-Bold.ttf")
    pdf.set_auto_page_break(True, margin=15)
    pdf.add_page()

    def write(text, size=10, bold=False, color=INK, gap=2):
        pdf.set_font("Sans", "B" if bold else "", size)
        pdf.set_text_color(color)
        pdf.multi_cell(0, size * 0.55, say(text), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(gap)

    write("Outflow, отчёт для аналитика", 9, color="#596780")
    write(title, 16, bold=True)
    write(f"Риск {score} из 100, {level}", 13, bold=True, color=COLORS[level])
    for line in lines:
        write(line)
    if status:
        write(f"{say('Статус')}: {say(status)}", bold=True)
    if outcome:
        write(f"{say('Вывод аналитика')}: {say(outcome)}", bold=True)
    if note:
        write(f"{say('Заметка аналитика')}: {note}")
    if history:
        write("История дела", bold=True, gap=1)
        for when, before, after, who in history:
            name = f"{who}: " if who else ""
            write(f"{when:%d.%m.%Y, %H:%M}. {name}{say(history_line(before, after))}", 9, gap=0.5)
        write("Время по часам компьютера аналитика.", 8, color="#596780")
    pdf.image(graph_picture(graph, places, levels), w=pdf.epw)
    pdf.ln(3)

    write("Операции по порядку времени", 11, bold=True)
    pdf.set_font("Sans", "", 7.5)
    pdf.set_text_color(INK)
    with pdf.table(col_widths=(16, 26, 19, 19, 22, 14, 56), line_height=4.5, padding=1,
                   text_align=("LEFT", "LEFT", "LEFT", "LEFT", "RIGHT", "RIGHT", "LEFT"),
                   headings_style=FontFace(emphasis="BOLD", fill_color="#eff6ff")) as table:
        table.row([say(name) for name in ("Операция", "Время", "От кого", "Кому", "Сумма", "Риск", "Главная причина")])
        for row in rows.head(MAX_ROWS).itertuples():
            table.row([row.transaction_id, f"{row.timestamp:%d.%m.%Y %H:%M}", row.sender_account,
                       row.receiver_account, money(row.amount), str(row.risk_score), say(row.reasons[0])])
    pdf.ln(3)
    if len(rows) > MAX_ROWS:
        write(f"Показаны первые {MAX_ROWS} операций из {len(rows)}.", 9)
    write("Риск-скор показывает, что проверить первым. Он не доказывает мошенничество и не может быть "
          "основанием обвинить человека или заморозить деньги. Решение принимает человек.", 9, color="#596780")
    return bytes(pdf.output())


LEVELS = ("высокий", "средний", "низкий")
MAX_CASES = 40
MAX_ACCOUNTS = 15


def day_picture(tx: pd.DataFrame, say=str) -> io.BytesIO:
    """Сколько операций было каждый день, красным те, что с высоким риском."""
    days = tx.assign(day=tx["timestamp"].dt.normalize(), high=tx["risk_score"] >= 70).groupby("day")
    all_ops, high = days.size(), days["high"].sum()
    figure = Figure(figsize=(9, 2.6), dpi=160)
    FigureCanvasAgg(figure)
    axes = figure.add_axes((0.06, 0.18, 0.92, 0.75))
    axes.bar(all_ops.index, all_ops.values, color="#c9d5ea", width=0.8, label=say("все операции"))
    axes.bar(high.index, high.values, color=COLORS["высокий"], width=0.8, label=say("высокий риск"))
    axes.tick_params(labelsize=7, colors=INK)
    axes.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%d.%m"))
    for side in ("top", "right"):
        axes.spines[side].set_visible(False)
    axes.legend(fontsize=7, frameon=False)
    picture = io.BytesIO()
    figure.savefig(picture, format="png")
    picture.seek(0)
    return picture


def make_file_report(name: str, tx: pd.DataFrame, accounts: pd.DataFrame, cases: list,
                     warnings: list[str], decisions: dict | None = None, say=str) -> bytes:
    """Общий отчёт по всему файлу: сводка, выводы аналитика, уровни риска, найденные схемы, дела и рискованные счета."""
    pdf = FPDF()
    pdf.add_font("Sans", "", FONTS / "DejaVuSans.ttf")
    pdf.add_font("Sans", "B", FONTS / "DejaVuSans-Bold.ttf")
    pdf.set_auto_page_break(True, margin=15)
    pdf.add_page()
    heading = FontFace(emphasis="BOLD", fill_color="#eff6ff")

    def write(text, size=10, bold=False, color=INK, gap=2):
        pdf.set_font("Sans", "B" if bold else "", size)
        pdf.set_text_color(color)
        pdf.multi_cell(0, size * 0.55, say(text), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(gap)

    def table(widths, align, head, rows, size=8.5):
        pdf.set_font("Sans", "", size)
        pdf.set_text_color(INK)
        with pdf.table(col_widths=widths, line_height=size * 0.6, padding=1, text_align=align,
                       headings_style=heading) as grid:
            grid.row([say(name) for name in head])
            for row in rows:
                grid.row([say(str(cell)) for cell in row])
        pdf.ln(4)

    def section(text):
        if pdf.get_y() > pdf.page_break_trigger - 40:  # заголовок не оставляем одного внизу страницы
            pdf.add_page()
        write(text, 11, bold=True)

    write("Outflow, общий отчёт по файлу", 9, color="#596780")
    write(name or "Демо-данные кейса", 16, bold=True)
    first, last = tx["timestamp"].min(), tx["timestamp"].max()
    table((60, 130), ("LEFT", "LEFT"), ["Показатель", "Значение"], [
        ["Операций", f"{len(tx):,}".replace(",", " ")],
        ["Счетов", f"{len(accounts):,}".replace(",", " ")],
        ["Общая сумма", money(tx["amount"].sum())],
        ["Период", f"{first:%d.%m.%Y} – {last:%d.%m.%Y}"],
        ["Дел для проверки", str(len(cases))],
    ], size=10)
    if warnings:
        section("Замечания к файлу")
        for text in warnings:
            write(f"• {say(text)}", 9)

    results = [decision_text(*(decisions or {}).get(case.key, ("", ""))) for case in cases]
    if cases:
        section("Выводы аналитика")
        done = sum(result in OUTCOMES and result != NEED_PAPERS for result in results)
        write(f"Вывод сделан по {done} из {len(cases)} дел." if done else "Окончательных выводов пока нет.")
        table((60, 30), ("LEFT", "RIGHT"), ["Вывод", "Дел"], [
            [name_, results.count(name_)] for name_ in (*OUTCOMES, "Закрыто без вывода", "В работе", "Не разобрано") if results.count(name_)])

    section("Уровни риска")
    rows = []
    for name_ in LEVELS:
        ops = tx[tx["risk_level"] == name_]
        acc = (accounts["risk_level"] == name_).sum()
        rows.append([name_, len(ops), f"{len(ops) / len(tx):.0%}", money(ops["amount"].sum()), acc])
    table((30, 30, 25, 55, 50), ("LEFT", "RIGHT", "RIGHT", "RIGHT", "RIGHT"),
          ["Риск", "Операций", "Доля", "Сумма", "Счетов"], rows)

    section("Операции по дням")
    pdf.image(day_picture(tx, say), w=pdf.epw)
    pdf.ln(3)

    if cases:
        section("Найденные схемы")
        kinds = {}
        for case in cases:
            item = kinds.setdefault(case.kind, [0, 0, 0.0])
            item[0] += 1
            item[1] += len(case.tx_ids)
            item[2] += case.amount
        table((70, 30, 40, 50), ("LEFT", "RIGHT", "RIGHT", "RIGHT"), ["Схема", "Дел", "Операций", "Сумма"],
              [[kind, n, ops, money(total)] for kind, (n, ops, total) in
               sorted(kinds.items(), key=lambda pair: -pair[1][0])])

        section("Дела, сверху самый высокий риск")
        table((10, 12, 32, 20, 88, 28), ("RIGHT", "RIGHT", "LEFT", "LEFT", "LEFT", "LEFT"),
              ["№", "Риск", "Схема", "Счёт", "Что произошло", "Вывод"],
              [[i, c.risk, c.kind, c.accounts[0], c.story, results[i - 1]] for i, c in enumerate(cases[:MAX_CASES], 1)], size=7.5)
        if len(cases) > MAX_CASES:
            write(f"Показаны первые {MAX_CASES} дел из {len(cases)}.", 9)
    else:
        write("Схем с высоким риском не найдено.")

    risky = accounts.sort_values("risk_score", ascending=False).head(MAX_ACCOUNTS)
    risky = risky[risky["risk_score"] >= 40]
    if len(risky):
        section("Самые рискованные счета")
        table((25, 15, 150), ("LEFT", "RIGHT", "LEFT"), ["Счёт", "Риск", "Главная причина"],
              [[r.account, r.risk_score, r.reasons[0] if r.reasons else ""] for r in risky.itertuples()], size=7.5)

    write("Риск-скор показывает, что проверить первым. Он не доказывает мошенничество и не может быть "
          "основанием обвинить человека или заморозить деньги. Решение принимает человек.", 9, color="#596780")
    return bytes(pdf.output())
