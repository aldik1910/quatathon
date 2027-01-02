// Страница Outflow. Данные и оценки считает сервер, здесь только показ.
"use strict";

const main = document.getElementById("main"), messages = document.getElementById("messages");
const LEVELS = { "высокий": "high", "средний": "mid", "низкий": "low" };
const LIMITS = { "высокий": "70–100", "средний": "40–69", "низкий": "0–39" };
const TODO = { "высокий": "Проверить в первую очередь", "средний": "Проверить после высокого риска", "низкий": "Срочно проверять не нужно" };
const CHANNELS = { mobile: "мобильное приложение", web: "сайт банка", card: "карта", atm: "банкомат" };
const PAGE_SIZE = innerWidth > 860 ? 100 : 30;   // на телефоне каждая строка это карточка
// Что значит название схемы. Пороги и сами признаки описаны в trace_lite/rules.py
const KINDS = {
  "Цепочка посредников": "Деньги быстро передают со счёта на счёт. Так труднее понять, кому они достались.",
  "Кольцо": "Деньги прошли через другие счета и вернулись к тому, кто их отправил.",
  "Разделили и собрали": "Сумму разбили на части, провели через разные счета и снова собрали на одном.",
  "Сбор и вывод": "Несколько человек прислали деньги на один счёт, потом большая часть быстро ушла дальше.",
  "Дробление": "Вместо одной крупной суммы отправили несколько, каждая чуть ниже круглого порога. Так могут обходить проверку крупных переводов.",
  "Раздача": "Счёт быстро раздал деньги людям, которым раньше не платил, и каждая сумма намного выше его обычной.",
  "Сеть посредников": "Несколько счетов неделями получают чужие деньги и передают их одному и тому же счёту.",
  "Накопил и вывел": "Один отправитель много раз прислал похожие суммы, потом счёт отдал их крупными переводами.",
  "Ночная серия": "Ночью с одного счёта подряд отправили деньги разным людям.",
  "Карта в двух городах": "Картой платили в двух далёких городах. За это время доехать из одного в другой нельзя.",
  "Необычная сумма": "Сумма намного больше той, что обычно отправляют с этого счёта.",
};
// Эти схемы команда добавила сама, в условии кейса их нет
const OWN = ["Кольцо", "Разделили и собрали", "Раздача", "Карта в двух городах"];
// Почему такие баллы: ссылка ведёт к карточке признака в разделе «Проверка»
const whyLink = kind => (KINDS[kind] ? h("p", {}, h("a", { class: "linkish", href: "#check/" + encodeURIComponent(kind) }, "Почему такие баллы и порог")) : null);
const ownMark = kind => (OWN.includes(kind) ? h("span", { class: "own" }, "наше правило") : null);
let state = null;       // открытый файл
let work = {};          // статусы, заметки и отметки аналитика по этому файлу
let query = { view: "tx", levels: ["высокий", "средний"], text: "", sort: "risk_score", down: true, picked: null, shown: PAGE_SIZE };
let accountSteps = 1;
let drawing = 0;        // номер показа: ответ сервера для уже закрытой страницы не рисуем

/* Помощники */
// Текст всегда вставляем как текст, поэтому имя счёта из чужого файла не станет кодом
function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name === "class") node.className = value;
    else node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter(child => child !== null && child !== undefined && child !== false));
  return node;
}
const number = value => Math.round(value).toLocaleString("ru-RU");
const money = value => number(value) + "\u00a0₸";
const levelOf = score => (score >= 70 ? "высокий" : score >= 40 ? "средний" : "низкий");
const day = time => `${time.slice(8, 10)}.${time.slice(5, 7)}.${time.slice(0, 4)}`;
const inTable = time => (state.oneYear ? `${day(time).slice(0, 5)}, ${time.slice(11, 16)}` : moment(time));
const moment = time => `${day(time)}, ${time.slice(11, 16)}`;
function plural(count, one, few, many) {
  const tail = count % 100 > 10 && count % 100 < 20 ? 0 : count % 10;
  return `${number(count)} ${tail === 1 ? one : tail > 1 && tail < 5 ? few : many}`;
}
const badge = (score, small) => h("span", { class: `badge ${LEVELS[levelOf(score)]}${small ? " s" : ""}`, title: `Риск ${score} из 100` }, String(score));
const go = (...parts) => { location.hash = parts.map(encodeURIComponent).join("/"); };

// Свой файл держим в памяти браузера: он переживёт и обновление страницы, и перезапуск сервера
let ownFile = null;  // { id, name, csv }
function storage(mode, action) {
  return new Promise((done, fail) => {
    const opening = indexedDB.open("outflow", 1);
    opening.onupgradeneeded = () => opening.result.createObjectStore("files");
    opening.onerror = () => fail(opening.error);
    opening.onsuccess = () => {
      const deal = opening.result.transaction("files", mode), request = action(deal.objectStore("files"));
      deal.oncomplete = () => { opening.result.close(); done(request.result); };
      deal.onabort = () => { opening.result.close(); fail(deal.error); };
    };
  });
}
const keepFile = file => storage("readwrite", files => files.put(file, "own"));
const readFile = () => storage("readonly", files => files.get("own"));
const forgetFile = () => storage("readwrite", files => files.delete("own"));

async function send(url, options) {
  try { return await fetch(url, { ...options, headers: { ...options?.headers, "X-Lang": siteLang } }); } catch (error) { throw new Error("Сервер не отвечает. Проверьте интернет и попробуйте ещё раз. Если программа запущена на вашем компьютере, проверьте, что она не закрылась."); }
}
// Большой файл сжимаем перед отправкой: у Vercel запрос не больше 4,5 МБ
async function packed(file) {
  if (file.size < 1e6 || !("CompressionStream" in window)) return file;
  return new Response(file.stream().pipeThrough(new CompressionStream("gzip"))).blob();
}
async function ask(url, options = {}) {
  let answer = await send(url, options);
  if (answer.status === 410 && ownFile) {  // сервер забыл файл: повторяем запрос вместе с ним
    const form = options.body instanceof FormData ? options.body : new FormData();
    form.append("csv", await packed(ownFile.csv), "own.csv");
    if (options.body && options.body !== form) form.append("asked", options.body);
    answer = await send(url, { method: "POST", body: form });
  }
  if (answer.status === 413) throw new Error("Файл слишком большой для сервера. Разделите его на части.");
  if (!answer.ok) {
    const body = await answer.json().catch(() => ({}));
    throw Object.assign(new Error(body.error || "Ошибка на сервере. Попробуйте ещё раз."), { found: body.columns ? body : null });
  }
  return answer;
}
const api = (name, params = {}) => ask(`/api/${name}?` + new URLSearchParams({ file: state.file, ...params })).then(a => a.json());

// Заголовок главной: слово «деньги» красное на обоих языках
const heroTitle = () => h("h1", {}, tr("Куда ушли деньги").split(" ").map((word, i) => [i ? " " : null, /^(деньги|ақша)$/i.test(word) ? h("em", {}, word) : word]));
const heroStats = () => h("dl", { class: "hero-stats" }, [["Операций", number(state.transactions.length)], ["С высоким риском", number(state.transactions.filter(row => row.risk_score >= 70).length)], ["Дел", number(state.cases.length)], ["Общая сумма", money(state.transactions.reduce((sum, row) => sum + row.amount, 0))]]
  .map(([name, value]) => h("div", {}, h("dt", {}, name), h("dd", {}, value))));
// Первое, что читает новый человек: что сделать и что он получит
const heroText = () => [h("b", {}, "Для аналитика банка."), " ", "Outflow находит подозрительные переводы, объясняет причину и показывает путь денег. Решение принимает человек.", " ", ownFile ? "Открыт ваш файл." : "Сейчас открыт пример."];
// Польза одной строкой. Числа приходят из data/check.json, подробности в «Проверке»
function heroProof() {
  const day = state.short_day, percent = one => Math.round(one.money / day.money * 100);
  return day ? h("p", { class: "hero-proof" }, h("b", {}, `За ${day.checks} проверок:`), " ", `${percent(day.cases)}% денег из схем по списку Outflow и ${percent(day.biggest)}% по самым крупным переводам.`, " ", "Данные учебные.", " ", h("a", { class: "linkish", href: "#check" }, "Как считали")) : null;
}
const heroFoot = () => h("div", { class: "hero-foot" }, heroProof(), heroStats());
function heroButtons() {
  const item = state.cases[0];
  return h("div", { class: "row" },
    item ? h("a", { class: "btn", href: "#cases/" + encodeURIComponent(item.key) }, ownFile ? "Открыть первое дело" : "Открыть пример дела") : h("a", { class: "btn", href: "#risks" }, "Посмотреть операции"),
    h("button", { type: "button", class: "btn quiet", onclick: chooseFile }, matchMedia("(max-width: 389px)").matches ? "Загрузить файл" : "Загрузить свой файл"));   // на узком телефоне длинная подпись прижималась к краям
}
function say(text, kind = "", action = null) {
  const line = h("div", { class: `note-line ${kind}` }, h("span", {}, text), action, h("button", { type: "button", onclick: () => line.remove() }, "Скрыть"));
  messages.append(line);
}

// Время по часам компьютера, до минуты: 2027-01-05T14:30
const clockNow = () => { const now = new Date(); return new Date(now - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };
// Та же фраза в PDF: history_line в trace_lite/cases.py
// Кто проверяет: имя одно на все дела, подписывает новые записи в истории
const analyst = () => { try { return localStorage.getItem("outflow-analyst") || ""; } catch (error) { return ""; } };
const historyLine = ({ before, after }) => !before ? `Поставлен вывод «${after}»` : after ? `Вывод изменён: был «${before}», стал «${after}»` : `Вывод «${before}» отменён`;
// Память браузера: статусы и заметки переживут обновление страницы
function remember() {
  try { localStorage.setItem("trace-work-" + state.file, JSON.stringify(work)); } catch (error) { /* память закрыта, работаем без неё */ }
}
function recall() {
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem("trace-work-" + state.file)); } catch (error) { /* начинаем заново */ }
  work = { statuses: {}, outcomes: {}, notes: {}, marked: [], history: {}, lowered: [], skipped: [], ...saved };
}

/* Общие части */
const onPhone = () => matchMedia("(max-width: 860px)").matches;
// Часть дела: на телефоне свёрнута под заголовком, на большом экране открыта целиком
const fold = (title, ...inside) => onPhone() ? h("details", { class: "fold" }, h("summary", {}, h("h3", {}, title)), inside) : h("div", {}, h("h3", {}, title), inside);
const more = (title, ...inside) => h("details", { class: "glossary more" }, h("summary", {}, title), h("div", { class: "stack" }, inside));
function scoreView(score) {
  const name = levelOf(score);
  return h("div", {}, h("div", { class: `big ${LEVELS[name]}` }, h("b", {}, String(score)), h("span", {}, `из 100, ${name} риск`)),
    h("div", { class: `meter ${LEVELS[name]}`, "aria-hidden": "true" },
      ["низкий", "средний", "высокий"].map(l => h("i", { class: l === name ? "on" : "" })),
      h("b", { style: `left:${score}%` }), h("span", { style: "left:40%" }, "40"), h("span", { style: "left:70%" }, "70")),
    h("p", { class: "todo" }, TODO[name]));
}
const brief = reason => reason.replace(/:\s[^:]*→.*$/, "");   // в таблице без перечня счетов: он есть в графе и в полной причине
const reasonsView = reasons => h("ul", { class: "reasons" }, reasons.map(text => h("li", {}, text)));

