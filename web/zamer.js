// Замер «вручную против Outflow»: задание, секундомер и таблица результатов.
// Всё хранится только в этом браузере. Итог появляется, когда оба задания прошли хотя бы три человека не из команды.
"use strict";
const LIMIT = 10 * 60 * 1000, ENOUGH = 3, KEY = "outflow-zamer";
// Две похожие цепочки из data/transactions.csv: по 5 счетов, 4 перевода и больше 700 000 ₸. Ответы сверяет tests/test_zamer.py
const CHAINS = {
  A: { days: "с 14 по 17 ноября 2026 года", from: "2026-11-14", to: "2026-11-17", answer: ["ACC0214", "ACC0127", "ACC0108", "ACC0216", "ACC0060"] },
  B: { days: "с 26 по 29 ноября 2026 года", from: "2026-11-26", to: "2026-11-29", answer: ["ACC0207", "ACC0200", "ACC0052", "ACC0192", "ACC0055"] },
};
const TOOLS = { excel: "Excel", site: "Сайт" };
// Кто с чего начинает и где какая цепочка: чередуем, чтобы ни порядок, ни сама цепочка не помогали одной из сторон
const ORDERS = [
  [["excel", "A"], ["site", "B"]],
  [["site", "A"], ["excel", "B"]],
  [["excel", "B"], ["site", "A"]],
  [["site", "B"], ["excel", "A"]],
];

const main = document.getElementById("main");
let people = [], saved = true, ticking = 0, erasing = false;

