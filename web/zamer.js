// Замер «вручную против Outflow»: задание, секундомер и таблица результатов.
// Всё хранится только в этом браузере. Итог появляется, когда оба задания прошли хотя бы три человека не из команды.
"use strict";
const LIMIT = 10 * 60 * 1000, ENOUGH = 3, LINKS = 8;   // в прежних записях было другое задание, их не смешиваем
// zamer.html?n=2 – личная ссылка для замера по видеосвязи: человек проходит всё у себя, а номер решает, с чего он начнёт
const NUMBER = Number(/^[1-8]$/.exec(new URLSearchParams(location.search).get("n") || "")), KEY = "outflow-zamer-2" + (NUMBER ? "-n" + NUMBER : "");   // личные записи с общими не мешаем
// Две смены аналитика из data/transactions.csv: по 6 дней, по 212 переводов и по 3 цепочки. Ответы сверяет tests/test_zamer.py
// Сумму и число цепочек участнику не говорим: иначе в Excel хватило бы сортировки
const SHIFTS = {
  A: { days: "с 13 по 18 ноября 2026 года", from: "2026-11-13", to: "2026-11-18", answers: [
    ["ACC0071", "ACC0144", "ACC0066", "ACC0071"],
    ["ACC0214", "ACC0127", "ACC0108", "ACC0216", "ACC0060"],
    ["ACC0054", "ACC0141", "ACC0023", "ACC0150", "ACC0197", "ACC0177"],
  ] },
  B: { days: "с 19 по 24 ноября 2026 года", from: "2026-11-19", to: "2026-11-24", answers: [
    ["ACC0076", "ACC0193", "ACC0073", "ACC0229", "ACC0164"],
    ["ACC0158", "ACC0148", "ACC0162", "ACC0218", "ACC0012", "ACC0093"],
    ["ACC0188", "ACC0007", "ACC0018", "ACC0005", "ACC0188"],
  ] },
};
const ALL = 3;   // цепочек в каждой смене
const TOOLS = { excel: "Excel", site: "Сайт" };
// Кто с чего начинает и где какая смена: чередуем, чтобы ни порядок, ни сама смена не помогали одной из сторон
const ORDERS = [
  [["excel", "A"], ["site", "B"]],
  [["site", "A"], ["excel", "B"]],
  [["excel", "B"], ["site", "A"]],
  [["site", "B"], ["excel", "A"]],
];

const main = document.getElementById("main");
let people = [], saved = true, ticking = 0, erasing = false, added = "";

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
// Цепочка засчитана, если её счета названы подряд и по порядку. В кольце последний счёт можно не повторять
function foundIn(answer, shift) {
  const said = ` ${answer.join(" ")} `;
  return SHIFTS[shift].answers.filter(chain => {
    const ring = chain[0] === chain.at(-1);
    return said.includes(` ${(ring ? chain.slice(0, -1) : chain).join(" ")} `);
  }).length;
}
function nextOrder(trial) {
  const used = ORDERS.map((_, i) => people.filter(person => person.order === i && person.trial === trial && !person.left).length);
  return used.indexOf(Math.min(...used));
}

function finish(person, end) {
  const [tool, chain] = ORDERS[person.order][person.done.length], ms = Date.now() - person.started;
  if (ms >= LIMIT) end = "timeout";   // что успели записать, тоже считаем
  const answer = accounts(person.draft || "");
  person.done.push({ tool, chain, end, answer, started: new Date(person.started).toISOString(), ms: Math.min(ms, LIMIT), found: foundIn(answer, chain) });
  delete person.started; delete person.draft;
  save(); render();
}

// Кто нашёл не все цепочки, в медиане времени стоит после всех, кто нашёл все
function total(list, tool) {
  const tries = list.map(person => person.done.find(one => one.tool === tool));
  const times = tries.map(one => one.found === ALL ? one.ms : Infinity).sort((a, b) => a - b);
  const half = times.length / 2, median = times.length % 2 ? times[Math.floor(half)] : (times[half - 1] + times[half]) / 2;
  return { found: tries.reduce((sum, one) => sum + one.found, 0), all: times.filter(Number.isFinite).length, median };
}
function phrase(count, excel, site) {
  const one = (name, { found, all, median }) => `${name} нашли ${found} из ${count * ALL} цепочек, сразу все ${ALL} нашли ${all} из ${count} человек` + (Number.isFinite(median) ? `, медианное время ${clock(median)}.` : ".");
  return `Наш небольшой замер на учебных данных: ${count} ${plural(count, "человек", "человека", "человек")} не из команды, по 10 минут на задание. ${one("В Excel", excel)} ${one("На сайте", site)}`;
}