function segmented(name, options, chosen, onpick) {
  return h("div", { class: "seg", role: "group", "aria-label": name }, options.map(([value, text]) =>
    h("button", { type: "button", "aria-pressed": String(value === chosen), onclick: event => {
      event.currentTarget.parentNode.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(b === event.currentTarget)));
      onpick(value);
    } }, text)));
}
const leftOf = item => item.left.reduce((sum, one) => sum + one.amount, 0);
const signalLine = signal => signal.steps > 1 && signal.steps <= 24 ? h("ol", { class: "signal-line", "aria-hidden": "true" }, Array.from({ length: signal.steps }, (_, i) => h("li", { class: !signal.step || i + 1 < signal.step ? "" : i + 1 === signal.step ? "now" : "after" }, i + 1 === signal.step ? h("span", {}, `сигнал в ${signal.time.slice(11, 16)}`) : null))) : null;
/* Что говорит за и против клиента и успели бы остановить деньги */
// Ответы клиента: сервер добавил в данные один факт и посчитал дело заново
const calmBelow = risk => Math.min(70, risk);   // ответ помог, если красное дело перестало быть красным, а у жёлтого баллов стало меньше
function answersView(answers, risk) {
  const limit = calmBelow(risk), clears = answers.filter(one => one.score < limit), rest = answers.filter(one => one.score >= limit);
  return fold("Какой ответ снимет подозрение",
    h("p", { class: "small-text mute" }, "Представили, что клиент это подтвердил документом, и посчитали дело заново. Без документа баллы остаются прежними."),
    clears.length ? h("ul", { class: "answers-list" }, clears.map(one => h("li", {}, h("span", { class: "was-now" }, badge(risk, true), h("span", { "aria-hidden": "true" }, "→"), badge(one.score, true)),
      h("div", {}, h("b", {}, one.text), h("small", {}, `Документ: ${one.paper}`)))))
      : h("p", {}, "Одного ответа здесь мало: даже если он правда, риск останется прежним. Попросите документы по каждому переводу."),
    rest.length ? h("details", { class: "glossary" }, h("summary", {}, "Что не поможет само по себе"), h("ul", { class: "reasons" }, rest.map(one => h("li", {}, `${one.text}: останется ${one.score}`)))) : null);
}
// Текст для клиента собирает сервер по правилам. Здесь только показываем его и кладём в буфер обмена, сами ничего не отправляем
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch (error) { /* старый браузер или сайт открыт без https */ }
  const box = h("textarea", { style: "position:fixed;opacity:0" }), before = document.activeElement;
  box.value = text; document.body.append(box); box.select();
  let done = false;
  try { done = document.execCommand("copy"); } catch (error) { /* скажем, что не вышло */ }
  box.remove(); before?.focus({ preventScroll: true });
  return done;
}
function questionsView(people) {
  let one = people[0];
  const hello = () => `Здравствуйте! Уточняем детали по вашему счёту ${one.account}.`, ask = "Ответьте, пожалуйста, на вопросы:", bye = "Коды из SMS и пароли мы не спрашиваем, никому их не говорите.";
  const letter = h("div", { class: "letter" }), status = h("p", { class: "small-text mute", role: "status" }), look = h("details", {}, h("summary", {}, "Посмотреть текст"), letter);
  const draw = () => { status.textContent = ""; letter.replaceChildren(h("p", {}, hello()), ...one.facts.map(text => h("p", {}, text)), h("p", {}, ask), h("ol", {}, one.ask.map(text => h("li", {}, text))), h("p", {}, bye)); };
  const copy = h("button", { type: "button", class: "btn", onclick: async () => {
    const text = [tr(hello()), ...one.facts.map(text => tr(text)), "", tr(ask), ...one.ask.map((text, i) => `${i + 1}. ${tr(text)}`), "", tr(bye)].join("\n").replace(/\u00a0/g, " ");
    const done = await copyText(text);
    look.open = true;
    status.textContent = done ? "Скопировано. Вставьте текст в письмо или чат с клиентом." : "Скопировать не получилось. Выделите текст ниже и скопируйте сами.";
  } }, "Скопировать вопросы клиенту");
  draw();
  return h("div", { class: "to-client" }, people.length > 1 ? segmented("Кому пишем", people.map(p => [p, `${p.role} ${p.account}`]), one, value => { one = value; draw(); }) : null,
    h("div", { class: "row" }, copy, status), look, h("p", { class: "small-text mute" }, "В тексте только операции этого клиента. Баллов риска, названия схемы и чужих переводов там нет."));
}
// Отдельных фактов нет, но у операций дела есть и другие причины, например сумма в 41 раз выше обычной: не говорим, что ничего больше нет
const moreReasons = ids => [...new Map(ids.map(id => state.byId.get(id)).sort((a, b) => b.risk_score - a.risk_score).flatMap(row => row.reasons.slice(1).map(text => [text, [`${row.transaction_id}: `, text]]))).values()].slice(0, 2);
function adviceView(advice, risk, ids) {
  const { signal, left, good, ask, calm } = advice, bad = advice.bad.length ? advice.bad : moreReasons(ids), side = (title, list, empty) => h("div", {}, h("h4", {}, title), list.length ? h("ul", { class: "reasons" }, list.map(text => h("li", {}, text))) : h("p", { class: "mute" }, empty));
  const dots = signalLine(signal);
  const total = left.reduce((sum, one) => sum + one.amount, 0);
  return h("section", { class: "advice", "aria-label": "Помощь аналитику" },
    fold("Успели бы остановить?", dots, h("p", {}, signal.text)),
    left.length ? h("div", {}, h("h3", {}, "Где деньги сейчас"), h("p", {}, `По файлу ${money(total)} ещё не ушли дальше. Больше всего на счёте `, accountLink(left[0].account), `: ${money(left[0].amount)}. Начните с него.`), h("p", { class: "small-text mute" }, "Мы видим только операции из файла. Настоящий остаток посмотрите в системе банка.")) : null,
    h("div", { class: "sides" }, side("Настораживает", bad, "Кроме главной причины, других фактов нет."), side("В пользу клиента", good, "В файле таких фактов не нашлось.")),
    calm ? h("p", { class: "calm-note" }, h("b", {}, "Возможно, это обычный перевод. "), risk < 70 ? "Поэтому риск средний, а не высокий. Совсем убрать дело нельзя: старый счёт мошенник тоже может купить. Один звонок клиенту, скорее всего, его закроет." : "Баллы мы не снижаем: старый счёт мошенник тоже может купить. Но один звонок клиенту, скорее всего, закроет дело.") : null,
    h("div", {}, h("h3", {}, "Что спросить"), h("p", {}, ask), questionsView(advice.questions)), answersView(advice.answers, risk));
}
function caseCard(item, current) {
  const status = work.outcomes[item.key] || work.statuses[item.key];
  const facts = state.byMoney ? (leftOf(item) ? `На счетах ещё ${money(leftOf(item))}` : "Денег на счетах уже нет") : `${money(item.amount)}, ${plural(item.tx_ids.length, "операция", "операции", "операций")}`;
  return h("a", { class: "case" + (item.risk < 70 ? " yellow" : "") + (work.statuses[item.key] === "Закрыто" ? " done" : ""), href: "#cases/" + encodeURIComponent(item.key), "aria-current": current ? "true" : null },
    badge(item.risk), h("span", {}, h("strong", {}, item.kind), h("small", {}, item.accounts[0]), h("small", {}, facts), item.calm ? h("span", { class: "state calm" }, "Возможно, обычный") : null,
      status && status !== state.statuses[0] ? h("span", { class: "state" }, status) : null));
}
function rowsTable(ids) {
  const rows = ids.map(id => state.byId.get(id)).sort((a, b) => a.timestamp.localeCompare(b.timestamp)).slice(0, PAGE_SIZE);
  return h("div", { class: "tx-list" }, h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": "Таблица операций" }, h("table", {}, h("thead", {}, h("tr", {},
    ["Риск", "Операция", "Когда", "От кого", "Кому"].map(t => h("th", {}, t)), h("th", { class: "num" }, "Сумма"), h("th", {}, "Главная причина"))),
    h("tbody", {}, rows.map(row => h("tr", { class: "tx" }, h("td", {}, badge(row.risk_score, true)), h("td", { class: "name" }, row.transaction_id),
      h("td", { class: "nowrap" }, inTable(row.timestamp)), h("td", { class: "name" }, accountLink(row.sender_account)),
      h("td", { class: "name" }, accountLink(row.receiver_account)), h("td", { class: "num" }, money(row.amount)), h("td", { class: "why" }, brief(row.reasons[0]))))))),
    ids.length > PAGE_SIZE ? h("p", { class: "mute small-text" }, `Показаны первые ${PAGE_SIZE} из ${number(ids.length)}.`) : null);
}
const accountLink = account => h("button", { type: "button", class: "linkish", title: "Показать связи счёта", onclick: () => go("graph", "account", account) }, account);
const legend = clickable => h("div", { class: "legend" }, h("span", {}, "Карточка: счёт. Стрелка: перевод, красная, если риск высокий."), [["#d92c10", "высокий риск"], ["#9a5a00", "средний"], ["#5a686f", "низкий"]].map(([color, text]) =>
  h("span", {}, h("i", { style: `background:${color}` }), text)), clickable ? h("span", {}, "Нажмите на счёт, чтобы увидеть его связи.") : null);
const glossary = () => h("details", { class: "glossary" }, h("summary", {}, "Что значат названия схем"),
  h("dl", {}, Object.entries(KINDS).map(([name, text]) => h("div", {}, h("dt", {}, name, ownMark(name)), h("dd", {}, text)))));

function downloadButton(label, filename, request, style = "btn violet") {
  return h("button", { type: "button", class: style, onclick: async event => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const answer = await ask(...request());
      const link = h("a", { href: URL.createObjectURL(await answer.blob()), download: filename });
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 10000);
    } catch (error) { say(error.message, "bad"); }
    button.disabled = false;
  } }, label);
}
const reportButton = body => downloadButton("Скачать отчёт PDF", "outflow-report.pdf", () =>
  ["/api/report", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ file: state.file, ...body() }) }]);
const summaryButton = (style = "btn violet") => downloadButton("Общий отчёт по файлу, PDF", "outflow-summary.pdf", () =>
  ["/api/summary.pdf", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ file: state.file, name: state.name,
    decisions: Object.fromEntries(state.cases.map(c => [c.key, { status: work.statuses[c.key] || "", outcome: work.outcomes[c.key] || "" }])) }) }], style);
function markButton(id) {
  const button = h("button", { type: "button", class: "btn", onclick: () => {
    work.marked = work.marked.includes(id) ? work.marked.filter(x => x !== id) : [...work.marked, id];
    remember(); label();
    const list = document.getElementById("marked");
    if (list) list.replaceWith(markedView());
  } });
  function label() {
    const on = work.marked.includes(id);
    button.textContent = on ? "Снять отметку" : "Отметить для проверки";
    button.classList.toggle("quiet", on);
  }
  label();
  return button;
}
const markedView = () => h("p", { id: "marked", hidden: !work.marked.length }, h("b", {}, `Отмечено для проверки (${work.marked.length}): `), work.marked.join(", "));
// Граф приходит с сервера чуть позже страницы
async function fill(place, request, draw) {
  const mine = drawing;
  place.replaceChildren(h("p", { class: "mute drawing" }, "Рисую граф…"));
  try {
    const data = await request;
    if (mine === drawing) place.replaceChildren(...[draw(data)].flat());
  } catch (error) { if (mine === drawing) place.replaceChildren(h("p", {}, error.message)); }
}
const openAccount = account => go("graph", "account", account);

/* Список с поиском. options: [{ value, title, note, risk, group }] */
function picker(id, options, chosen, onpick) {
  const now = options.find(o => o.value === chosen) || options[0];
  const line = option => [badge(option.risk, true), h("span", { class: "pick-text" }, h("b", {}, option.title), h("small", {}, option.note))];
  const button = h("button", { type: "button", id, class: "pick-button", "aria-haspopup": "listbox", "aria-expanded": "false", onclick: () => (panel.hidden ? open() : close()) },
    line(now), h("span", { class: "chevron", "aria-hidden": "true" }));
  const search = h("input", { class: "field", type: "search", placeholder: options[0].group ? "Найти счёт или сумму" : "Найти счёт", role: "combobox", "aria-label": "Поиск в списке", "aria-expanded": "true", "aria-controls": id + "-list", autocomplete: "off", oninput: () => draw() });
  const list = h("div", { class: "pick-list", role: "listbox", id: id + "-list", "aria-label": "Варианты" });
  const panel = h("div", { class: "pick-panel", hidden: true, tabindex: "-1" }, search, list); // tabindex: без него нажатие мышью уводит фокус, и список закрывается до выбора
  const box = h("div", { class: "picker" }, button, panel);
  const squeeze = text => text.toLowerCase().replace(/\s/g, "");
  let rows = [], active = 0;

  function mark(index) {
    if (!rows.length) return;
    active = Math.max(0, Math.min(rows.length - 1, index));
    rows.forEach((row, i) => row.classList.toggle("active", i === active));
    rows[active].scrollIntoView({ block: "nearest" });
    search.setAttribute("aria-activedescendant", rows[active].id);
  }
  function draw() {
    const text = squeeze(search.value), found = options.filter(o => squeeze(o.title + o.note).includes(text)), shown = found.slice(0, PAGE_SIZE);
    rows = [];
    let group = null;
    list.replaceChildren(...shown.flatMap((option, i) => {
      const row = h("div", { class: "pick-row", role: "option", id: `${id}-${i}`, "aria-selected": String(option === now), onclick: () => { close(); onpick(option.value); } }, line(option));
      rows.push(row);
      const title = option.group && option.group !== group ? h("div", { class: "pick-group", role: "presentation" }, option.group) : null;
      group = option.group;
      return title ? [title, row] : [row];
    }));
    if (!found.length) list.append(h("p", { class: "mute pick-note" }, "Ничего не нашлось. Попробуйте другой счёт или сумму."));
    if (found.length > shown.length) list.append(h("p", { class: "mute pick-note" }, `Показаны первые ${PAGE_SIZE} из ${number(found.length)}. Остальные ищите через поиск.`));
    search.removeAttribute("aria-activedescendant");
    mark(text ? 0 : Math.max(0, shown.indexOf(now)));
  }
  function open() {
    panel.hidden = false; button.setAttribute("aria-expanded", "true");
    search.value = ""; draw(); search.focus({ preventScroll: true });
  }
  function close() { panel.hidden = true; button.setAttribute("aria-expanded", "false"); }
  search.addEventListener("keydown", event => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") { event.preventDefault(); mark(active + (event.key === "ArrowDown" ? 1 : -1)); }
    else if (event.key === "Enter" && rows.length) { event.preventDefault(); rows[active].click(); }
    else if (event.key === "Escape") { event.preventDefault(); close(); button.focus(); }
  });
  box.addEventListener("focusout", event => { if (event.relatedTarget && !box.contains(event.relatedTarget)) close(); });
  box.closeIfOutside = target => { if (!panel.hidden && !box.contains(target)) close(); };
  return box;
}