function h(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props || {})) {
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (value === true) node.setAttribute(name, "");
    else if (value !== false && value != null) node.setAttribute(name, value);
  }
  node.append(...children.flat().filter(child => child != null && child !== false));
  return node;
}
function load() {
  try { people = JSON.parse(localStorage.getItem(KEY)) || []; } catch (error) { people = []; }
  if (!Array.isArray(people)) people = [];
}
function save() {
  try { localStorage.setItem(KEY, JSON.stringify(people)); saved = true; } catch (error) { saved = false; }
}
const clock = ms => { const s = Math.floor(ms / 1000); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
const plural = (n, one, few, many) => n % 10 === 1 && n % 100 !== 11 ? one : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? few : many;
const finished = person => person.done.length === 2;
const active = () => people.find(person => !finished(person) && !person.left);

// «ACC0214», «асс 214» и просто «214» считаем одним и тем же счётом
function accounts(text) {
  const named = [...text.matchAll(/[a-zа-я]+\s*0*(\d{1,4})(?!\d)/gi)], found = named.length ? named : [...text.matchAll(/(?<!\d)0*(\d{1,4})(?!\d)/g)];
  return found.map(one => "ACC" + one[1].padStart(4, "0"));
}
function nextOrder(trial) {
  const used = ORDERS.map((_, i) => people.filter(person => person.order === i && person.trial === trial && !person.left).length);
  return used.indexOf(Math.min(...used));
}

function finish(person, end) {
  const [tool, chain] = ORDERS[person.order][person.done.length], ms = Date.now() - person.started;
  if (ms >= LIMIT) end = "timeout";
  const answer = accounts(person.draft || "");
  person.done.push({ tool, chain, end, answer, started: new Date(person.started).toISOString(), ms: Math.min(ms, LIMIT),
    ok: end === "answer" && answer.join() === CHAINS[chain].answer.join() });
  delete person.started; delete person.draft;
  save(); render();
}

// Неудача хуже любого времени: в медиане она стоит после всех, кто нашёл цепочку
function total(list, tool) {
  const times = list.map(person => person.done.find(one => one.tool === tool)).map(one => one.ok ? one.ms : Infinity).sort((a, b) => a - b);
  const half = times.length / 2, median = times.length % 2 ? times[Math.floor(half)] : (times[half - 1] + times[half]) / 2;
  return { ok: times.filter(Number.isFinite).length, median };
}
function phrase(count, excel, site) {
  const one = (name, { ok, median }) => `${name} цепочку верно нашли ${ok} из ${count}, ` + (Number.isFinite(median) ? `медианное время ${clock(median)}.` : "медианы времени нет: не справилась половина или больше.");
  return `Наш небольшой замер: ${count} ${plural(count, "человек", "человека", "человек")} не из команды, предел 10 минут на задание. ${one("В Excel", excel)} ${one("На сайте", site)}`;
}

const ENDS = { gaveup: "сдался", timeout: "не нашёл за 10 минут" };
function cell(one) {
  if (!one) return h("td", null, "–");
  const result = one.ok ? "верно" : one.end === "answer" ? "неверно" : ENDS[one.end];
  return h("td", null, `${clock(one.ms)}, ${result}`, one.answer.length && !one.ok ? h("small", null, "ответ: " + one.answer.join(" → ")) : null);
}
const kind = person => person.trial ? "проба, не в итоге" : person.left ? "ушёл, не в итоге" : finished(person) ? "в итоге" : "идёт";

function download() {
  const safe = text => `"${(/^[=+\-@\t\r]/.test(text) ? "'" : "") + String(text).replace(/"/g, '""')}"`;
  const rows = [["Участник", "Учитывается", "Задание", "Способ", "Дни", "Начало (UTC)", "Время, сек", "Время", "Результат", "Ответ", "Верный ответ"]];
  for (const person of people) person.done.forEach((one, i) => rows.push([person.name, kind(person), i + 1, TOOLS[one.tool], CHAINS[one.chain].days, one.started,
    Math.round(one.ms / 1000), clock(one.ms), one.ok ? "верно" : one.end === "answer" ? "неверно" : ENDS[one.end], one.answer.join(" "), CHAINS[one.chain].answer.join(" ")]));
  const url = URL.createObjectURL(new Blob(["\ufeff" + rows.map(row => row.map(value => safe(String(value))).join(";")).join("\r\n")], { type: "text/csv" }));
  h("a", { href: url, download: "zamer-outflow.csv" }).click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function results() {
  const list = people.filter(person => finished(person) && !person.trial), excel = total(list, "excel"), site = total(list, "site");
  const box = (name, { ok, median }) => h("div", { class: "box" }, name, h("b", null, Number.isFinite(median) ? clock(median) : "–"), h("span", { class: "mute" }, `${Number.isFinite(median) ? "медианное время" : "не справилась половина или больше"}. Верно нашли ${ok} из ${list.length}`));
  return h("section", null, h("h2", null, "Результаты"),
    list.length < ENOUGH ? h("p", { class: "mute" }, `Итога пока нет: оба задания прошли ${list.length} из ${ENOUGH} человек, которые нужны как минимум. Лучше собрать 4 или 5.`)
      : [h("div", { class: "pair" }, box("В Excel", excel), box("На сайте", site)), h("p", { class: "phrase" }, phrase(list.length, excel, site))],
    people.length ? [h("div", { class: "scroll" }, h("table", null,
      h("thead", null, h("tr", null, ["Участник", "Первым было", "Excel", "Сайт", "Учёт"].map(name => h("th", { scope: "col" }, name)))),
      h("tbody", null, people.map(person => h("tr", null, h("td", null, person.name), h("td", null, TOOLS[ORDERS[person.order][0][0]]),
        cell(person.done.find(one => one.tool === "excel")), cell(person.done.find(one => one.tool === "site")), h("td", null, kind(person))))))),
      h("div", { class: "row" }, h("button", { type: "button", class: "btn", onclick: download }, "Скачать таблицу"),
        erasing ? [h("span", null, "Удалить все записи? Вернуть их не получится."), h("button", { type: "button", class: "btn quiet", onclick: () => { people = []; erasing = false; save(); render(); } }, "Да, удалить"), h("button", { type: "button", class: "btn quiet", onclick: () => { erasing = false; render(); } }, "Оставить")]
          : h("button", { type: "button", class: "btn quiet", onclick: () => { erasing = true; render(); } }, "Удалить всё"))] : null);
}

function start() {
  const name = h("input", { class: "field", name: "name", maxlength: 40, autocomplete: "off", placeholder: `Участник ${people.length + 1}` });
  const choice = (value, text, checked) => h("label", null, h("input", { type: "radio", name: "kind", value, checked }), text);
  const form = h("form", { class: "box", onsubmit: event => {
    event.preventDefault();
    const trial = new FormData(form).get("kind") === "trial";
    people.push({ name: name.value.trim() || name.placeholder, trial, order: nextOrder(trial), done: [] });
    save(); render();
  } }, h("label", null, "Имя или номер участника", name),
    h("div", { class: "kinds" }, choice("real", "Человек не из команды", true), choice("trial", "Проба, в итог не входит", false)),
    h("div", { class: "row" }, h("button", { class: "btn" }, "Начать с этим участником")));
  return [h("h1", null, "Вручную против Outflow"),
    h("p", { class: "lead" }, "Каждый участник ищет две похожие цепочки переводов: одну в Excel, другую на сайте. Страница сама решает, что будет первым, засекает время и проверяет ответ."),
    h("section", null, h("h2", null, "Новый участник"), form), results(), guide()];
}

function guide() {
  return h("section", null, h("h2", null, "Как провести"), h("ol", null, [
    "Позовите 3–5 человек не из команды, лучше 4: тогда порядок и цепочки распределятся поровну. Они не должны видеть чужие попытки и знать ответы.",
    "Сначала пройдите замер сами с отметкой «Проба», чтобы всё проверить.",
    "Проводите весь замер на одном ноутбуке и в одном браузере: записи хранятся только здесь. На сайте должен быть открыт пример, а не свой файл. Кнопки «Ваш вывод» в «Делах» не нажимайте: следующий участник увидит отметку.",
    "Перед каждым заданием дайте участнику 2 минуты освоиться: в Excel показать фильтр и сортировку, на сайте пройти «Гид». Ответ и место, где искать, не подсказывайте.",
    "Когда участник готов, нажмите «Открыть задание». Пока идёт время, не помогайте, даже если он запутался.",
    "Записывается первый ответ. Ошибки, «сдаюсь» и 10 минут без ответа тоже остаются в таблице. Не убирайте неудобные результаты.",
    "В конце скачайте таблицу и сохраните её: жюри может попросить показать.",
  ].map(text => h("li", null, text))));
}

function task(person) {
  const number = person.done.length, [tool, chain] = ORDERS[person.order][number], where = tool === "excel" ? "в Excel" : "на сайте";
  const last = number ? h("p", { class: "mute" }, "Первый ответ записан. Результат появится в таблице после второго задания.") : null;
  const open = tool === "excel" ? h("a", { class: "btn quiet", href: "zamer.xlsx", download: true }, "Скачать файл для Excel") : h("a", { class: "btn quiet", href: "./", target: "_blank" }, "Открыть сайт");
  const title = h("h1", null, `Задание ${number + 1} из 2: ${where}`);
  if (!person.started) return [h("p", { class: "mute" }, person.name + (person.trial ? " (проба)" : "")), title, last,
    h("section", { class: "box" }, h("p", null, tool === "excel" ? "Откройте файл с переводами и за 2 минуты освойтесь: попробуйте фильтр и сортировку. Сайтом в этом задании пользоваться нельзя."
      : "Откройте сайт и за 2 минуты освойтесь: нажмите «Гид по сайту». Файлом Excel в этом задании пользоваться нельзя."),
      h("p", { class: "mute" }, "Задание откроется вместе с секундомером. На него есть 10 минут."),
      h("div", { class: "row" }, open, h("button", { type: "button", class: "btn", onclick: () => { person.started = Date.now(); person.draft = ""; save(); render(); } }, "Открыть задание"))),
    h("div", { class: "row" }, h("button", { type: "button", class: "linkish", onclick: () => { person.left = true; save(); render(); } }, "Участник ушёл, закончить без этого задания"))];

  const time = h("div", { class: "clock", role: "timer" }), wrong = h("p", { class: "wrong", role: "alert" });
  const field = h("input", { class: "field", name: "answer", autocomplete: "off", spellcheck: "false", placeholder: "Номера счетов через пробел", oninput: () => { person.draft = field.value; save(); } });
  field.value = person.draft || "";
  const tick = () => { const ms = Date.now() - person.started; if (ms >= LIMIT) finish(person, "timeout"); else time.textContent = clock(ms); };
  ticking = setInterval(tick, 250);
  time.textContent = clock(Math.min(LIMIT, Date.now() - person.started));
  return [h("div", { class: "clock-row" }, h("div", null, h("p", { class: "mute" }, person.name + (person.trial ? " (проба)" : "")), title), time),
    h("p", { class: "task" }, `В файле за дни ${CHAINS[chain].days} есть цепочка: больше 700\u00a0000\u00a0₸ быстро прошли через несколько счетов. Каждый счёт получал деньги и меньше чем через час отправлял почти всё дальше. Назовите все счета цепочки по порядку: от первого отправителя до последнего получателя.`),
    h("form", { class: "box", onsubmit: event => {
      event.preventDefault();
      if (accounts(field.value).length < 2) { wrong.textContent = "Напишите счета цепочки по порядку, например: ACC0001 ACC0002."; field.focus(); return; }
      finish(person, "answer");
    } }, h("label", null, "Счета по порядку", field), wrong,
      h("div", { class: "row" }, h("button", { class: "btn" }, "Готово"), open, h("button", { type: "button", class: "btn quiet", onclick: () => finish(person, "gaveup") }, "Сдаюсь")))];
}

function render() {
  clearInterval(ticking);
  let person = active();
  if (person && person.started && Date.now() - person.started >= LIMIT) return finish(person, "timeout");   // страницу закрывали, а время вышло
  main.replaceChildren(h("div", { class: "wrap" }, saved ? null : h("p", { class: "wrong", role: "alert" }, "Браузер не даёт сохранять записи. Откройте страницу в обычном окне, иначе после обновления всё пропадёт."),
    ...(person ? task(person) : start()).flat().filter(Boolean)));
}
addEventListener("storage", event => { if (event.key === KEY || event.key === null) { load(); render(); } });
load(); save(); render();
