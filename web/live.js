// Раздел «Успели бы остановить?»: проигрываем файл так, будто переводы идут прямо сейчас. Сигналы считает сервер, и правила при этом не видят будущего.
"use strict";

const LIVE_MONTH = 25, LIVE_HOLD = 1.8, LIVE_SHORT = 0.5;   // секунд: на весь файл, пауза на схеме и на одиночной операции

function livePage() {
  const stage = h("div", {}, h("p", { class: "loading", role: "status" }, "Готовлю повтор…")), mine = drawing;
  api("live").then(data => { if (mine === drawing) stage.replaceChildren(...[liveVerdict(data), liveStage(data)].filter(Boolean)); }).catch(error => stage.replaceChildren(h("p", {}, error.message)));
  return h("section", { class: "page live" }, h("div", { class: "wrap" },
    pageHead("Успели бы остановить?", h("p", { class: "lead" }, "Это как повтор матча. Переводы из файла идут заново по порядку, и видно, когда Outflow поднял бы тревогу. Система при этом не знает, что будет дальше."), null), stage));
}

// Сразу главный ответ: в скольких делах сигнал пришёл вовремя и сколько денег ещё не ушло. Ниже можно посмотреть, как это было
function liveVerdict(data) {
  const signals = new Map(data.signals.map(one => [one.key, one])), early = data.signals.filter(one => one.early), { cases } = state;
  if (!data.complete || !early.length) return null;
  const all = cases.reduce((sum, item) => sum + item.amount, 0), saved = early.reduce((sum, one) => sum + one.saved, 0), late = cases.length - early.length;
  const top = Math.sqrt(Math.max(...cases.map(item => item.amount)));
  const order = [...cases].sort((a, b) => (signals.get(b.key)?.saved || 0) - (signals.get(a.key)?.saved || 0) || b.amount - a.amount);
  return h("section", { class: "card live-verdict" },
    h("div", {}, h("h2", {}, "Успел бы банк остановить деньги?"),
      h("p", { class: "live-score" }, `Да, в ${early.length} из ${plural(cases.length, "дела", "дел", "дел")}`),
      h("p", {}, `Сигнал пришёл, пока ушли не все деньги. Так можно было остановить ${money(saved)} из ${money(all)}.`),
      late ? h("p", { class: "mute small-text" }, `В остальных делах, их ${late}, сигнал пришёл с последним переводом или его не было.`) : null),
    h("div", {}, h("div", { class: "live-bars", role: "group", "aria-label": "Дела: сколько денег можно было остановить" }, order.map(item => {
      const kept = Math.min(signals.get(item.key)?.saved || 0, item.amount), text = `${item.kind}, ${money(item.amount)}: ${kept ? `можно было остановить ${money(kept)}` : "сигнал пришёл поздно"}`;
      return h("a", { href: "#cases/" + encodeURIComponent(item.key), title: text, "aria-label": text, style: `height:${Math.round(18 + 82 * Math.sqrt(item.amount) / top)}%` }, h("i", { style: `height:${Math.round(kept / item.amount * 100)}%` }));
    })), h("ul", { class: "live-legend" }, h("li", {}, h("i", { class: "hot" }), "можно было остановить"), h("li", {}, h("i", { class: "gone" }), "уже ушло"), h("li", {}, "Столбик это дело, нажмите на него"))));
}