/* Главная */
function homePage() {
  const tale = homeStory();
  const page = h("div", {}, state.cases.length ? null : h("section", { class: "wrap page" }, h("h1", {}, "Операций с высоким риском нет"), h("p", { class: "lead" }, "Операции со средним риском смотрите в разделе «Операции».")),
    tale, h("section", { class: "wrap page" }, h("h2", {}, "Как получается оценка"),
      h("p", { class: "lead" }, "Каждый перевод получает от 0 до 100 баллов. Чем их больше, тем раньше стоит его проверить: от 70 риск высокий, от 40 средний."),
      h("div", { class: "scale", "aria-hidden": "true" }, [["0", ""], ["40", "mid"], ["70", "high"], ["100", ""]].map(([mark, kind]) => h("span", { class: kind }, mark))),
      h("div", { class: "how" },
        h("div", { class: "card strong" }, h("b", { class: "how-number", "aria-hidden": "true" }, "70+"), h("h3", {}, "Похоже на схему: 70 баллов и больше"), h("p", {}, "Найдена целая схема, например цепочка посредников или кольцо. Или совпало несколько фактов: сумма в 10 раз больше обычной и новый получатель, карта в двух городах и необычная сумма.")),
        h("div", { class: "card weak" }, h("b", { class: "how-number", "aria-hidden": "true" }, "0–65"), h("h3", {}, "Просто необычно: не больше 65 баллов"), h("p", {}, "Ночь, новый счёт или просто крупная сумма бывают и у честных людей, поэтому одних их мало."))),
      glossary(), fieldView()));
  page.addEventListener("shown", () => tale.start && tale.start());
  return page;
}
// Замер «вручную против Outflow». Числа приходят из data/zamer.csv; нет таблицы или людей меньше трёх, нет и блока
function fieldView() {
  const test = state.field;
  if (!test) return null;
  const minutes = seconds => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  const card = (name, one) => h("div", { class: "card" }, h("h3", {}, name), h("b", { class: "how-number" }, `${one.found}/${one.chains}`), h("p", {}, "цепочек нашли все участники вместе"),
    h("p", {}, `Все цепочки нашли ${one.all} из ${test.people} человек.`), one.seconds === null ? null : h("p", {}, `Медианное время ${minutes(one.seconds)}.`));
  return [h("h2", { class: "own-title" }, "Вручную и на сайте"),
    h("p", { class: "lead" }, `Наш небольшой замер на учебных данных: ${plural(test.people, "человек", "человека", "человек")} не из команды, по 10 минут на задание.`),
    h("div", { class: "how field-test" }, card("В Excel", test.excel), card("На сайте", test.site)), savedTime(test)].filter(Boolean);
}
// Сколько часов это даёт. Считаем только по замеру, число проверок человек ставит своё
function savedTime({ excel, site }) {
  if (!excel.seconds || !site.seconds || excel.seconds <= site.seconds) return null;
  const answer = h("b", {}), count = h("input", { class: "field", id: "checks", type: "number", min: 1, max: 100000, value: 100, oninput: () => draw() });
  const draw = () => { answer.textContent = `Экономия: ${number(Math.round((excel.seconds - site.seconds) * Math.max(0, Number(count.value) || 0) / 3600))} ч в месяц`; };
  draw();
  return h("div", { class: "card saved-time" }, h("label", { for: "checks" }, "Сколько таких проверок в месяц"), count, answer, h("p", { class: "small-text mute" }, "Это оценка по нашему замеру на учебных данных, в банке время может быть другим."));
}
function numbersBand() {
  const { transactions: tx, accounts, cases } = state, risky = tx.filter(t => t.risk_score >= 70).length;
  return h("section", { class: "band" }, h("div", { class: "wrap" },
    h("h2", {}, cases.length ? `${plural(risky, "рискованная операция", "рискованные операции", "рискованных операций")}, а разобрать нужно ${plural(cases.length, "дело", "дела", "дел")}` : "Что в файле"),
    h("dl", { class: "facts" }, [["Всего операций", number(tx.length)], ["Счетов", number(accounts.length)], ["Общая сумма", money(tx.reduce((sum, t) => sum + t.amount, 0))], ["Период", `${day(tx[0].timestamp).slice(0, 5)} – ${day(tx[tx.length - 1].timestamp)}`]]
      .map(([name, value]) => h("div", {}, h("dt", {}, name), h("dd", {}, value)))),
    liveBand(), h("div", { class: "row", style: "margin-top:32px" }, summaryButton("btn"), cases.length ? h("button", { type: "button", class: "btn quiet", onclick: startTour }, "Показать за минуту") : null)));
}
// Польза в цифрах: что показал повтор переводов. Считаем, только когда человек долистал, и только если успели проверить весь файл
const redCases = () => state.cases.filter(item => item.risk >= 70);   // жёлтые дела срочного сигнала не дают
function liveBand() {
  const box = h("div", { class: "band-live" }), cases = redCases(), all = cases.reduce((sum, c) => sum + c.amount, 0);
  if (!cases.length) return box;
  const watcher = new IntersectionObserver(async ([entry]) => {
    if (!entry.isIntersecting) return;
    watcher.disconnect();
    const data = await api("live").catch(() => null), early = data ? data.signals.filter(one => one.early) : [];
    if (!data || !data.complete || !early.length) return;
    box.append(h("h3", {}, "Если бы Outflow работал в те дни"),
      h("dl", {}, h("div", {}, h("dt", {}, "Дел, где сигнал пришёл бы ещё по ходу схемы"), h("dd", {}, `${early.length} из ${cases.length}`)),
        h("div", {}, h("dt", {}, `Можно было успеть остановить, всего в делах ${money(all)}`), h("dd", {}, money(early.reduce((sum, one) => sum + one.saved, 0))))),
      h("p", {}, ownFile ? "Посчитано по вашему файлу." : "Это учебные данные кейса, а не настоящий банк.", " ", h("a", { class: "linkish", href: "#live" }, "Посмотреть, как это было")));
  }, { rootMargin: "600px" });
  watcher.observe(box);
  return box;
}

/* Дела */
/* Жёлтые операции делом не становятся, но сотрудник должен знать, что они есть */
function mediumLink() {
  const count = state.transactions.filter(row => row.risk_level === "средний").length;
  return count ? h("button", { type: "button", class: "linkish medium-link", onclick: () => {
    query = { ...query, view: "tx", levels: ["средний"], text: "", picked: null, shown: PAGE_SIZE }; go("risks");
  } }, `Средний риск: ещё ${plural(count, "операция", "операции", "операций")}`) : null;
}
function casesPage(key) {
  const cases = state.byMoney ? [...state.cases].sort((a, b) => leftOf(b) - leftOf(a)) : state.cases;
  if (!cases.length) return simple("Дел нет", "Операций с высоким риском в этом файле не найдено. Средний риск смотрите в разделе «Операции».");
  const item = cases.find(c => c.key === key) || cases[0];
  const sorter = segmented("Порядок дел", [[false, "По риску"], [true, "По остатку денег"]], !!state.byMoney, value => { state.byMoney = value; show(); });
  const list = h("div", { class: "list" }), tip = h("div", { class: "tip" }), bar = h("i"), counter = h("b", {});
  function refresh() {
    const place = list.scrollTop, closed = cases.filter(c => work.statuses[c.key] === "Закрыто").length;
    const order = inOrder(cases), low = order.filter(c => isLowered(c) && isOpen(c)), lesson = lessonView(cases, refresh);
    list.replaceChildren(...order.flatMap(c => c === low[0] ? [loweredLine(low.length, refresh), caseCard(c, c === item)] : [caseCard(c, c === item)]));
    tip.replaceChildren(...(lesson ? [lesson] : []));
    list.scrollTop = place;
    bar.style.width = `${closed / cases.length * 100}%`;
    dossier.classList.toggle("done", work.statuses[item.key] === "Закрыто");   // красное досье гаснет, когда дело закрыто
    const [bad, fine] = state.outcomes.map(name => cases.filter(c => work.outcomes[c.key] === name).length);
    counter.textContent = `Закрыто ${closed} из ${cases.length}${bad + fine ? `: подозрительно ${bad}, в порядке ${fine}` : ""}`;
  }
  const inGroup = state.groups.findIndex(g => g.cases.includes(item.key));
  const time = item.tx_ids.length > 1 ? `${moment(item.start)} – ${moment(item.end)}` : moment(item.start);
  // Досье узкой полосой: риск, что случилось и главные числа. Под ней сразу путь денег, его видно без прокрутки
  const dossier = h("div", { class: item.risk < 70 ? "strip yellow" : "strip" }, h("p", { class: "strip-score" }, h("b", {}, String(item.risk)), h("span", {}, `из 100, ${levelOf(item.risk)} риск`)),
    h("div", { class: "strip-what" }, h("h2", {}, item.kind), h("p", { class: "story" }, item.story), h("p", { class: "strip-time" }, time)),
    h("dl", { class: "strip-facts" }, [["Сумма", money(item.amount)], ["Операций", number(item.tx_ids.length)], ["Счетов", number(item.accounts.length)]].map(([name, value]) => h("div", {}, h("dt", {}, name), h("dd", {}, value)))));
  const about = h("div", { class: "head-about" }, KINDS[item.kind] ? h("p", { class: "mute" }, KINDS[item.kind]) : null,
    h("div", { class: "row head-links" }, whyLink(item.kind), inGroup >= 0 ? h("p", {}, h("a", { class: "linkish", href: `#groups/${inGroup + 1}` }, `Связано с другими делами: группа ${inGroup + 1}`)) : null));
  // Полоса «Ваш вывод» прилипает к низу экрана, только когда путь денег уже виден целиком, и не закрывает его
  const pin = node => new IntersectionObserver(([entry]) => outcomeBox.classList.toggle("wait", entry.intersectionRatio < 1 && entry.boundingClientRect.top > 0), { rootMargin: "0px 0px -100px", threshold: 1 }).observe(node);
  refresh();
  const signs = h("div", { style: "margin-top:12px" }, legend(true));
  const graph = h("div", { style: "min-height:460px" });   // место под граф заранее, чтобы вывод под ним не прыгал
  const many = item.tx_ids.length > 1, links = many ? null : h("div", { class: "row" }, item.accounts.map(a => h("button", { type: "button", class: "btn quiet", onclick: () => openAccount(a) }, `Показать связи ${a}`)));
  let advice = null;
  const alike = alikeView(item), disputeBox = h("div", { class: "dispute" });
  const drawDispute = () => disputeBox.replaceChildren(...(advice && isDisputed(item) ? [debateView(item, advice)] : []));
  fill(graph, api("case", { key: item.key }), data => { advice = data.advice; drawDispute(); return [...(many ? [moneyGraph(data, { onNode: openAccount }), signs] : []), adviceView(data.advice, item.risk, item.tx_ids)]; }).then(() => { graph.style.minHeight = ""; if (signs.isConnected) { signs.after(...[about, alike].filter(Boolean)); pin(signs); } else pin(dossier.lastChild); });
  const note = h("textarea", { id: "note", maxlength: 2000, placeholder: "Например: позвонил клиенту, он вернул долг брату и пришлёт расписку", oninput: () => { work.notes[item.key] = note.value; remember(); noteLink(); } });
  note.value = work.notes[item.key] || "";
  const noteBox = h("div", { class: "work" },
    h("div", {}, h("label", { class: "label", for: "note" }, "Заметка: почему вы так решили"), note, h("p", { class: "small-text mute hint" }, "Всё сохраняется в этом браузере и попадёт в PDF по делу.")),
    h("div", { class: "who" }, h("label", { class: "label", for: "who" }, "Кто проверяет"), h("input", { class: "field", id: "who", type: "text", maxlength: 60, autocomplete: "off", value: analyst(), placeholder: "Имя или табельный номер",
      oninput: event => { try { localStorage.setItem("outflow-analyst", event.target.value.trim()); } catch (error) { /* запоминать негде */ } } }), h("p", { class: "small-text mute hint" }, "Этим именем подпишем новые выводы в истории дела.")));
  // Вывод и «почему» рядом: из полосы вывода кнопка ведёт прямо в поле заметки
  const toNote = h("button", { type: "button", class: "btn to-note", onclick: () => { note.focus({ preventScroll: true }); note.scrollIntoView({ block: "center", behavior: calmMotion.matches ? "auto" : "smooth" }); } });
  function noteLink() { toNote.textContent = tr(note.value.trim() ? "Заметка записана" : "Написать заметку"); toNote.classList.toggle("written", !!note.value.trim()); }
  noteLink();
  const status = (one = item) => work.statuses[one.key] || state.statuses[0];
  // Статус отдельно не выбирают: ясный вывод закрывает дело, а с «Нужны документы» оно остаётся в работе
  const outcomeBox = h("div", { class: "decision wait" });
  function decide(nextStatus, outcome) {
    const wasClosed = status() === "Закрыто", before = work.outcomes[item.key] || "", after = outcome || "";
    if (before !== after) (work.history[item.key] ||= []).push({ at: clockNow(), before, after, who: analyst() });
    work.statuses[item.key] = nextStatus;
    if (outcome) work.outcomes[item.key] = outcome; else delete work.outcomes[item.key];
    remember(); refresh(); drawDecision(); drawHistory(); drawDispute();
    if (nextStatus === "Закрыто" && !wasClosed) stampOn(list.querySelector("[aria-current]"));
  }
  function drawDecision() {
    const outcome = work.outcomes[item.key], inside = outcomeBox.contains(document.activeElement), pressed = inside && document.activeElement.textContent;
    const next = inOrder(cases).find(c => c !== item && status(c) !== "Закрыто");
    outcomeBox.classList.toggle("decided", !!outcome || status() !== state.statuses[0]);   // на телефоне остальные кнопки видны после вывода
    outcomeBox.replaceChildren(...[h("span", { class: "label" }, "Ваш вывод"), segmented("Ваш вывод", state.outcomes.map(s => [s, s]), outcome, value => decide(value === state.need_papers ? "В работе" : "Закрыто", value)), toNote,
      h("p", { class: "small-text mute hint" + (outcome ? "" : " first"), role: "status" }, outcome ? (outcome === state.need_papers ? "Дело осталось в работе." : "Дело закрыто. Вывод попадёт в отчёт PDF.") : "Дело закроется само, а с «Нужны документы» останется в работе."),
      outcome || status() !== state.statuses[0] ? h("div", { class: "row" }, next ? h("a", { class: "btn", href: "#cases/" + encodeURIComponent(next.key) }, "Следующее дело") : null, h("button", { type: "button", class: "btn quiet", onclick: () => decide(state.statuses[0], null) }, "Отменить вывод")) : null].filter(Boolean));
    if (inside) [...outcomeBox.querySelectorAll("button")].find(b => tr(b.textContent) === pressed)?.focus({ preventScroll: true });
  }
  // История дела: когда поставили вывод и когда его изменили
  const historyBox = h("section", { class: "history", "aria-label": "История дела" });
  function drawHistory() {
    const steps = work.history[item.key] || [];
    historyBox.hidden = !steps.length;
    historyBox.replaceChildren(h("h3", {}, "История дела"), h("ol", {}, steps.map(step => h("li", {}, h("time", { datetime: step.at }, moment(step.at)), h("span", {}, step.who ? h("b", {}, `${step.who} `) : null, historyLine(step))))),
      h("p", { class: "small-text mute" }, "Время по часам этого компьютера. История хранится в этом браузере и попадёт в PDF по делу."));
  }
  drawDecision(); drawHistory();
  const page = h("section", { class: "page" }, h("div", { class: "wrap" },
    pageHead("Дела", h("div", {}, h("p", { class: "lead" }, "Каждое дело описывает один подозрительный случай. Начните с верхнего: посмотрите путь денег, прочитайте факты за и против и выберите вывод."), h("div", { class: "done-line" }, counter, h("div", { class: "progress" }, bar), shiftButton())), drawerScene(), true),
    h("div", { class: "split" }, h("div", { class: "queue" }, sorter, tip, list, mediumLink()), h("article", { class: "card detail", id: "detail" },
      dossier, ...(many ? [graph, about] : [about, links, graph]),   // путь денег сразу под досье; пояснение потом встаёт под граф
      outcomeBox, disputeBox,
      noteBox, historyBox,
      h("div", { class: "row actions" }, explainRiskiest(item.accounts), reportButton(() => ({ case: item.key, status: status(), outcome: work.outcomes[item.key] || "", note: note.value, history: work.history[item.key] || [] }))),
      fold("Операции по порядку времени", h("div", { style: "margin-top:8px" }, rowsTable(item.tx_ids)))))));
  page.addEventListener("shown", () => {
    const now = list.querySelector("[aria-current]");
    if (now) list.scrollTop = now.offsetTop - list.offsetTop - 60;
    if (key && innerWidth <= 1080) document.getElementById("detail").scrollIntoView();
  });
  return page;
}