const ENDS = { answer: "закончил сам", timeout: "вышло время" };
function cell(one) {
  if (!one) return h("td", null, "–");
  return h("td", null, `${one.found} из ${ALL}, ${clock(one.ms)}`, one.found < ALL ? h("small", null, one.answer.length ? "ответ: " + one.answer.join(" ") : "ничего не записано") : null);
}
const kind = person => person.trial ? "проба, не в итоге" : person.left ? "ушёл, не в итоге" : finished(person) ? "в итоге" : "идёт";

function download() {
  const safe = text => `"${(/^[=+\-@\t\r]/.test(text) ? "'" : "") + String(text).replace(/"/g, '""')}"`;
  const rows = [["Участник", "Учитывается", "Задание", "Способ", "Дни", "Начало (UTC)", "Время, сек", "Время", "Как закончил", "Найдено цепочек", "Всего цепочек", "Ответ", "Верные цепочки"]];
  for (const person of people) person.done.forEach((one, i) => rows.push([person.name, kind(person), i + 1, TOOLS[one.tool], SHIFTS[one.chain].days, one.started,
    Math.round(one.ms / 1000), clock(one.ms), ENDS[one.end], one.found, ALL, one.answer.join(" "), SHIFTS[one.chain].answers.map(chain => chain.join(" ")).join(" | ")]));
  const url = URL.createObjectURL(new Blob(["\ufeff" + rows.map(row => row.map(value => safe(String(value))).join(";")).join("\r\n")], { type: "text/csv" }));
  h("a", { href: url, download: "zamer-outflow.csv" }).click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// Таблицы, которые прислали участники, складываем в общую. Найденное считаем заново по ответу, а не верим числу в файле
function cells(text) {
  const rows = [[""]];
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const sign = text[i], row = rows.at(-1);
    if (quoted) { if (sign !== '"') row[row.length - 1] += sign; else if (text[i + 1] === '"') { row[row.length - 1] += sign; i++; } else quoted = false; }
    else if (sign === '"') quoted = true;
    else if (sign === ";") row.push("");
    else if (sign === "\n") rows.push([""]);
    else if (sign !== "\r") row[row.length - 1] += sign;
  }
  return rows.filter(row => row.length > 1);
}
function parse(buffer) {
  let text;
  try { text = new TextDecoder("utf-8", { fatal: true }).decode(buffer); } catch (error) { text = new TextDecoder("windows-1251").decode(buffer); }   // таблицу пересохранили в русском Excel
  const [head = [], ...rows] = cells(text), list = [];
  const key = (names, name) => Object.keys(names).find(one => names[one] === name);
  for (const row of rows) {
    const get = name => row[head.indexOf(name)] || "", days = get("Дни"), ms = Number(get("Время, сек")) * 1000;
    const one = { tool: key(TOOLS, get("Способ")), chain: Object.keys(SHIFTS).find(name => SHIFTS[name].days === days), end: key(ENDS, get("Как закончил")), answer: accounts(get("Ответ")), started: get("Начало (UTC)"), ms };
    if (!one.tool || !one.chain || !one.end || !one.started || !(ms >= 0 && ms <= LIMIT)) return null;
    one.found = foundIn(one.answer, one.chain);
    if (get("Задание") === "1") list.push({ name: get("Участник").replace(/^'(?=[=+\-@])/, "").slice(0, 40), trial: get("Учитывается") === kind({ trial: true }), done: [one] });
    else if (list.length && list.at(-1).done.length === 1) list.at(-1).done.push(one);
    else return null;
  }
  for (const person of list) {
    person.order = ORDERS.findIndex(order => person.done.every((one, i) => order[i][0] === one.tool && order[i][1] === one.chain));
    if (person.order < 0) return null;
    if (!finished(person)) person.left = true;   // второго задания в файле нет, в итог такой человек не идёт
  }
  return list;
}
async function addTables(files) {
  const bad = [];
  let fresh = 0, known = 0;
  for (const file of files) {
    const list = parse(await file.arrayBuffer());
    if (!list || !list.length) { bad.push(file.name); continue; }
    for (const person of list) {
      const at = people.findIndex(one => one.done[0] && one.name === person.name && one.done[0].started === person.done[0].started);   // тот же человек: совпали имя и начало
      if (at < 0) { people.push(person); fresh++; }
      else if (people[at].done.length < person.done.length && people[at].left) { people[at] = person; fresh++; }
      else known++;
    }
  }
  added = `Добавлено участников: ${fresh}.` + (known ? ` Уже были в таблице: ${known}.` : "") + (bad.length ? ` Не подошли файлы: ${bad.join(", ")}. Нужна таблица, которую скачали на этой странице.` : "");
  save(); render();
}

function online() {
  const file = h("input", { type: "file", accept: ".csv,text/csv", multiple: true, hidden: true, onchange: () => addTables([...file.files]) });
  return h("section", null, h("h2", null, "По видеосвязи"),
    h("p", { class: "mute" }, "Каждому участнику своя ссылка по порядку: первому первая, второму вторая. Номер решает, с чего человек начнёт и какая смена ему достанется. Он проходит всё у себя с компьютера, показывает вам экран и присылает таблицу."),
    h("ol", { class: "links" }, Array.from({ length: LINKS }, (_, i) => {
      const link = new URL(`zamer.html?n=${i + 1}`, location.href).href;
      const copy = h("button", { type: "button", class: "linkish", onclick: async () => { try { await navigator.clipboard.writeText(link); copy.textContent = "Скопировано"; } catch (error) { copy.textContent = "Выделите ссылку и скопируйте сами"; } } }, "Скопировать");
      return h("li", null, h("a", { href: link, target: "_blank" }, link.replace(/^https?:\/\//, "")), " ", copy);
    })),
    h("div", { class: "row" }, h("button", { type: "button", class: "btn quiet", onclick: () => file.click() }, "Добавить присланные таблицы"), file, h("span", { role: "status" }, added)));
}

function results() {
  const list = people.filter(person => finished(person) && !person.trial), excel = total(list, "excel"), site = total(list, "site");
  const box = (name, { found, all, median }) => h("div", { class: "box" }, name, h("b", null, `${found} из ${list.length * ALL}`), h("span", { class: "mute" }, `цепочек нашли все вместе. Сразу все ${ALL} нашли ${all} из ${list.length} человек${Number.isFinite(median) ? `, медианное время ${clock(median)}` : ""}`));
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

// Личная страница участника: без записей команды, подсказок для ведущего и второй попытки
function personal() {
  const person = people.at(-1);
  if (person) return person.left && !person.done.length ? [h("h1", null, "Замер остановлен"), h("p", { class: "lead" }, "Ничего не записано. Спасибо, что попробовали!")]
    : [h("h1", null, "Спасибо, это всё"), h("p", { class: "lead" }, "Скачайте таблицу и отправьте её команде в чат. В ней имя, которое вы написали, время, ваши ответы и верные цепочки. До конца замера не пересылайте её другим участникам."),
      h("div", { class: "row" }, h("button", { type: "button", class: "btn", onclick: download }, "Скачать таблицу")),
      h("div", { class: "pair after" }, person.done.map(one => h("div", { class: "box" }, one.tool === "excel" ? "В Excel" : "На сайте", h("b", null, `${one.found} из ${ALL}`), h("span", { class: "mute" }, `цепочек, время ${clock(one.ms)}`))))];
  const name = h("input", { class: "field", name: "name", maxlength: 40, autocomplete: "off", placeholder: `Участник ${NUMBER}` });
  return [h("h1", null, "Вручную против Outflow"),
    h("p", { class: "lead" }, "Вы проверите переводы за две смены: одну в Excel, другую на сайте. На каждую есть до 10 минут. Данные учебные, настоящих клиентов в них нет."),
    h("section", null, h("form", { class: "box", onsubmit: event => {
      event.preventDefault();
      people.push({ name: name.value.trim() || name.placeholder, trial: false, order: (NUMBER - 1) % ORDERS.length, done: [] });
      save(); render();
    } }, h("label", null, "Имя, можно только номер", name), h("div", { class: "row" }, h("button", { class: "btn" }, "Начать")))),
    h("section", null, h("h2", null, "Перед началом"), h("ul", null, ["Нужен компьютер, где открываются файлы Excel.", "Покажите ведущему свой экран.", "Проверяем сайт, а не вас: не нашли цепочку, это тоже результат.", "До конца не закрывайте эту страницу."].map(text => h("li", null, text))))];
}

function start() {
  if (NUMBER) return personal();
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
    h("p", { class: "lead" }, "Каждый участник проверяет переводы за две смены: одну в Excel, другую на сайте. За 10 минут нужно найти как можно больше подозрительных цепочек. Страница сама решает, что будет первым, засекает время и считает найденное."),
    h("section", null, h("h2", null, "Новый участник"), form), online(), results(), guide()];
}

function guide() {
  return h("section", null, h("h2", null, "Как провести"), h("ol", null, [
    "Позовите 3–5 человек не из команды, лучше 4: тогда порядок и смены распределятся поровну. Они не должны видеть чужие попытки и знать ответы.",
    "Сначала пройдите замер сами с отметкой «Проба», чтобы всё проверить.",
    "Если участник рядом, проводите замер на одном ноутбуке и в одном браузере: записи хранятся только здесь. Если по видеосвязи, дайте личную ссылку, а присланную таблицу добавьте сюда. На сайте должен быть открыт пример, а не свой файл. Кнопки «Ваш вывод» в «Делах» не нажимайте: следующий участник увидит отметку.",
    "Перед каждым заданием дайте участнику 2 минуты освоиться: в Excel показать фильтр и сортировку, на сайте пройти «Гид». Ответ и место, где искать, не подсказывайте.",
    "Когда участник готов, нажмите «Открыть задание». Не помогайте и не говорите, сколько всего цепочек. Это можно сказать только после второго задания.",
    "Найденные цепочки участник записывает сразу. Через 10 минут страница сама посчитает всё, что записано. Не убирайте неудобные результаты.",
    "В конце скачайте таблицу и сохраните её: жюри может попросить показать.",
  ].map(text => h("li", null, text))));
}

function task(person) {
  const number = person.done.length, [tool, chain] = ORDERS[person.order][number], where = tool === "excel" ? "в Excel" : "на сайте";
  const last = number ? h("p", { class: "mute" }, "Первое задание записано. Результат появится в таблице после второго.") : null;
  const open = tool === "excel" ? h("a", { class: "btn quiet", href: "zamer.xlsx", download: true }, "Скачать файл для Excel") : h("a", { class: "btn quiet", href: "./", target: "_blank" }, "Открыть сайт");
  const title = h("h1", null, `Задание ${number + 1} из 2: ${where}`);
  if (!person.started) return [h("p", { class: "mute" }, person.name + (person.trial ? " (проба)" : "")), title, last,
    h("section", { class: "box" }, h("p", null, tool === "excel" ? "Откройте файл с переводами и за 2 минуты освойтесь: попробуйте фильтр и сортировку. Сайтом в этом задании пользоваться нельзя."
      : "Откройте сайт и за 2 минуты освойтесь: нажмите «Гид по сайту». Файлом Excel в этом задании пользоваться нельзя."),
      h("p", { class: "mute" }, "Задание откроется вместе с секундомером. На него есть 10 минут."),
      h("div", { class: "row" }, open, h("button", { type: "button", class: "btn", onclick: () => { person.started = Date.now(); person.draft = ""; save(); render(); } }, "Открыть задание"))),
    h("div", { class: "row" }, h("button", { type: "button", class: "linkish", onclick: () => { person.left = true; save(); render(); } }, "Участник ушёл, закончить без этого задания"))];

  let sure = false;
  const time = h("div", { class: "clock", role: "timer" }), wrong = h("p", { class: "wrong", role: "alert" });
  const field = h("textarea", { class: "field", name: "answer", rows: 5, autocomplete: "off", spellcheck: "false", placeholder: "Одна цепочка на строку, номера счетов через пробел", oninput: () => { person.draft = field.value; save(); } });
  field.value = person.draft || "";
  const tick = () => { const ms = Date.now() - person.started; if (ms >= LIMIT) finish(person, "timeout"); else time.textContent = clock(ms); };
  ticking = setInterval(tick, 250);
  time.textContent = clock(Math.min(LIMIT, Date.now() - person.started));
  return [h("div", { class: "clock-row" }, h("div", null, h("p", { class: "mute" }, person.name + (person.trial ? " (проба)" : "")), title), time),
    h("p", { class: "task" }, `Вы аналитик банка и проверяете переводы ${SHIFTS[chain].days}. Найдите как можно больше цепочек: деньги в один день прошли подряд через несколько счетов, хотя бы три перевода. Каждый счёт получал деньги и почти всё отправлял дальше. Последний счёт может совпасть с первым.`),
    h("p", { class: "mute" }, "Каждую цепочку записывайте с новой строки: все счета по порядку, от первого отправителя до последнего получателя."),
    h("form", { class: "box", onsubmit: event => {
      event.preventDefault();
      if (!sure && Date.now() - person.started < LIMIT) { sure = true; wrong.textContent = "Время ещё есть, можно искать дальше. Если больше ничего не нашли, нажмите «Закончить» ещё раз."; field.focus(); return; }
      finish(person, "answer");
    } }, h("label", null, "Найденные цепочки", field), wrong,
      h("div", { class: "row" }, h("button", { class: "btn" }, "Закончить"), open))];
}

function render() {
  clearInterval(ticking);
  let person = active();
  if (person && person.started && Date.now() - person.started >= LIMIT) return finish(person, "timeout");   // страницу закрывали, а время вышло
  main.replaceChildren(h("div", { class: "wrap" }, saved ? null : h("p", { class: "wrong", role: "alert" }, "Браузер не даёт сохранять записи. Откройте страницу в обычном окне, иначе после обновления всё пропадёт."),
    ...(person ? task(person) : start()).flat().filter(Boolean)));
}
addEventListener("storage", event => { if (event.key === KEY || event.key === null) { load(); render(); } });
if (NUMBER) document.querySelector(".nav .mute").textContent = "Замер на учебных данных";
load(); save(); render();