function liveStage(data) {
  const stamp = text => Date.parse(text + "Z"), rows = [...state.transactions].sort((a, b) => a.timestamp.localeCompare(b.timestamp));
  const events = [...data.signals.map(one => ({ ...one, real: true })), ...data.extra.map(one => ({ ...one, real: false }))].sort((a, b) => a.time.localeCompare(b.time)).map(one => ({ ...one, at: stamp(one.time) }));
  const first = stamp(rows[0].timestamp), last = Math.max(first + 1, stamp(rows.at(-1).timestamp)), span = last - first;
  const times = rows.map(row => stamp(row.timestamp)), top = Math.log(Math.max(...rows.map(row => row.amount))), low = Math.log(Math.max(1, Math.min(...rows.map(row => row.amount))));
  let at = first, passed = 0, playing = false, hold = 0, before = 0, colors = null, fired = -9;   // passed: сколько событий уже прозвучало

  const canvas = h("canvas", { "aria-hidden": "true" }), pen = canvas.getContext("2d"), field = h("div", { class: "live-field" }, canvas);
  const clock = h("b", { class: "live-clock" }), seen = h("b"), alarms = h("b"), saved = h("b", { class: "live-money" });
  const card = h("div", { class: "live-card", "aria-live": "polite" }), feed = h("ol", { class: "live-feed" });
  const slider = h("input", { type: "range", min: 0, max: 1000, value: 0, "aria-label": "Время в файле", oninput: () => { const goal = first + span * slider.value / 1000; stop(); hold = 0; seek(goal); } });
  const play = h("button", { type: "button", class: "btn", onclick: () => (playing ? stop() : start()) }), next = h("button", { type: "button", class: "btn quiet", onclick: () => { stop(); hold = 0; if (events[passed]) seek(events[passed].at); } }, "К следующему сигналу");
  const legend = h("ul", { class: "live-legend" }, [["", "серая точка: обычный перевод, чем выше, тем больше сумма"], ["hot", "красная: сигнал, пора проверить"], ["extra", "жёлтая: лишняя тревога"], ["later", "бледная: перевода ещё не было"]].map(([kind, text]) => h("li", {}, h("i", { class: kind }), text)));
  const box = h("div", { class: "live-box" },
    h("div", { class: "live-top" }, clock,
      h("dl", {}, h("div", {}, h("dt", {}, "Прошло переводов"), h("dd", {}, seen)), h("div", {}, h("dt", {}, "Сигналов"), h("dd", {}, alarms)),
        h("div", { class: "wide" }, h("dt", {}, "Можно было успеть остановить"), h("dd", {}, saved)))),
    field, legend, h("div", { class: "live-controls" }, play, next, slider),
    h("div", { class: "live-bottom" }, card, h("div", {}, h("h3", {}, "Сигналы, новые сверху"), feed)),
    h("p", { class: "small-text mute" }, "«Можно было успеть остановить» это деньги, которые в момент сигнала ещё лежали на счетах схемы или ещё не были отправлены. Считаем только схемы, где после сигнала были другие переводы. Остановить перевод может только сотрудник банка."));

  function eventCard(event) {
    if (!event) return [h("h3", {}, "Как пользоваться"), h("ol", { class: "live-how" }, h("li", {}, "Нажмите «Начать повтор». Месяц пройдёт за минуту."), h("li", {}, "На каждом сигнале повтор сам остановится на пару секунд. Здесь появится, что случилось и что спросить у клиента."), h("li", {}, "Нажмите «Пауза» и «Открыть дело», чтобы разобраться подробно."))];
    if (!event.real) return [h("h3", {}, "Лишняя тревога"), h("p", {}, `${event.account}, ${money(event.amount)}. ${event.text}`), h("p", {}, h("a", { class: "linkish", href: "#risks" }, `Операция ${event.tx}`))];
    return [h("div", { class: "row" }, badge(event.risk), h("h3", {}, event.kind)), h("p", { class: "mute" }, `${event.account}, ${money(event.amount)}`), signalLine(event), h("p", {}, event.text), h("p", {}, h("b", {}, "Что сделать. "), event.ask), h("p", {}, h("a", { class: "linkish", href: "#cases/" + encodeURIComponent(event.key) }, "Открыть дело"))].filter(Boolean);
  }
  function tell() {
    const gone = events.slice(0, passed), now = gone.at(-1);
    card.className = "live-card" + (now ? now.real ? " hot" : " extra" : "");
    card.replaceChildren(...eventCard(now));
    feed.replaceChildren(...gone.slice(0, -1).reverse().map(one => h("li", {}, h("span", { class: "mute" }, `${day(one.time).slice(0, 5)}, ${one.time.slice(11, 16)}`), one.real ? h("a", { class: "linkish", href: "#cases/" + encodeURIComponent(one.key) }, one.kind) : h("span", {}, "Лишняя тревога"), h("span", { class: "sum" }, one.saved ? money(one.saved) : ""))));
    if (gone.length < 2) feed.replaceChildren(h("li", { class: "mute" }, "Прошлые сигналы будут здесь."));
    alarms.textContent = String(gone.length);
    saved.textContent = money(gone.reduce((sum, one) => sum + (one.saved || 0), 0));
  }
  function seek(moment) {
    at = clamp(moment, first, last);
    const count = events.filter(one => one.at <= at).length;
    if (count !== passed) { passed = count; fired = performance.now(); tell(); }
    draw();
  }
  function labels() {
    const text = new Date(at).toISOString();
    clock.textContent = `${day(text).slice(0, 5)} ${text.slice(11, 16)}`;
    seen.textContent = number(times.filter(time => time <= at).length);
    slider.value = Math.round((at - first) / span * 1000);
    slider.setAttribute("aria-valuetext", moment(text));
    play.textContent = playing ? "Пауза" : at >= last ? "Ещё раз" : at > first ? "Дальше" : "Начать повтор";
    next.disabled = passed >= events.length;
  }
  function draw() {
    labels();
    const scale = Math.min(devicePixelRatio || 1, 2), w = field.clientWidth, tall = field.clientHeight;
    if (!w) return;
    if (canvas.width !== Math.round(w * scale) || canvas.height !== Math.round(tall * scale)) { canvas.width = Math.round(w * scale); canvas.height = Math.round(tall * scale); }
    colors ??= paint(field);
    pen.setTransform(scale, 0, 0, scale, 0, 0); pen.clearRect(0, 0, w, tall);
    const x = time => 14 + (time - first) / span * (w - 28), y = amount => tall - 34 - (Math.log(Math.max(1, amount)) - low) / Math.max(0.1, top - low) * (tall - 60);
    pen.font = "14px Onest, sans-serif"; pen.fillStyle = colors.mute; pen.textAlign = "center";
    const week = 7 * 864e5, step = Math.max(week, Math.ceil(span / 5 / week) * week);
    for (let mark = first; mark <= last; mark += step) pen.fillText(day(new Date(mark).toISOString()).slice(0, 5), clamp(x(mark), 28, w - 28), tall - 8);
    pen.textAlign = "left";
    for (const [value, name] of [[1e3, "1 000 ₸"], [1e4, "10 000 ₸"], [1e5, "100 000 ₸"], [1e6, "1 млн ₸"]]) {
      const line = y(value);
      if (line < 14 || line > tall - 40) continue;
      pen.globalAlpha = 0.25; pen.strokeStyle = colors.edge; pen.lineWidth = 1; pen.beginPath(); pen.moveTo(0, line); pen.lineTo(w, line); pen.stroke();
      pen.globalAlpha = 0.9; pen.fillText(name, 22, line - 5);
    }
    rows.forEach((row, i) => {
      const come = times[i] <= at;
      pen.globalAlpha = come ? 0.75 : 0.14; pen.fillStyle = colors.mute;
      pen.beginPath(); pen.arc(x(times[i]), y(row.amount), 2, 0, 7); pen.fill();
    });
    pen.globalAlpha = 1;
    const beat = calmMotion.matches ? 1 : clamp((performance.now() - fired) / 900);
    events.slice(0, passed).forEach((one, i) => {
      const fresh = i === passed - 1, color = one.real ? colors.red : colors.amber, px = x(one.at), py = y(one.amount);
      pen.strokeStyle = pen.fillStyle = color; pen.lineWidth = fresh ? 2.5 : 1; pen.globalAlpha = fresh ? 1 : 0.55;
      pen.beginPath(); pen.moveTo(px, tall - 28); pen.lineTo(px, py); pen.stroke();
      pen.beginPath(); pen.arc(px, py, fresh ? 7 : 4, 0, 7); pen.fill();
      if (fresh && beat < 1) { pen.globalAlpha = 1 - beat; pen.beginPath(); pen.arc(px, py, 7 + settle(beat) * 46, 0, 7); pen.stroke(); }
    });
    pen.globalAlpha = 1; pen.strokeStyle = colors.ink; pen.lineWidth = 1.5;
    pen.beginPath(); pen.moveTo(x(at), 6); pen.lineTo(x(at), tall - 28); pen.stroke();
  }
  function frame(now) {
    if (!playing || !box.isConnected) return;
    const part = Math.min(0.1, (now - before) / 1000); before = now;
    if (hold > 0) { hold -= part; draw(); } else {
      const goal = at + span / LIVE_MONTH * part, event = events[passed];
      // У сигнала останавливаемся: иначе три схемы одного дня промелькнут за полсекунды
      if (event && event.at <= goal) { seek(event.at); hold = event.steps > 1 ? LIVE_HOLD : LIVE_SHORT; } else seek(goal);
      if (at >= last && hold <= 0) return stop();
    }
    requestAnimationFrame(frame);
  }
  function start() { if (at >= last) { hold = 0; seek(first); } playing = true; before = performance.now(); labels(); requestAnimationFrame(frame); }
  function stop() { playing = false; draw(); }
  new ResizeObserver(draw).observe(field);
  addEventListener("recolor", function recolor() { if (!box.isConnected) return removeEventListener("recolor", recolor); colors = null; draw(); });
  tell(); labels();
  if (!data.complete) box.append(h("p", { class: "small-text mute" }, "Файл большой, поэтому показаны не все сигналы."));
  return box;
}