/* Группы: какие дела связаны через общие счета */
const groupName = index => `Группа ${index + 1}`;
function groupsPage(chosen) {
  const { groups, cases } = state, alone = cases.length - groups.reduce((sum, g) => sum + g.cases.length, 0);
  if (!groups.length) return simple("Связанных дел нет", "Группа появляется, когда один и тот же счёт участвует в двух и более делах. В этом файле таких счетов нет.", graphModes("groups"));
  const index = groups[Number(chosen) - 1] ? Number(chosen) - 1 : 0, group = groups[index];
  const byKey = new Map(cases.map(c => [c.key, c])), items = group.cases.map(key => byKey.get(key)), main = group.links[0];
  const first = Object.keys(main.roles).map(key => byKey.get(key));
  const caseLink = item => h("a", { class: "linkish", href: "#cases/" + encodeURIComponent(item.key) }, `${item.kind}, ${day(item.start)}`);
  const page = h("section", { class: "page" }, h("div", { class: "wrap" },
    pageHead("Группы", h("div", {}, h("p", { class: "lead" }, `Один счёт может участвовать сразу в нескольких делах. Такие дела собраны вместе: ${plural(cases.length - alone, "дело", "дела", "дел")}, ${plural(groups.length, "группа", "группы", "групп")}. ${groups.length > 1 && groups[0].cases.length > groups[1].cases.length ? "Начните с первой: в ней больше всего дел." : "Начните с первой."} Так аналитик не разбирает одну историю по частям.`), graphModes("groups")), moleculesScene(index)),
    h("div", { class: "split" },
      h("div", { class: "list" }, groups.map((g, i) => h("a", { class: "case", href: `#groups/${i + 1}`, "aria-current": i === index ? "true" : null },
        h("span", { class: "badge count" }, String(g.cases.length)), h("span", {}, h("strong", {}, groupName(i)),
          h("small", {}, `${plural(g.cases.length, "дело", "дела", "дел")}, ${plural(g.accounts, "счёт", "счёта", "счетов")}`)))),
        alone ? h("p", { class: "mute small-text" }, `Ещё ${plural(alone, "дело", "дела", "дел")} без связи с другими.`) : null),
      h("article", { class: "card detail", id: "detail" },
        h("div", {}, h("h2", {}, groupName(index)),
          h("p", { style: "margin-top:10px" }, `Начните со счёта ${main.account}: он есть в ${plural(first.length, "деле", "делах", "делах")} этой группы.`)),
        groupGraph(items, group.links, { main: main.account, score: account => state.accountById.get(account).risk_score, onCase: item => go("cases", item.key), onAccount: openAccount }),
        h("p", { class: "small-text mute" }, "Слева дела по порядку времени, справа общие счета. Выделен счёт, с которого стоит начать. Нажмите на дело или счёт, чтобы открыть."),
        h("div", {}, h("h3", { style: "margin-bottom:10px" }, "Чем связаны дела"), h("ul", { class: "reasons" }, group.links.map(link =>
          h("li", {}, accountLink(link.account), ": ", Object.entries(link.roles).flatMap(([key, role], i) => [i ? "; " : "", caseLink(byKey.get(key)), ` (${role} деньги)`]))))),
        h("p", { class: "small-text mute" }, "Общий счёт не доказывает, что люди действовали вместе: в группу может попасть и честный человек. Поэтому группа не меняет оценку риска, а только подсказывает, какие дела смотреть рядом. Магазины дела не связывают.")))));
  page.addEventListener("shown", () => { if (chosen && innerWidth <= 1080) document.getElementById("detail").scrollIntoView(); });
  return page;
}

/* ИИ-ассистент: справка по счёту, всегда черновик */
const drafts = new Map();  // готовые справки ИИ: не ждём второй раз и бережём бесплатный лимит
function explainBox(account, title = "Объяснить этот счёт") {
  const box = h("div", { "aria-live": "polite" }), key = `${state.file}/${account}`, draw = data => box.replaceChildren(h("div", { class: "draft" },
    h("p", { class: "draft-mark" }, `Черновик для аналитика, счёт ${account}`),
    data.waiting ? h("p", { class: "small-text draft-wait" }, "ИИ пишет свою справку, обычно это 5–15 секунд. Она появится здесь сама.") : null,
    data.text.split(/\n+/).map(part => h("p", {}, part)),
    h("p", { class: "small-text mute" }, `${data.by_ai ? "Написал ИИ Gemini по посчитанным признакам. Номера счетов ему не передавали." : data.note} Проверьте факты перед решением.`),
    data.checked ? h("p", { class: "draft-check" }, h("b", {}, "Сверено с файлом: "), data.checked + ".", data.fixed ? ` Первый ответ ИИ программа отклонила: ${data.fixed}. Это исправленный.` : "") : null));
  const request = async quick => (await ask("/api/explain", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ file: state.file, account, quick }) })).json();
  const button = h("button", { type: "button", class: "btn violet", onclick: async () => {
    button.disabled = true; button.textContent = "Готовлю справку…";
    let data = null;
    try {
      data = await request(true);   // черновик по правилам готов сразу, ИИ дописывает свой позже
      draw(data);
      if (data.waiting) { data = await request(false); draw(data); }
      if (data.by_ai) drafts.set(key, data);
    } catch (error) {
      if (data) draw({ ...data, waiting: false, note: "ИИ сейчас не отвечает, поэтому справку собрали правила сайта." });
      else { button.disabled = false; button.textContent = title; say(error.message, "bad"); }
    }
  } }, title);
  if (drafts.has(key)) draw(drafts.get(key));
  else box.append(button, h("p", { class: "small-text mute ai-note" }, "Справку пишет Gemini, сервис Google. Ему уходят посчитанные факты об операциях, а номера счетов мы заменяем кодами."));
  return box;
}
// В деле или пути несколько счетов: объясняем самый рискованный
function explainRiskiest(accounts) {
  const known = accounts.map(a => state.accountById.get(a)).filter(Boolean).sort((a, b) => b.risk_score - a.risk_score);
  return known.length ? explainBox(known[0].account, `ИИ: объяснить счёт ${known[0].account}`) : null;
}
let asked = { file: "", text: "", data: null };   // последний вопрос: остаётся на месте, если уйти в другой раздел и вернуться
const ASK_EXAMPLES = ["Ночные переводы больше 50 тысяч", "Кому ACC0188 отправил больше всего денег?", "Подозрительные операции 24 ноября", "Сколько денег получил ACC0060?"];
/* Вопрос своими словами: программа показывает, как поняла его, и сама ищет в файле */
function askBox() {
  const input = h("input", { class: "field", id: "ask", type: "text", maxlength: 300, autocomplete: "off", placeholder: "Например: переводы из Астаны больше 500 тысяч" }), out = h("div", { "aria-live": "polite" });
  const button = h("button", { type: "submit", class: "btn" }, "Спросить");
  if (asked.file !== state.file) asked = { file: state.file, text: "", data: null };
  input.value = asked.text;
  function drawAnswer(data) {
    out.replaceChildren(h("div", { class: "stack ask-answer" },
      data.understood.length ? h("div", { class: "row ask-chips" }, h("span", { class: "mute" }, "Поняли так:"), data.understood.map(text => h("span", { class: "state" }, text))) : null,
      h("p", {}, h("b", {}, data.text)), data.note ? h("p", { class: "calm-note" }, data.note) : null,
      data.people.length > 1 ? h("ol", { class: "live-feed ask-people" }, data.people.map(one => h("li", {}, accountLink(one.account), h("span", { class: "mute" }, plural(one.count, "перевод", "перевода", "переводов")), h("span", { class: "sum" }, money(one.amount))))) : null,
      data.tx_ids.length ? h("div", {}, h("h3", { style: "margin-bottom:8px" }, data.people.length ? `Откуда эти цифры: операции ${data.people[0].account}` : "Откуда эти цифры"), rowsTable(data.tx_ids)) : null,
      data.found ? h("p", { class: "small-text mute" }, `${data.by_ai ? "Вопрос понял ИИ" : "Вопрос поняла программа, без ИИ"}. Искала и считала программа, поэтому числа взяты прямо из файла.`) : null));
  }
  async function send(text) {
    input.value = text; button.disabled = true; out.replaceChildren(h("p", { class: "mute" }, "Ищу в файле…"));
    const file = state.file;
    try {
      const data = await (await ask("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ file, question: text }) })).json();
      if (file !== state.file) return;
      asked = { file, text, data };
      if (data.explain) { if (location.hash === "#ai/" + data.explain) show(); else go("ai", data.explain); return; }
      drawAnswer(data);
    } catch (error) { out.replaceChildren(h("p", {}, error.message)); }
    button.disabled = false;
  }
  if (asked.data) drawAnswer(asked.data);
  return h("form", { class: "card stack ask-box", onsubmit: event => { event.preventDefault(); if (input.value.trim()) send(input.value.trim()); } },
    h("label", { class: "label", for: "ask" }, "Спросите о файле своими словами"), h("div", { class: "ask-line" }, input, button),
    h("p", { class: "small-text mute ai-note" }, "Если программа не поймёт вопрос сама, его прочитает Gemini, сервис Google. Номера счетов из файла заменим кодами. Имена клиентов в вопросе не пишите."),
    h("div", { class: "row" }, ASK_EXAMPLES.filter(text => !/ACC\d+/.test(text) || state.accountById.has(text.match(/ACC\d+/)[0])).map(text => h("button", { type: "button", class: "chip", onclick: () => send(tr(text)) }, text))), out);
}
/* Учебный пример: вписываем ошибку в верное предложение, и его проверяет та же программа, что и ответы ИИ */
function trapBox(account) {
  const box = h("div", { class: "card stack trap" }), marked = (text, part, kind) => { const at = part ? text.indexOf(part) : -1; return at < 0 ? text : [text.slice(0, at), h("mark", { class: kind }, part), text.slice(at + part.length)]; };
  const headline = [h("h2", {}, "Что будет, если ИИ ошибётся"), h("p", { class: "lead", style: "margin:0" }, `Учебный пример на счёте ${account}. Ошибку вписали мы сами, это не ответ Gemini. Проверяет её та же программа, которая сверяет с файлом каждый ответ ИИ.`)];
  let chosen = 0;
  function draw(traps) {
    const one = traps[chosen], caught = Boolean(one.bad_verdict);
    box.replaceChildren(...headline,
      h("div", { class: "row", role: "group", "aria-label": "Какую ошибку показать" }, traps.map((trap, i) => h("button", { type: "button", class: "chip", "aria-pressed": String(i === chosen), onclick: () => { chosen = i; draw(traps); box.querySelectorAll(".chip")[i].focus(); } }, trap.name))),
      h("div", { class: "trap-sides", "aria-live": "polite" },
        h("div", { class: "trap-side" }, h("h3", {}, "Как в файле"), h("p", {}, marked(one.good, one.right, "true")), h("p", { class: "trap-verdict" }, one.good_verdict ? `Отклонено по ошибке: ${one.good_verdict}.` : "Проверка пройдена, аналитик это увидит.")),
        h("div", { class: `trap-side ${caught ? "caught" : ""}` }, h("h3", {}, "Ответ с ошибкой"), h("p", {}, marked(one.bad, one.wrong, "false")), h("p", { class: "trap-verdict" }, caught ? [`Остановлено: ${one.bad_verdict}.`, " Вместо такого ответа аналитик увидит справку по правилам."] : "Эту ошибку программа не заметила."))));
  }
  box.replaceChildren(...headline, h("p", { class: "mute" }, "Готовим пример…"));
  ask("/api/trap", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ file: state.file, account }) }).then(answer => answer.json())
    .then(data => data.traps.length ? draw(data.traps) : box.remove()).catch(error => box.replaceChildren(...headline, h("p", {}, error.message)));
  return box;
}
function assistantPage(id) {
  const account = state.accountById.has(id) ? id : state.accounts[0].account, row = state.accountById.get(account);
  const select = picker("ai-account", state.accounts.map(a => ({ value: a.account, title: a.account, risk: a.risk_score, note: a.reasons[0] })), account, value => go("ai", value));
  const box = explainBox(account), own = state.transactions.filter(t => t.sender_account === account || t.receiver_account === account);
  const marked = own.filter(t => t.risk_score >= 40), shown = (marked.length ? marked : own).sort((a, b) => b.risk_score - a.risk_score).slice(0, 6);
  if (box.firstChild.tagName === "BUTTON") box.firstChild.classList.remove("violet");  // здесь это главная кнопка
  return h("section", { class: "page" }, h("div", { class: "wrap" },
    pageHead("ИИ-помощник", h("p", { class: "lead" }, "Спросите о переводах своими словами или выберите счёт, и ИИ объяснит, что на нём было. Числа считает программа, решение принимает аналитик."), null),
    askBox(), h("div", {}, h("h2", { style: "margin-bottom:12px" }, "Объяснить счёт"), h("label", { class: "label", for: "ai-account" }, "Счёт, сначала самые рискованные"), select),
    h("div", { class: "with-side" }, h("div", { class: "card detail" }, box,
      h("div", {}, h("h3", {}, "Что было на этом счёте"), h("p", { class: "small-text mute", style: "margin:6px 0 8px" }, `${marked.length ? "Операции с высоким и средним риском" : "Рискованных операций нет, вот обычные"}: ${shown.length} из ${number(own.length)}, по порядку времени.`), rowsTable(shown.map(row => row.transaction_id)))),
      h("aside", { class: "card side" }, h("h3", {}, `Счёт ${account}`), scoreView(row.risk_score), reasonsView(row.reasons),
        h("div", { class: "stack" }, h("button", { type: "button", class: "btn quiet", onclick: () => openAccount(account) }, "Показать связи счёта")))), trapBox(account)));
}

/* Крипта: второй CSV и связи счетов с кошельками */
const cryptoInput = document.getElementById("crypto-file");
let cryptoState = null;  // { bank, name, file, data } для открытого банковского файла
async function openCrypto(file) {
  const form = new FormData(), bank = state.file;
  form.append("file", bank);
  if (file) form.append("crypto", file, "crypto.csv");
  const data = await (await ask("/api/crypto", { method: "POST", body: form })).json();
  if (bank === state.file) cryptoState = { bank, name: file ? file.name : "", data };
}
function cryptoHelp() {
  const rows = [["timestamp", "дата и время перевода", "2026-11-15 16:08"], ["to_wallet", "кошелёк, куда пришли деньги", "W-1007"], ["amount", "сумма в тенге", "658900"],
    ["from_wallet", "кошелёк, откуда пришли. Можно не указывать", "W-1003"], ["amount_sol", "сколько монет Solana. Можно не указывать", "24.4"]];
  return h("div", { class: "card stack" }, h("h3", {}, "Какой нужен файл"),
    h("p", {}, "Сюда загружают второй файл: переводы на криптокошельки. Банковский файл со счетами загружают кнопкой «Загрузить файл» рядом с меню."),
    h("div", { class: "scroll" }, h("table", {}, h("thead", {}, h("tr", {}, ["Колонка", "Что в ней", "Пример"].map(text => h("th", {}, text)))),
      h("tbody", {}, rows.map(([name, about, example]) => h("tr", {}, h("td", {}, h("b", {}, name)), h("td", {}, about), h("td", {}, example)))))),
    h("div", { class: "row" }, downloadButton("Скачать пример файла", "crypto_demo.csv", () => ["/api/crypto-example.csv"], "btn quiet")),
    h("p", { class: "small-text mute" }, "Все данные в примере вымышленные. Подключаться к настоящему блокчейну не нужно."));
}
function cryptoPage() {
  if (cryptoState && cryptoState.bank !== state.file) cryptoState = null;
  const load = async (button, file) => {
    const text = button.textContent, mine = drawing;
    button.disabled = true; button.textContent = "Ищу связи…";
    messages.querySelectorAll(".bad").forEach(line => line.remove());  // прошлая ошибка уже не про этот файл
    try { await openCrypto(file); if (mine === drawing) show(); } catch (error) { button.disabled = false; button.textContent = text; say(`Файл не загружен. ${error.message}`, "bad"); scrollTo(0, 0); }
  };
  const choose = h("button", { type: "button", class: "btn quiet", onclick: () => { cryptoInput.onchange = () => { const file = cryptoInput.files[0]; cryptoInput.value = ""; if (file) load(choose, file); }; cryptoInput.click(); } }, "Загрузить CSV с криптой");
  const sample = h("button", { type: "button", class: cryptoState ? "btn quiet" : "btn", onclick: () => load(sample, null) }, "Открыть учебный пример");
  const top = [pageHead("Крипта", h("p", { class: "lead" }, "Как деньги уходят из банка в крипту. Загрузите второй файл с криптопереводами, и Outflow найдёт, на каком кошельке вскоре после банковского перевода появилась похожая сумма. Аналитик узнает, на какую биржу отправить запрос, даже если в банке след закончился."), bridgeScene()),
    h("div", { class: "row" }, sample, choose)];
  const wrap = (...parts) => h("section", { class: "page" }, h("div", { class: "wrap" }, top, parts));
  if (!cryptoState) return wrap(cryptoHelp());
  const { data, name } = cryptoState;
  const item = (title, risk, text, graph, extra) => h("article", { class: "card detail" }, h("div", { class: "row between" }, h("h2", {}, title), risk), h("p", {}, text), moneyGraph(graph, { maxScale: 1 }), extra);
  return wrap(
    h("p", { class: "mute" }, `${name ? `Файл ${name}: ` : "Учебный пример: вымышленные переводы Solana, примерный курс 1 SOL = 27 000 ₸. Всего "}${plural(data.count, "перевод", "перевода", "переводов")}, ${plural(data.wallets, "кошелёк", "кошелька", "кошельков")}, ${money(data.total)}${data.total_sol ? ` (${data.total_sol.toLocaleString("ru-RU")} SOL)` : ""}.`),
    data.warnings.map(text => h("p", { class: "note-line" }, text)),
    h("h2", {}, data.links_total ? `${plural(data.links_total, "возможная связь", "возможные связи", "возможных связей")} со счетами` : "Связей со счетами не нашлось"),
    data.links_total ? null : h("p", {}, "Ни одна крупная сумма на кошельках не похожа на деньги, которые перед этим пришли на счёт из открытого банковского файла."),
    data.links.map(l => item(`${l.account} и ${l.wallet}`, h("button", { type: "button", class: "btn quiet", onclick: () => openAccount(l.account) }, `Показать связи ${l.account}`), l.text, l.graph, explainRiskiest([l.account]))),
    data.unclear ? h("p", { class: "mute" }, `Ещё для ${plural(data.unclear, "перевода", "переводов", "переводов")} подошло сразу несколько счетов. Такие связи не показываем, чтобы не угадывать.`) : null,
    data.schemes_total ? h("h2", {}, "Схемы между кошельками") : null,
    data.schemes.map(s => item(s.kind, badge(s.risk), s.text, s.graph)),
    data.links_total > data.links.length || data.schemes_total > data.schemes.length ? h("p", { class: "mute" }, `Показаны первые ${data.links.length} связей и ${data.schemes.length} схем.`) : null,
    h("p", { class: "small-text mute" }, "Пунктир означает предположение: деньги пришли на счёт, и за 3 часа на кошельке появилось 90–100% этой суммы. Совпадение может быть случайным, подтвердить его может только биржа. На оценку риска банковских операций и results.csv крипта не влияет."));
}

/* Операции и счета */
function risksPage() {
  const table = h("div", { class: "card" }), side = h("aside", { class: "card side", "aria-label": "Почему такая оценка" }), chips = h("div", { class: "chips", role: "group", "aria-label": "Уровень риска" });
  const inline = matchMedia("(max-width: 1080px)");   // на узком экране причина раскрывается прямо под строкой
  const isTx = () => query.view !== "accounts", isSecond = () => query.view === "second", note = h("p", { class: "note-line good", hidden: true }, "Здесь ответ отдельной модели. Она не знает наших правил и просто ищет непохожие на остальные переводы среди тех, что не стали красными. Большинство из них обычные. Баллы и results.csv она не меняет."), idOf = row => (isTx() ? row.transaction_id : row.account);
  const columns = () => (isTx() ? [["risk_score", "Риск"], ["transaction_id", "Операция"], ["sender_account", "От кого"], ["receiver_account", "Кому"], ["amount", "Сумма", "num"], ["timestamp", "Когда"], [null, "Почему"]]
    : [["risk_score", "Риск"], ["account", "Счёт"], ["sent_sum", "Отправил", "num"], ["received_sum", "Получил", "num"], [null, "Почему"]]);

  function draw() {
    note.hidden = !isSecond(); chips.hidden = isSecond();
    if (isSecond() && !state.second) {
      const file = state;
      side.hidden = true;
      table.replaceChildren(h("p", { class: "mute", role: "status" }, "Ищу необычные операции…"));
      api("second").then(list => { file.second = list; if (table.isConnected && isSecond()) draw(); }).catch(error => table.replaceChildren(h("p", {}, error.message)));
      return;
    }
    const words = isSecond() ? new Map(state.second.map(one => [one.id, one.words])) : null;
    const source = isSecond() ? state.second.map(one => state.byId.get(one.id)) : isTx() ? state.transactions : state.accounts, text = query.text.trim().toLowerCase();
    const found = source.filter(row => (isSecond() || query.levels.includes(row.risk_level)) && (!text || (isTx()
      ? [row.transaction_id, row.sender_account, row.receiver_account, row.city, tr(row.city), row.channel] : [row.account]).some(v => v.toLowerCase().includes(text))));
    const sign = query.down ? -1 : 1, field = query.sort;
    if (query.sort !== "odd") found.sort((a, b) => sign * (typeof a[field] === "number" ? a[field] - b[field] : String(a[field]).localeCompare(String(b[field]))));
    const counts = {};
    source.forEach(row => { counts[row.risk_level] = (counts[row.risk_level] || 0) + 1; });
    chips.replaceChildren(...Object.keys(LEVELS).map(level => h("button", { type: "button", class: `chip dot-${LEVELS[level]}`, "aria-pressed": String(query.levels.includes(level)), onclick: () => {
      query.levels = query.levels.includes(level) ? query.levels.filter(l => l !== level) : [...query.levels, level];
      query.shown = PAGE_SIZE; draw();
    }, title: `${LIMITS[level]} баллов. Нажмите, чтобы показать или скрыть` }, `${level[0].toUpperCase()}${level.slice(1)} риск (${number(counts[level] || 0)})`)));
    if (!found.length) {
      table.replaceChildren(h("h3", {}, "Ничего не нашлось"), h("p", { class: "mute" }, "Включите другой уровень риска или измените поиск."));
      side.hidden = true;
      return;
    }
    const picked = found.find(row => idOf(row) === query.picked) || (inline.matches ? null : found[0]), rows = found.slice(0, query.shown);
    if (picked && !rows.includes(picked)) rows.push(picked);   // выбрали на картинке операцию, до которой список ещё не дошёл
    const pick = row => {   // строка остаётся на месте, даже если над ней закрылась другая
      const place = () => { const line = table.querySelector(`[data-id="${CSS.escape(idOf(row))}"]`); return line ? line.getBoundingClientRect().top : 0; }, before = place();
      query.picked = inline.matches && row === picked ? null : idOf(row);
      draw();
      scrollBy(0, place() - before);
      table.querySelector(`[data-id="${CSS.escape(idOf(row))}"] button`).focus({ preventScroll: true });
    };
    const cells = row => (isTx() ? [h("td", { class: "name" }, row.sender_account), h("td", { class: "name" }, row.receiver_account), h("td", { class: "num" }, money(row.amount)), h("td", { class: "nowrap" }, inTable(row.timestamp))]
      : [h("td", { class: "num" }, money(row.sent_sum)), h("td", { class: "num" }, money(row.received_sum))]);
    table.replaceChildren(h("div", { class: "scroll" }, h("table", {}, h("thead", {}, h("tr", {}, columns().map(([name, title, cls]) =>
      h("th", { class: cls, "aria-sort": name === query.sort ? (query.down ? "descending" : "ascending") : null }, name ? h("button", { type: "button", onclick: () => {
        query.down = name === query.sort ? !query.down : true; query.sort = name; draw();
      } }, title + (name === query.sort ? (query.down ? " ↓" : " ↑") : "")) : title)))),
    h("tbody", {}, rows.flatMap(row => [h("tr", { class: `pick ${isTx() ? "tx" : "account"}`, "data-id": idOf(row), "aria-selected": String(row === picked), onclick: () => pick(row) },
      h("td", {}, badge(row.risk_score, true)), h("td", { class: "name" }, h("button", { type: "button", class: "linkish", "aria-expanded": inline.matches ? String(row === picked) : null }, idOf(row))), cells(row), h("td", { class: "why" }, h("span", {}, words ? words.get(row.transaction_id).join(". ") : brief(row.reasons[0])))),
      inline.matches && row === picked ? h("tr", { class: "opened" }, h("td", { colspan: columns().length }, side)) : null].filter(Boolean))))),
    found.length > query.shown ? h("button", { type: "button", class: "btn quiet", style: "margin-top:16px", onclick: () => { query.shown += PAGE_SIZE; draw(); } }, `Показать ещё, всего ${number(found.length)}`) : "");
    side.hidden = !picked;
    if (!inline.matches && side.parentElement !== board) board.append(side);
    if (!picked) return;
    const accounts = isTx() ? [...new Set([picked.sender_account, picked.receiver_account])] : [picked.account];
    const age = picked.sender_account_age_days;
    side.replaceChildren(...[h("h3", {}, `${isTx() ? "Операция" : "Счёт"} ${idOf(picked)}`), words && h("div", {}, h("h4", {}, "Что необычно"), reasonsView(words.get(picked.transaction_id)), h("h4", {}, "Что сказали правила")), scoreView(picked.risk_score), reasonsView(picked.reasons),
      isTx() && h("p", { class: "small-text mute" }, `${moment(picked.timestamp)}. ${picked.city}, канал: ${CHANNELS[picked.channel] || picked.channel}. Счёту отправителя ${age === null ? "неизвестно сколько дней" : plural(age, "день", "дня", "дней")}.`),
      !isTx() && h("p", { class: "small-text mute" }, `Отправил ${plural(picked.sent_count, "раз", "раза", "раз")}, получил ${plural(picked.received_count, "раз", "раза", "раз")}.`),
      isTx() ? explainRiskiest(accounts) : explainBox(picked.account),
      h("div", { class: "stack" }, markButton(idOf(picked)),
        isTx() && picked.amount >= state.big_amount && h("button", { type: "button", class: "btn violet", onclick: () => go("graph", "path", picked.transaction_id) }, "Найти, куда ушли деньги"),
        accounts.map(a => h("button", { type: "button", class: "btn quiet", onclick: () => openAccount(a) }, `Показать связи ${a}`)))].filter(Boolean));
  }
  const search = h("input", { class: "field", type: "search", placeholder: "Счёт, операция или город", "aria-label": "Поиск", oninput: () => { query.text = search.value; query.shown = PAGE_SIZE; draw(); } });
  search.value = query.text;
  const board = h("div", { class: "with-side ops" }, table);
  draw();
  inline.addEventListener("change", function turn() { if (board.isConnected) draw(); else inline.removeEventListener("change", turn); });
  return h("section", { class: "page" }, h("div", { class: "wrap" },
    pageHead("Операции", h("div", {}, h("p", { class: "lead" }, `Операция это один перевод. Здесь все переводы и счета из файла с оценкой риска. ${inline.matches ? "Нажмите на строку, и под ней откроется" : "Нажмите на строку, и справа появится"} объяснение.`), h("div", { class: "row", style: "margin-top:18px" }, downloadButton("Скачать оценки, CSV", "results.csv", () => [`/api/results.csv?file=${state.file}`], "btn quiet"), summaryButton("btn quiet"))), scannerScene(row => {
      query = { ...query, view: "tx", text: "", sort: "risk_score", down: true, picked: row.transaction_id, shown: PAGE_SIZE, levels: [...new Set([...query.levels, row.risk_level])] };
      show(); document.querySelector(".side").scrollIntoView({ block: "center" });
    })),
    h("div", { class: "tools" }, h("div", { class: "row" }, segmented("Что показать", [["tx", "Операции"], ["accounts", "Счета"], ["second", "Второе мнение"]], query.view, value => {
      query = { ...query, view: value, sort: value === "second" ? "odd" : "risk_score", down: true, picked: null, shown: PAGE_SIZE }; draw();
    }), chips), search), note, markedView(), board));
}

/* Граф */
const graphModes = mode => h("div", { class: "modes" }, segmented("Что показать", [["path", "Путь денег"], ["account", "Связи счёта"], ["groups", "Группы дел"]], mode, value => value === "groups" ? go("groups") : go("graph", value)));
function graphPage(mode = "path", id = "") {
  const body = h("div", {});
  const page = h("section", { class: "page" }, h("div", { class: "wrap" }, pageHead(mode === "path" ? "Путь денег" : "Связи счёта", h("div", {}, h("p", { class: "lead" }, mode === "path" ? "Выберите крупный перевод: увидите, откуда пришли деньги и куда ушли." : "Выберите счёт: увидите, кто прислал ему деньги и кому он отправил."), graphModes(mode)), riverScene()), body));
  (mode === "account" ? accountView : pathView)(body, id);
  return page;
}
async function pathView(body, id) {
  const mine = drawing;
  let paths;
  try { paths = await api("paths"); } catch (error) { body.replaceChildren(h("p", {}, error.message)); return; }
  if (mine !== drawing) return;
  if (!paths.length && !id) { body.replaceChildren(h("p", {}, `В файле нет переводов от ${money(state.big_amount)}.`)); return; }
  if (id && !paths.some(p => p.id === id)) paths = [{ id, length: 0 }, ...paths];
  const chosen = id || paths[0].id;
  const select = picker("path", paths.filter(p => state.byId.has(p.id)).map(path => {
    const row = state.byId.get(path.id), moved = path.length !== 1;
    return { value: path.id, title: `${money(row.amount)}, ${row.sender_account} → ${row.receiver_account}`, risk: row.risk_score,
      note: inTable(row.timestamp) + (path.length > 1 ? `, путь из ${plural(path.length, "перевода", "переводов", "переводов")}` : ""),
      group: moved ? "Деньги пошли дальше" : "Остались у получателя или след потерялся" };
  }), chosen, value => go("graph", "path", value));
  const result = h("div", { class: "card detail bare" });
  body.replaceChildren(h("label", { class: "label", for: "path" }, `Крупный перевод, от ${money(state.big_amount)}`), select, h("div", { style: "margin-top:22px" }, result));
  fill(result, api("path", { tx: chosen }), data => [
    h("dl", { class: "answers", style: "margin:0" }, [["Кто отправил", data.sources.join(", ")], ["Через кого прошли", data.middle.join(", ") || "ни через кого"], ["К кому пришли", data.receivers.map(r => `${r.account} (${money(r.amount)})`).join(", ")]]
      .map(([name, value]) => h("div", {}, h("dt", {}, name), h("dd", {}, value)))),
    moneyGraph(data, { onNode: openAccount }), legend(true),
    explainRiskiest([...data.sources, ...data.middle, ...data.receivers.map(r => r.account)]),
    h("p", { class: "mute small-text" }, (data.returned ? "Деньги прошли по кругу и вернулись к отправителю. " : "") + "Это предположение: переводы связаны по сумме и времени, между ними не больше 36 часов."),
    rowsTable(data.tx_ids)]);
}
function accountView(body, id) {
  const account = state.accountById.has(id) ? id : state.accounts[0].account, row = state.accountById.get(account);
  const select = picker("account", state.accounts.map(a => ({ value: a.account, title: a.account, risk: a.risk_score, note: a.reasons[0] })), account,
    value => go("graph", "account", value));
  const graph = h("div", { class: "card detail" }), table = h("div", { class: "card", style: "margin-top:26px" });
  const load = () => fill(graph, api("account", { account, steps: accountSteps }), data => {
    table.replaceChildren(h("div", { style: "margin-bottom:22px" }, explainBox(account)), h("h3", { style: "margin-bottom:8px" }, "Операции счёта"), rowsTable(data.tx_ids));
    return [moneyGraph(data, { focus: account, onNode: openAccount }), legend(true),
      h("p", { class: "mute small-text" }, "Слева те, кто прислал деньги, справа те, кому счёт отправил." + (data.hidden ? ` Чтобы граф читался, скрыли менее рискованные счета: ${data.hidden}.` : ""))];
  });
  body.replaceChildren(h("div", { class: "pickers" }, h("div", {}, h("label", { class: "label", for: "account" }, "Счёт, сначала самые рискованные"), select),
    h("div", {}, h("span", { class: "label" }, "Кого показать"), segmented("Кого показать", [[1, "Прямые связи"], [2, "И на шаг дальше"]], accountSteps, value => { accountSteps = value; load(); }))),
  h("div", { class: "with-side", style: "margin-top:22px" }, h("div", {}, graph, table), h("aside", { class: "card side" }, h("h3", {}, `Счёт ${account}`), scoreView(row.risk_score), reasonsView(row.reasons),
    h("div", { class: "stack" }, markButton(account), reportButton(() => ({ account }))))));
  load();
}

/* Проверка */
/* Карточка признака: зачем нужен, что пропадёт без него и что будет, если сдвинуть порог */
function signCard(sign, opened) {
  const { demo } = sign;
  const effect = demo.lost ? `В примере на нём держится ${plural(demo.lost, "операция", "операции", "операций")}: без него они опустятся ниже 70.`
    : demo.cases ? "В примере эти операции остались бы красными и без него, но аналитик не увидел бы, какая это схема."
      : "В примере такой схемы нет, поэтому пользу видно только на придуманных файлах.";
  return h("details", { class: "card sign", id: "sign-" + sign.name, open: opened },
    h("summary", {}, h("span", { class: "sign-name" }, sign.name, sign.own ? h("span", { class: "own" }, "наше правило") : null), h("b", { class: "sign-points" }, `${sign.points} баллов`)),
    h("p", {}, sign.rule),
    h("dl", { class: "sign-why" }, [["Чем помогает аналитику", sign.help], ["Почему такой порог", sign.limit],
      ["Что будет без него", `${effect} На придуманных файлах схем найдено ${sign.found} из ${sign.planted}, а без него ${sign.without}.`]].map(([name, text]) => h("div", {}, h("dt", {}, name), h("dd", {}, text)))),
    h("div", { class: "scroll" }, h("table", { class: "sweep" }, h("thead", {}, h("tr", {}, h("th", {}, "Если сдвинуть порог"), h("th", { class: "num" }, "Нашли схем"), h("th", { class: "num" }, "Ложных тревог, вместе с похожими на схемы"))),
      h("tbody", {}, sign.sweep.map(step => h("tr", { class: step.now ? "now" : null }, h("td", {}, step.text, step.now ? h("b", {}, ", сейчас") : null),
        h("td", { class: "num" }, `${step.found} из ${sign.planted}`), h("td", { class: "num" }, number(step.false))))))));
}
/* Чужие данные: схемы в них спрятали другие люди */
function outsideView(data) {
  const share = (part, all) => `${Math.round(part / all * 100)}%`;
  return h("div", { class: "stack", id: "why-outside" }, h("h2", {}, "Проверка на чужих данных"),
    h("p", { class: "lead" }, "В своих файлах мы сами прячем схемы, поэтому взяли открытые данные, где их спрятали другие люди. Самая честная строка первая: эту часть отложили и правила по ней не настраивали."), h("p", { class: "note-line" }, "Это не точность на настоящих банках: все переводы вымышленные."),
    h("div", { class: "card outside" }, data.sets.map(one => h("div", { class: "outside-row" },
      h("div", {}, h("h3", {}, one.name), h("p", { class: "mute small-text" }, `${number(one.operations)} переводов. ${one.tuned ? "По этой части настраивали правила" : "По этой части правила не настраивали"}`)),
      h("div", {}, h("span", { class: "label" }, one.what === "счетов" ? "Нашли подозрительных счетов" : "Нашли подозрительных операций"), h("div", { class: "bar" }, h("span", {}, `${number(one.now.hits)} из ${number(one.now.bad)}`), h("div", { class: "progress" }, h("i", { style: `width:${one.now.hits / one.now.bad * 100}%` })), h("span", {}, share(one.now.hits, one.now.bad)))),
      h("dl", {}, h("div", {}, h("dt", {}, "Верных среди отмеченных"), h("dd", {}, h("b", {}, share(one.now.hits, one.now.flagged)))))))),
    h("details", { class: "glossary" }, h("summary", {}, "Подробнее: чего мы не находим, что было раньше и откуда данные"),
      h("p", { class: "small-text" }, "Оба банка сделал один автор, а правила настраивали на кредитном союзе. Обе части сети дропов взяты из одного набора."),
      h("ul", { class: "small-text" }, data.sets.map(one => h("li", {}, one.name, ": ", `раньше нашли ${share(one.before.hits, one.before.bad)}, верных среди отмеченных ${share(one.before.hits, one.before.flagged)}`))),
      h("ul", { class: "reasons" }, data.cannot.map(one => h("li", {}, h("b", {}, one.name + ". "), one.why))),
      h("p", { class: "small-text mute" }, "Настоящих клиентов в наборах нет. Суммы перевели в тенге по примерному курсу. Общий результат финтех-банка мы видели дважды, поэтому он мог немного повлиять на правила."),
      h("ul", { class: "small-text" }, [...new Map(data.sets.map(one => [one.source, one.license]))].map(([source, license]) => h("li", {}, h("a", { href: "https://huggingface.co/datasets/" + source, target: "_blank", rel: "noopener" }, source), `, ${license}`)))));
}
/* Сверка с файлом ответов: ответы только сравниваем, баллы от них не меняются */
let compared = null;   // { bank, name, data }
function compareBox() {
  const place = h("div", {}), input = h("input", { type: "file", accept: ".csv,text/csv", hidden: true });
  const button = h("button", { type: "button", class: "btn", onclick: () => input.click() }, "Загрузить ответы, CSV");
  const list = (title, ids, total) => ids.length ? h("details", { class: "glossary" }, h("summary", {}, `${title}: ${number(total)}`), total > ids.length ? h("p", { class: "small-text mute" }, `Показаны первые ${ids.length}.`) : null, rowsTable(ids)) : null;
  function draw() {
    if (!compared || compared.bank !== state.file) { place.replaceChildren(); return; }
    const { data, name } = compared, { now } = data, share = (part, all) => all ? `${Math.round(part / all * 100)}%` : "–";
    place.replaceChildren(h("div", { class: "stack" }, h("p", { class: "small-text mute" }, `Файл ${name}: `, data.how, data.unknown ? ` Номеров, которых нет в открытом файле: ${number(data.unknown)}.` : ""),
      h("div", { class: "compare-stats" }, [[share(now.hits, data.suspicious), `нашли ${number(now.hits)} из ${number(data.suspicious)} подозрительных`], [share(now.hits, now.flagged), `верных среди ${number(now.flagged)} отмеченных`], [number(now.missed), "пропустили"], [number(now.false), "отметили зря"]]
        .map(([value, text]) => h("div", { class: "stat" }, h("b", {}, value), h("span", { class: "mute" }, text)))),
      h("div", { class: "scroll" }, h("table", { class: "sweep" }, h("thead", {}, h("tr", {}, h("th", {}, "Если высоким считать риск"), ["Нашли", "Пропустили", "Отметили зря"].map(text => h("th", { class: "num" }, text)))),
        h("tbody", {}, data.limits.map(one => h("tr", { class: one.limit === 70 ? "now" : null }, h("td", {}, `от ${one.limit}`, one.limit === 70 ? h("b", {}, ", сейчас") : null), [one.hits, one.missed, one.false].map(value => h("td", { class: "num" }, number(value)))))))),
      list("Пропустили", data.missed, now.missed), list("Отметили зря", data.false, now.false)));
  }
  input.onchange = async () => {
    const file = input.files[0], form = new FormData(), bank = state.file, text = button.textContent;
    input.value = "";
    if (!file) return;
    form.append("file", bank); form.append("answers", file, "answers.csv");
    button.disabled = true; button.textContent = "Сверяю…";
    try { compared = { bank, name: file.name, data: await (await ask("/api/compare", { method: "POST", body: form })).json() }; draw(); } catch (error) { place.replaceChildren(h("p", { class: "note-line bad", role: "alert" }, error.message)); }
    button.disabled = false; button.textContent = text;
  };
  draw();
  return h("div", { class: "card stack", id: "why-compare" }, h("h2", {}, "Сверка с файлом ответов"),
    h("p", {}, "Если у вас уже есть ответы к открытому файлу, загрузите их и сразу увидите, что система нашла, пропустила и отметила зря."),
    h("p", { class: "small-text mute" }, "Нужны две колонки: transaction_id и label, где 1 это подозрительная операция, а 0 обычная. Подойдёт и просто список номеров. Ответы мы только сравниваем: баллы от них не меняются, файл не сохраняется."),
    h("div", { class: "row" }, button, input), place);
}
function signsView(data, chosen) {
  return h("div", { class: "stack signs" },
    h("div", {}, h("h2", { id: "why-points" }, "Почему именно столько баллов"), h("p", { class: "lead" }, "Баллы стоят ступенями. Чем больше независимых фактов подтверждают друг друга, тем раньше аналитику стоит посмотреть.")),
    h("dl", { class: "card points" }, data.points.map(step => h("div", {}, h("dt", {}, step.points), h("dd", {}, h("b", {}, step.name), h("p", { class: "mute" }, step.why))))),
    h("div", {}, h("h2", { id: "why-signs" }, "Что будет без каждого правила"), h("p", { class: "lead" }, "Мы выключали правила по одному и двигали пороги. Ложные тревоги считали и на честных переводах, которые похожи на схемы.")),
    data.signs.map(sign => signCard(sign, sign.name === chosen)),
    more("Подробнее: помощь внутри дела и что мы убрали", h("div", { class: "card stack" }, h("h3", {}, "Помощь внутри дела"),
      h("ul", { class: "reasons" },
        h("li", {}, h("b", {}, "Успели бы остановить. "), `Мы проиграли файл кейса по порядку времени, без знания будущего. В ${data.advice.demo.early} из ${data.advice.demo.schemes} схем сигнал пришёл бы раньше последнего перевода.`),
        h("li", {}, h("b", {}, "Возможно, обычный перевод. "), `Из ${data.advice.honest[1]} честных дел, которые система подняла зря, отметку получили ${data.advice.honest[0]}. Из ${data.advice.schemes[1]} дел со схемами её ошибочно получили ${data.advice.schemes[0]}. Это наши придуманные файлы: если мошенник купит старый счёт с историей, отметка может ошибиться, поэтому баллы она не снижает.`),
        h("li", {}, h("b", {}, "Второе мнение. "), `Отдельная модель показывает по 10 необычных операций на файл из тех, что не стали красными. В ${data.second.files} файлах правила пропустили ${number(data.second.missed)} операций схем, модель подсказала ${data.second.model} из них, а простой список самых крупных сумм ${data.second.biggest}. Остальные её подсказки обычные переводы, поэтому на баллы она не влияет.`))),
    h("div", { class: "card stack" }, h("h3", { id: "why-removed" }, "Что мы убрали"), h("p", { class: "mute" }, "Эти признаки не помогали выбрать, что проверять первым."),
      h("ul", { class: "reasons" }, data.removed.map(one => h("li", {}, h("b", {}, one.name + ". "), one.why))))));
}
/* Можно ли верить ИИ: вписанные ошибки, вопросы с известными ответами и настоящие справки Gemini */
/* Первый замер показываем и после исправлений: видно, что в нём было не так */
function firstRun(first) {
  const drafts = Object.values(first.drafts), asked = Object.values(first.questions), passed = drafts.filter(one => one.text).length;
  return h("p", { style: "margin-top:14px;max-width:52em" }, h("b", {}, `Первый замер, ${first.date.split("-").reverse().join(".")}. `),
    `Проверку прошли ${passed} из ${drafts.length} справок, верно понято ${asked.filter(one => one.right).length} из ${asked.length} вопросов. Потом мы дополнили проверку, и она нашла ошибки ещё в ${first.missed.length} из этих ${passed} справок. Например, ИИ спросил клиента о ночном переводе, который сделал другой счёт. Мы исправили подсказку для ИИ: теперь в ней прямо сказано, о каком счёте речь.`);
}
function aiCheckView(data) {
  const sum = (list, name) => list.reduce((all, one) => all + one[name], 0), { guard, guard_kk: guardKk, questions, questions_kk: questionsKk, past, past_ru: pastRu, past_kk: pastKk, ai, first } = data, day = date => date.split("-").reverse().join(".");
  const caughtOf = set => sum(set.kinds, "caught") === sum(set.kinds, "total") ? "Программа поймала все ошибки из нашего набора." : `Из ошибок нашего набора поймано ${sum(set.kinds, "caught")}.`;
  const bar = (name, part, whole) => h("div", { class: "bar" }, h("span", {}, name), h("div", { class: "progress" }, h("i", { style: `width:${whole ? part / whole * 100 : 0}%` })), h("span", {}, `${part} из ${whole}`));
  const list = name => Object.values(ai && ai[name] || {}), heard = name => list(name).filter(one => one.status !== "silent");
  const answers = heard("questions"), answersKk = heard("questions_kk"), drafts = list("drafts"), draftsKk = heard("drafts_kk");
  const count = status => drafts.filter(one => one.status === status).length, got = drafts.length - count("silent"), passed = count("good") + count("fixed");
  const missed = [...(ai && ai.missed || []), ...(ai && ai.missed_kk || [])];
  const silent = ["questions", "questions_kk", "drafts", "drafts_kk"].reduce((all, name) => all + list(name).length - heard(name).length, 0);
  const wrong = ["questions", "questions_kk"].flatMap(name => Object.entries(ai && ai[name] || {}).filter(([, one]) => one.status !== "silent" && !one.right).map(([text]) => text));
  return h("div", { class: "stack ai-check" },
    h("div", {}, h("h2", { id: "why-ai" }, "Можно ли верить ИИ"), h("p", { class: "lead" }, "ИИ не ставит баллы. Он пишет справку о счёте и помогает понять вопрос. Каждый его ответ программа сверяет с файлом, и эту сверку мы тоже проверили.")),
    h("div", { class: "card" }, bar("Поймано вписанных ошибок", sum(guard.kinds, "caught") + sum(guardKk.kinds, "caught"), sum(guard.kinds, "total") + sum(guardKk.kinds, "total")),
      answers.length ? bar("Верно понятых вопросов", [...answers, ...answersKk].filter(one => one.right).length, answers.length + answersKk.length) : null,
      got ? bar("Справок прошли проверку", passed + draftsKk.filter(one => one.text).length, got + draftsKk.length) : null,
      missed.length ? h("p", { class: "small-text", style: "margin-top:12px;max-width:52em" }, `После замера мы снова дополнили проверку. Из принятых справок она отклонила бы ещё ${missed.length}: ${missed.join(", ")}.`) : null,
      h("p", { class: "small-text mute", style: "margin-top:12px;max-width:52em" }, "Ошибки для проверки придумали мы сами, поэтому на новых фразах ИИ результат может быть ниже."), h("a", { class: "btn quiet", href: "#ai", style: "margin-top:14px" }, "Посмотреть пример в разделе «ИИ»")),
    more("Подробнее: каждый вид ошибок, вопросы и прошлые замеры",
    h("div", { class: "card" }, h("h3", {}, "Ловит ли программа ошибки ИИ"), h("p", { class: "mute", style: "margin:6px 0 14px" }, `Взяли ${data.accounts.length} счетов из файла кейса и сами вписали ${plural(sum(guard.kinds, "total"), "ошибку", "ошибки", "ошибок")} в верные предложения. ${caughtOf(guard)} Верные предложения программа пропустила: ${guard.honest[0]} из ${guard.honest[1]}. Слабые места находили и мы, и те, кто проверял сайт: например, чужую дату программа сначала пропускала. Найденное мы исправили и добавили в набор, поэтому на новых фразах ИИ результат может быть ниже.`),
      h("p", { class: "mute", style: "margin:0 0 14px" }, `То же проверили на казахском: вписали ${plural(sum(guardKk.kinds, "total"), "ошибку", "ошибки", "ошибок")}. ${caughtOf(guardKk)}`),
      guard.kinds.map(kind => bar(kind.name, kind.caught, kind.total))),
    h("div", { class: "card" }, h("h3", {}, "Понимает ли вопросы своими словами"), h("p", { class: "mute", style: "margin:6px 0 14px" }, `${questions.length} вопросов на русском и казахском, ответы на которые мы знаем заранее. Ответ верный, если на экране те же операции и та же сумма, что в таблице.`),
      bar("Без ИИ, только программа", questions.filter(one => one.alone).length, questions.length),
      answers.length ? bar("Вместе с Gemini", answers.filter(one => one.right).length, answers.length) : null,
      h("p", { class: "mute", style: "margin:14px 0" }, `Потом добавили ещё ${questionsKk.length} вопросов на казахском, другими словами.`),
      bar("Без ИИ, только программа", questionsKk.filter(one => one.alone).length, questionsKk.length),
      answersKk.length ? bar("Вместе с Gemini", answersKk.filter(one => one.right).length, answersKk.length) : null,
      wrong.length ? h("p", { class: "small-text mute" }, "С Gemini неверно: " + wrong.map(text => `«${text}»`).join(", ") + ".") : null,
      answers.length ? null : h("p", { class: "small-text mute" }, "Новый замер вопросов с Gemini ещё не запускали.")),
    h("div", { class: "card" }, h("h3", {}, "Верны ли справки Gemini"), got
      ? [h("p", { class: "mute", style: "margin:6px 0 14px" }, `Настоящие ответы Gemini о ${plural(got, "счёте", "счетах", "счетах")}, ${day(ai.date)}. Ответ со сбоем аналитик не видит: вместо него показываем справку по правилам.`),
        bar("Прошли проверку сразу", count("good"), got), bar("Исправлены после замечания", count("fixed"), got), bar("Отклонены программой", count("rejected"), got), bar("Назвали самую рискованную операцию", drafts.filter(one => one.main).length, passed),
        draftsKk.length ? [h("p", { class: "mute", style: "margin:14px 0" }, "Справки на казахском:"), bar("Прошли проверку", draftsKk.filter(one => one.text).length, draftsKk.length)] : null]
      : h("p", { class: "mute", style: "margin-top:6px" }, `${first ? "После исправлений замер" : "Этот замер"} ещё не запускали: для него нужен ключ Gemini. Команда: python -m trace_lite.ai_check`),),
    past.length + pastRu.length + pastKk.length || first ? h("div", { class: "card" }, h("h3", {}, "Прошлые замеры"), h("p", { class: "mute", style: "margin:6px 0 14px" }, "После каждого замера мы исправляли указания для ИИ и проверку, поэтому спрашивали заново. Ошибки, которые программа тогда пропустила, теперь она ловит."),
      h("ul", { class: "reasons" }, past.map(one => h("li", {}, `Вопросы, ${day(one.date)}: верно ${one.right} из ${one.asked}`)),
        [...pastRu.map(one => ["русском", one]), ...pastKk.map(one => ["казахском", one])].map(([language, one]) => h("li", {}, `Справки на ${language}, ${day(one.date)}: прошли ${one.passed} из ${one.asked}${one.missed ? `, пропущено ошибочных ${one.missed}` : ""}`))),
      first ? firstRun(first) : null) : null),
    silent ? h("p", { class: "small-text mute" }, `Gemini не ответил на ${plural(silent, "запрос", "запроса", "запросов")}, их в счёт не взяли.`) : null,
    h("p", { class: "small-text mute", style: "max-width:52em" }, "Ошибки и вопросы придумали мы сами. Программа сверяет операции, счета и числа, но не смысл каждой фразы, поэтому справка остаётся черновиком."));
}
/* Небольшие суммы считаем отдельно: общие числа выше можно сравнивать с прежними */
function smallSums(small) {
  const add = (rows, name) => rows.reduce((sum, one) => sum + one[name], 0), { schemes, honest } = small;
  const bar = wrong => one => h("div", { class: "bar small-sum" }, h("span", {}, one.kind),
    h("div", { class: `progress two ${wrong ? "wrong" : ""}` }, h("i", { style: `width:${one.red / one.total * 100}%` }), h("i", { class: "doubt", style: `width:${one.yellow / one.total * 100}%` })),
    h("span", {}, `${one.red} + ${one.yellow} из ${one.total}`));
  return h("div", { class: "card", style: "margin-top:22px" }, h("h3", {}, "Небольшие суммы, до 150 000 ₸"),
    h("p", { class: "mute", style: "margin:6px 0 14px" }, `Отдельная проверка на 40 других файлах, в общие числа выше она не входит. Красными стали ${number(add(schemes, "red"))} из ${number(add(schemes, "total"))} схем, ещё ${number(add(schemes, "yellow"))} жёлтые. У каждой строки сначала красные, потом жёлтые.`),
    schemes.map(bar(false)),
    h("h3", { style: "margin:22px 0 6px" }, "Честные переводы на такие же суммы"),
    h("p", { class: "mute", style: "margin:6px 0 14px" }, `Зря покраснели ${number(add(honest, "red"))} из ${number(add(honest, "total"))} случаев, ещё ${number(add(honest, "yellow"))} стали жёлтыми. Подарки родным выглядят как раздача, поэтому система просит только проверить.`),
    honest.map(bar(true)));
}
// Сколько успеет аналитик за 10 проверок: по делам Outflow и по самым крупным суммам из таблицы
function shortDay(day) {
  const { cases, transactions } = state, percent = value => `${Math.round(value * 100)}%`, sum = list => list.reduce((all, one) => all + one.amount, 0);
  const way = (name, one) => h("div", {}, h("h4", {}, name), h("b", {}, percent(one.money / day.money)), h("p", {}, "денег из схем попало в проверку"),
    h("p", { class: "mute" }, `Найдено ${number(one.schemes)} из ${number(day.schemes)} схем. Не зря: ${percent(one.right / one.checks)} проверок.`));
  const biggest = [...transactions].sort((a, b) => b.amount - a.amount).slice(0, day.checks).map(row => row.transaction_id);
  const open = cases.length > day.checks ? h("p", { class: "quality-hard" }, h("b", {}, "В открытом файле. "), `Первые ${day.checks} дел это ${money(sum(cases.slice(0, day.checks)))} из ${money(sum(cases))}. Среди ${day.checks} самых крупных переводов есть деньги только из ${plural(cases.filter(item => item.tx_ids.some(id => biggest.includes(id))).length, "дела", "дел", "дел")}.`) : null;
  return h("div", { class: "card short-day" }, h("h3", {}, `Если времени хватает только на ${day.checks} проверок`),
    h("p", { class: "mute" }, "С чего начать: с первых дел Outflow или с самых крупных переводов в таблице? Сравнили на 20 придуманных файлах, где есть и схемы, и похожие на них честные переводы."),
    h("div", { class: "short-ways" }, way("Первые дела Outflow", day.cases), way("Самые крупные переводы", day.biggest)), open);
}
function checkPage(chosen) {
  const result = h("div", {}), signs = h("div", {}), trust = h("div", {}), outside = h("div", {}), compareCard = compareBox();
  // По ссылке с главной сразу показываем чужие данные. Части выше приходят позже и сдвигают страницу, поэтому едем после каждой
  const toOutside = () => { if (chosen === "outside" && outside.firstChild) outside.scrollIntoView(); };
  api("ai-check").then(data => { trust.replaceChildren(aiCheckView(data)); toOutside(); }).catch(error => trust.replaceChildren(h("p", {}, error.message)));
  api("outside").then(data => { outside.replaceChildren(outsideView(data)); toOutside(); }).catch(error => outside.replaceChildren(h("p", {}, error.message)));
  api("signs").then(data => {
    signs.replaceChildren(signsView(data, chosen));
    const card = chosen && chosen !== "outside" && document.getElementById("sign-" + chosen);
    if (card) card.scrollIntoView({ block: "center" });
  }).catch(error => signs.replaceChildren(h("p", {}, error.message)));
  // Числа посчитаны заранее, см. make_check.py
  async function run() {
    result.replaceChildren(h("p", { class: "loading", role: "status" }, "Открываем результат проверки…"));
    state.checking = true;
    try { state.check = await api("check"); show(); } catch (error) {
      result.replaceChildren(h("div", { class: "stack", style: "justify-items:start" }, h("p", {}, error.message), h("button", { type: "button", class: "btn", onclick: run }, "Попробовать ещё раз")));
    }
    state.checking = false;
  }
  function show() {
    const data = state.check, percent = value => value < 1 && value >= 0.995 ? `${String(Math.floor(value * 1000) / 10).replace(".", ",")}%` : `${Math.round(value * 100)}%`;   // 99,8% не округляем до 100%
    const honest = [...data.honest].sort((a, b) => b.wrong / b.total - a.wrong / a.total);   // худшие сверху, их не прячем
    const wrongBar = one => h("div", { class: "bar" }, h("span", {}, one.kind), h("div", { class: "progress wrong" }, h("i", { style: `width:${one.wrong / one.total * 100}%` })), h("span", {}, `${one.wrong} из ${one.total}`));
    const schemes = data.schemes.reduce((sum, one) => ({ found: sum.found + one.found, planted: sum.planted + one.planted }), { found: 0, planted: 0 });
    result.replaceChildren(h("section", { class: "card quality", "aria-labelledby": "quality" }, h("h2", { id: "quality" }, "Качество проверки"),
      h("p", { class: "mute" }, `Придумали 20 файлов, в них ${plural(data.operations, "операция", "операции", "операций")}. Мы знаем, какие из них подозрительные, поэтому можем посчитать ошибки.`),
      h("div", { class: "quality-row" }, [["Найдено", `${number(data.hits)} из ${number(data.planted)}`, "подозрительных операций"], ["Ложные тревоги", number(data.false), "обычных операций отметили зря"],
        ["Точность", percent(data.precision), "отмеченных операций и правда были из схем"], ["Полнота", percent(data.recall), "спрятанных подозрительных операций нашли"]]
        .map(([name, value, text]) => h("div", { class: "stat" }, h("h3", {}, name), h("b", {}, value), h("span", { class: "mute" }, text)))),
      h("p", { class: "quality-hard" }, h("b", {}, "Схемы целиком. "), `Найдено ${number(schemes.found)} из ${number(schemes.planted)} схем, это ${percent(schemes.found / schemes.planted)}. Схема найдена, если красной стала хотя бы половина её операций. Из ${number(data.planted - data.hits)} пропущенных операций ${number(data.missed_in_found)} относятся к уже найденным схемам.`),
      h("p", { class: "quality-hard" }, h("b", {}, "Проверка труднее. "), `Если добавить честные переводы, похожие на схемы, ложных тревог станет ${number(data.hard.false)}, а точность ${percent(data.hard.precision)}.`)),
    shortDay(data.short_day),
    h("div", { class: "card", style: "margin-top:22px" }, h("h3", {}, "Честные переводы, похожие на схемы"), h("p", { class: "mute", style: "margin:6px 0 14px" }, "Здесь система ошибается чаще всего: сколько таких случаев она отметила зря. Крупный перевод новому человеку по одной таблице не отличить от кражи, поэтому здесь нужен звонок клиенту, и решение принимает человек."),
      honest.slice(0, 5).map(wrongBar)),
    smallSums(data.small),
    more("Подробнее: каждый вид схем и остальные честные переводы",
      h("div", {}, h("h3", { style: "margin-bottom:10px" }, "Сколько схем каждого вида нашли"), data.schemes.map(s => h("div", { class: "bar" }, h("span", {}, s.kind),
        h("div", { class: "progress" }, h("i", { style: `width:${s.found / s.planted * 100}%` })), h("span", {}, `${s.found} из ${s.planted}`))), glossary()),
      h("div", {}, h("h3", { style: "margin-bottom:10px" }, "Остальные честные переводы, отмечены зря"), honest.slice(5).map(wrongBar))),
    h("p", { class: "mute small-text", style: "margin-top:22px;max-width:52em" }, "Схема найдена, если высокий риск получила хотя бы половина её операций. Данные придумали мы сами, поэтому это не точность на реальных переводах и не оценка жюри."));
    rollNumbers(result); toOutside();
  }
  if (state.check) show(); else run();
  return h("section", { class: "page" }, h("div", { class: "wrap" }, pageHead("Проверка",
    h("p", { class: "lead" }, "Проверяем сами себя: насколько можно верить оценкам. Главные цифры сверху, всё остальное под словом «Подробнее»."), sieveScene()),
    h("div", { class: "jump", role: "group", "aria-label": "Части страницы" }, [["Сколько нашли", () => result], ["Можно ли верить ИИ", () => document.getElementById("why-ai")], ["Чужие данные", () => outside], ["Сверка с ответами", () => compareCard], ["Почему столько баллов", () => document.getElementById("why-points")], ["Каждое правило", () => document.getElementById("why-signs")], ["Что убрали", () => document.getElementById("why-removed")]]
      .map(([name, place]) => h("button", { type: "button", class: "chip", onclick: () => { const spot = place(), closed = spot?.closest("details"); if (closed) closed.open = true; spot?.scrollIntoView({ behavior: calmMotion.matches ? "auto" : "smooth" }); } }, name))), result, trust, outside, compareCard, signs));
}
const simple = (title, text, more) => h("section", { class: "page" }, h("div", { class: "wrap" }, pageHead(title, h("div", {}, h("p", { class: "lead" }, text), more), null)));

/* Меню на телефоне: все разделы сразу, без прокрутки вбок */
const menuButton = document.getElementById("menu"), tabs = document.getElementById("tabs");
function openMenu(on) {
  tabs.classList.toggle("open", on);
  menuButton.setAttribute("aria-expanded", String(on));
  moreButton.setAttribute("aria-expanded", String(on));
  menuButton.setAttribute("aria-label", on ? "Закрыть меню" : "Меню");
}
menuButton.addEventListener("click", () => openMenu(!tabs.classList.contains("open")));
// На телефоне главные разделы всегда под большим пальцем, остальные открывает «Ещё»
const moreButton = h("button", { type: "button", "aria-controls": "tabs", "aria-expanded": "false", onclick: () => menuButton.click() }, h("i", { "aria-hidden": "true" }, "•••"), "Ещё");
const dock = h("nav", { class: "dock", "aria-label": "Главные разделы" }, ["cases", "risks", "graph", "ai"].map(name => {
  const link = tabs.querySelector(`[href="#${name}"]`).cloneNode(true);
  link.removeAttribute("title");
  return link;
}), moreButton);
document.body.append(dock);
tabs.addEventListener("click", event => { if (event.target.closest("a")) openMenu(false); });
document.addEventListener("click", event => { if (!event.target.closest(".nav, .dock")) openMenu(false); });
document.addEventListener("keydown", event => { if (event.key === "Escape" && tabs.classList.contains("open")) { openMenu(false); menuButton.focus(); } });

/* Переходы и файл */
const PAGES = { home: homePage, ai: assistantPage, crypto: cryptoPage, cases: casesPage, groups: groupsPage, risks: risksPage, graph: graphPage, live: livePage, duel: duelPage, robot: robotPage, check: checkPage };
// Эти страницы открываются внутри других разделов, в меню их нет. Старые адреса работают
const INSIDE = { robot: "duel", groups: "graph", crypto: "" };
const HOME_TITLE = document.title;
function show() {
  if (!state) return;
  let parts;
  try { parts = location.hash.slice(1).split("/").map(decodeURIComponent); } catch (error) { parts = ["home"]; }
  if (parts[0] === "main") return;
  const name = Object.hasOwn(PAGES, parts[0]) ? parts[0] : "home";
  const tab = "#" + (INSIDE[name] ?? name);   // какой пункт меню подсветить
  drawing += 1;
  openMenu(false);
  document.documentElement.dataset.page = name === "home" ? "home" : "work";
  document.title = name === "home" ? HOME_TITLE : `${name === "crypto" ? "Крипта" : tabs.querySelector(`[href="${tab}"]`).textContent.trim()} · Outflow`;
  const page = PAGES[name](...parts.slice(1).filter(Boolean));
  main.replaceChildren(page);
  scrollTo(0, 0);
  // Внутри одного раздела меняется только рабочая часть, шапка стоит на месте
  page.classList.add(main.dataset.section === name ? "swap" : "arrive");
  main.dataset.section = name;
  page.dispatchEvent(new Event("shown"));
  rollNumbers(page);
  dock.querySelectorAll("a").forEach(link => link.hash === tab ? link.setAttribute("aria-current", "page") : link.removeAttribute("aria-current"));
  moreButton.classList.toggle("here", name !== "home" && !dock.querySelector("[aria-current]"));
  document.querySelectorAll(".tabs a").forEach(link => {
    if (link.hash !== tab) { link.removeAttribute("aria-current"); return; }
    link.setAttribute("aria-current", "page");
    link.parentElement.scrollLeft = link.offsetLeft - 18;  // на телефоне вкладки не помещаются в строку
    moveMarker(link);
  });
}
function open(data, name) {
  const check = state && state.check;
  endTour();   // показ идёт по делам прежнего файла
  state = { ...data, check, name: name || "" };
  state.byId = new Map(data.transactions.map(t => [t.transaction_id, t]));
  state.accountById = new Map(data.accounts.map(a => [a.account, a]));
  state.oneYear = data.transactions[0].timestamp.slice(0, 4) === data.transactions[data.transactions.length - 1].timestamp.slice(0, 4);
  query = { ...query, text: "", picked: null, shown: PAGE_SIZE, levels: ["высокий", "средний"] };
  recall();
  document.getElementById("filename").textContent = name ? `Открыт файл ${name}` : "Открыт пример, все данные в нём вымышленные";
  messages.replaceChildren();
  data.warnings.forEach(text => say(text));
}
// Перед выбором файла показываем, какой он должен быть. Перетащить файл на страницу можно сразу, без этого окна
const FILE_COLUMNS = [["transaction_id", "номер перевода", "T000001"], ["timestamp", "дата и время", "2026-11-14 03:12"], ["sender_account", "счёт, с которого отправили", "ACC0144"],
  ["receiver_account", "счёт, на который пришли деньги", "ACC0066"], ["amount", "сумма в тенге", "247500"], ["channel", "как платили, можно не заполнять", "mobile"],
  ["city", "город, можно не заполнять", "Астана"], ["sender_account_age_days", "сколько дней счёту отправителя, можно не заполнять", "254"]];
const fileHelp = h("dialog", { class: "file-help", "aria-labelledby": "file-help-title" },
  h("h2", { id: "file-help-title", tabindex: "-1", autofocus: "" }, "Какой нужен файл"),
  h("p", { class: "note-line" }, h("span", {}, h("b", {}, "Это демо, не загружайте данные настоящих клиентов."), " ", /^(localhost|127\.|\[::1\])/.test(location.hostname)
    ? "Файл обрабатывается на этом компьютере, программа держит его только в памяти."
    : "Файл обрабатывает облачный сервер Vercel в США. Он держит файл только в памяти и не сохраняет на диск.", " ", "Копия останется в вашем браузере, её удалит кнопка «Вернуть пример».")),
  h("p", {}, "Таблица переводов в формате CSV или Excel (.xlsx). Если колонки названы иначе, мы покажем их и спросим, что где. Нужны дата и время, два счёта и сумма, остальное по возможности:"),
  h("dl", {}, FILE_COLUMNS.map(([name, about, example]) => h("div", {}, h("dt", {}, name), h("dd", {}, about), h("dd", { class: "mute" }, example)))),
  h("p", { class: "small-text" }, "Есть файл с криптопереводами?", " ", h("a", { class: "linkish", href: "#crypto", onclick: () => fileHelp.close() }, "Открыть «Крипту»")),
  h("p", { class: "small-text mute" }, "В примере 913 вымышленных переводов, его можно сразу загрузить."),
  h("div", { class: "row" }, h("button", { type: "button", class: "btn", onclick: () => { fileHelp.close(); document.getElementById("file").click(); } }, "Выбрать файл"),
    downloadButton("Скачать пример", "outflow_example.csv", () => ["/api/example.csv"], "btn quiet"),
    h("button", { type: "button", class: "linkish", onclick: () => fileHelp.close() }, "Закрыть")));
fileHelp.addEventListener("click", event => { if (event.target === fileHelp) fileHelp.close(); });   // нажатие мимо окна
document.body.append(fileHelp);
const chooseFile = () => { if (tour && !tour.light) endTour(); if (!fileHelp.open) fileHelp.showModal(); };
async function upload(file, choice, columns) {
  if (!file) return;
  if (/\.json$/i.test(file.name)) { openShift(file); return; }   // перетащили файл с решениями, а не с переводами
  fileHelp.close();
  document.querySelectorAll("[data-upload]").forEach(b => { b.disabled = true; b.textContent = "Проверяю…"; });
  try {
    const isExcel = /\.xlsx?$/i.test(file.name), copy = isExcel ? await (await ask("/api/excel", { method: "POST", body: file })).blob() : new Blob([await file.arrayBuffer()]), csv = choice ? withColumns(copy, choice) : copy;  // копия: файл на диске могут изменить или удалить
    const data = await (await ask("/api/file", { method: "POST", body: await packed(csv) })).json();
    if (choice) rememberColumns(columns, choice);
    ownFile = { id: data.file, name: file.name, csv };
    await keepFile(ownFile).catch(() => { /* память браузера закрыта: файл проживёт до обновления страницы */ });
    open(data, file.name);
    say(`Файл ${file.name} загружен: ${plural(data.transactions.length, "операция", "операции", "операций")}, ${plural(data.cases.length, "дело", "дела", "дел")}.`, "good", demoButton());
    const next = data.cases.length ? "home" : "risks";   // сначала анимация по новому файлу, к делам ведёт кнопка «Разобрать дела»
    if (location.hash === `#${next}`) show(); else go(next);
  } catch (error) { messages.replaceChildren(); if (error.found) askColumns(file, error.found); else say(`Файл не загружен. ${error.message}`, "bad", h("button", { type: "button", onclick: chooseFile }, "Какой нужен файл")); scrollTo(0, 0); }
  document.querySelectorAll("[data-upload]").forEach(b => { b.disabled = false; b.textContent = "Загрузить файл"; });
}

document.querySelectorAll("[data-upload]").forEach(b => b.addEventListener("click", chooseFile));
document.getElementById("file").addEventListener("change", event => { upload(event.target.files[0]); event.target.value = ""; });
document.querySelectorAll("[data-theme-switch]").forEach(button => button.addEventListener("click", () => {
  const theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = theme;
  dispatchEvent(new Event("recolor"));   // картинки и 3D берут новые цвета
  try { localStorage.setItem("trace-theme", theme); } catch (error) { /* запоминать негде */ }
}));
const motionButton = document.getElementById("motion"), motionText = () => { motionButton.textContent = calmMotion.matches ? "Включить анимацию" : "Выключить анимацию"; document.documentElement.classList.toggle("calm", calmMotion.matches); };
motionButton.addEventListener("click", () => {
  try { localStorage.setItem("outflow-motion", calmMotion.matches ? "on" : "off"); } catch (error) { /* запоминать негде */ }
  motionText(); show();
});
motionText();
const drop = document.getElementById("drop");
addEventListener("dragover", event => { event.preventDefault(); if (event.dataTransfer.types.includes("Files")) drop.hidden = false; });
addEventListener("dragleave", event => { if (!event.relatedTarget) drop.hidden = true; });
addEventListener("drop", event => { event.preventDefault(); drop.hidden = true; upload(event.dataTransfer.files[0]); });
addEventListener("hashchange", () => { messages.querySelectorAll(".bad").forEach(line => line.remove()); show(); });
addEventListener("pointerdown", event => document.querySelectorAll(".picker").forEach(box => box.closeIfOutside(event.target)));
const demoButton = () => h("button", { type: "button", onclick: async () => { await forgetFile().catch(() => {}); location.hash = "home"; location.reload(); } }, "Вернуть пример");
async function start() {
  ownFile = await readFile().catch(() => null) || null;
  if (ownFile) {
    try {
      const data = await (await ask(`/api/file?file=${ownFile.id}`)).json();
      open(data, ownFile.name);
      show();
      say(`Открыт ваш файл ${ownFile.name}.`, "good", demoButton());
      return;
    } catch (error) { ownFile = null; }  // файл не открылся: показываем демо-данные
  }
  open(await (await ask("/api/file")).json());
  show();
}
langReady.then(start).catch(() => { main.replaceChildren(simple("Данные не открылись", "Обновите страницу. Если программа запущена на вашем компьютере, перезапустите её командой python app.py.")); });
