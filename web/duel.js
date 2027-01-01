// Дуэль: человек собирает схему, а настоящие правила сервера пробуют её поймать. Рельеф показывает слепые зоны правил.
"use strict";

const DUEL_PLANS = {
  chain: { name: "Цепочка", about: "Деньги идут от дропа к дропу, каждый оставляет себе долю.", people: [2, 8], who: "Дропов в цепочке" },
  split: { name: "Разделить", about: "Сумму делят на части, а потом собирают на одном счёте.", people: [2, 6], who: "Частей" },
  ring: { name: "Кольцо", about: "Деньги проходят круг и возвращаются к отправителю.", people: [2, 5], who: "Дропов в круге" },
  spread: { name: "Раздробить", about: "Сумму сразу раздают многим людям небольшими частями.", people: [2, 12], who: "Получателей" },
};
const DUEL_PAUSES = [2, 10, 30, 60, 120, 180, 240, 360, 480, 720, 1440, 2880], DUEL_FEES = [0, 5, 10, 15, 20, 25, 30, 40, 50];
const DUEL_AMOUNTS = [50, 100, 200, 300, 396, 500, 700, 900, 990, 1500, 2000, 3000, 5000].map(thousands => thousands * 1000);
const DUEL_WORDS = {
  caught: { title: "Пойман", note: "Правила отметили высоким риском половину переводов или больше. Очко Outflow." },
  partial: { title: "Почти ушёл", note: "Правила увидели только часть схемы. Ничья: аналитик заметит первый перевод, но не весь путь." },
  slipped: { title: "Ушёл", note: "Ни один перевод не получил высокий риск. Очко вам, а нам подсказка, какое правило усилить." },
};
let duelPlan = { plan: "chain", amount: 7, people: 4, pause: 2, fee: 2 };  // amount, pause и fee хранят номер в списке
// Сколько шли деньги: 90 мин, 5 ч или 6 дней
function duelTime(minutes) {
  const days = Math.round(minutes / 1440);
  if (minutes < 1) return "сразу";
  return minutes < 120 ? `за ${minutes} мин` : days > 1 && Math.abs(minutes - days * 1440) < 60 ? `за ${plural(days, "день", "дня", "дней")}` : `за ${Math.round(minutes / 60)} ч`;
}
// Цена обмана: сколько дошло и сколько осталось у посредников. Копейки от деления суммы на части не считаем
function duelCost(data) {
  const { amount } = data, lost = amount - data.arrived;
  if (lost < amount / 100) return [`До конца доходит вся сумма: ${money(amount)}, ${duelTime(data.minutes)}.`];
  return [`До конца доходит ${money(data.arrived)} из ${money(amount)}, ${duelTime(data.minutes)}.`, `У посредников остаётся ${money(lost)}.`,
    data.verdict === "slipped" && lost > amount / 2 ? "Обмануть можно, но невыгодно: больше половины денег не доходит." : null].filter(Boolean);
}
const pauseText = minutes => (minutes < 60 ? `${minutes} мин` : minutes < 1440 ? `${minutes / 60} ч` : plural(minutes / 1440, "день", "дня", "дней"));

function duelScore(add) {
  let score = { caught: 0, partial: 0, slipped: 0 };
  try { score = { ...score, ...JSON.parse(localStorage.getItem("outflow-duel")) }; } catch (error) { /* счёт начинаем заново */ }
  if (add) {
    score[add] += 1;
    try { localStorage.setItem("outflow-duel", JSON.stringify(score)); } catch (error) { /* запоминать негде */ }
  }
  return score;
}

// Ярче всего слепые зоны: их человек и ищет. Пойманное приглушено
const DUEL_LEGEND = [["slipped", "слепая зона, пропустили"], ["partial", "заметили часть"], ["caught", "поймали"]];
const duelColors = place => { const style = getComputedStyle(place); return Object.fromEntries(DUEL_LEGEND.map(([name]) => [name, style.getPropertyValue(`--duel-${name}`).trim()])); };

/* Рельеф: столбик это вариант схемы, высота это средний риск. look() отдаёт карту и выбранную клетку */
function duelTerrain(look, onpick) {
  let heights = [], raised = [], shape = "", drop = null, falling = false, spot = null, last = 0, theme = null, paintCell = null;
  const box = living((pen, { w, h: tall, t, mouse, c }) => {
    const { map, col, row } = look();
    if (!map) return null;
    const cols = map.pauses.length, rows = map.across.length, small = w < 520;
    const side = Math.min((w - (small ? 62 : 90)) / (cols + rows), (tall - (small ? 130 : 192)) / (cols + rows) * 2), flat = side / 2;
    const peak = small ? 70 : 118, left = w / 2 - (cols - rows) * side / 2, top = peak + (small ? 42 : 26);
    const at = (i, j, up = 0) => [left + (i - j) * side, top + (i + j) * flat - up];
    if (shape !== `${cols}x${rows}`) { shape = `${cols}x${rows}`; [heights, raised] = [0, 0].map(() => map.cells.map(line => line.map(() => 0))); }
    const soft = speed => 1 - Math.exp(-Math.min(0.1, Math.max(0, t - last)) * speed);   // одинаково плавно на любом экране
    if (falling) { falling = false; drop = t; }
    const wave = drop === null ? 99 : t - drop, calm = calmMotion.matches;
    map.cells.forEach((line, j) => line.forEach((cell, i) => {
      const goal = 5 + (cell.risk / 95) ** 2 * peak, late = Math.max(0, t - (i + j) * 0.03);
      heights[j][i] = calm ? goal : lerp(heights[j][i], late > 0 ? goal : 0, soft(8));
    }));
    const inside = (points, x, y) => points.reduce((sum, [ax, ay], k) => {
      const [bx, by] = points[(k + 1) % points.length];
      return sum + Math.sign((bx - ax) * (y - ay) - (by - ay) * (x - ax));
    }, 0);
    const lift = (i, j) => {   // волна от упавшей монеты
      const far = Math.hypot(i - col, j - row), age = wave - far * 0.07;
      return age > 0 && age < 0.8 && !calm ? Math.sin(age / 0.8 * Math.PI) * 20 * Math.exp(-far / 6) : 0;
    };
    let over = null;
    if (mouse.on) for (let j = 0; j < rows; j++) for (let i = 0; i < cols; i++) {   // ближние столбики перекрывают дальние
      const up = heights[j][i], body = [at(i, j, up), at(i + 1, j, up), at(i + 1, j), at(i + 1, j + 1), at(i, j + 1), at(i, j + 1, up)];
      if (Math.abs(inside(body, mouse.x, mouse.y)) === body.length && (!over || i + j >= over.i + over.j)) over = { i, j };
    }
    if (theme !== c) { theme = c; paintCell = duelColors(box); }   // новая тема, новые цвета
    const face = (points, color, shade) => {
      pen.beginPath(); points.forEach(([x, y], k) => (k ? pen.lineTo(x, y) : pen.moveTo(x, y))); pen.closePath();
      pen.fillStyle = color; pen.fill();
      if (shade) { pen.fillStyle = `rgb(0 0 0 / ${shade})`; pen.fill(); }
      pen.strokeStyle = c.card; pen.lineWidth = 1; pen.stroke();
    };
    for (let sum = 0; sum <= cols + rows - 2; sum++) for (let j = Math.max(0, sum - cols + 1); j <= Math.min(rows - 1, sum); j++) {
      const i = sum - j, up = heights[j][i] + lift(i, j) + (raised[j][i] = lerp(raised[j][i], over && over.i === i && over.j === j ? 6 : 0, calm ? 1 : soft(14))), color = paintCell[map.cells[j][i].verdict];
      face([at(i, j + 1, up), at(i + 1, j + 1, up), at(i + 1, j + 1), at(i, j + 1)], color, 0.34);
      face([at(i + 1, j, up), at(i + 1, j + 1, up), at(i + 1, j + 1), at(i + 1, j)], color, 0.56);
      face([at(i, j, up), at(i + 1, j, up), at(i + 1, j + 1, up), at(i, j + 1, up)], color, 0);
      if (over && over.i === i && over.j === j) { pen.fillStyle = "rgb(255 255 255 / .28)"; pen.fill(); }
    }
    // Монета над выбранным вариантом видна всегда, даже если столбик закрыт соседями
    const fall = calm ? 1 : clamp(wave / 0.32), hang = (wave < 0.32 ? (1 - fall * fall) * 120 : 0) + (calm ? 0 : Math.sin(t * 2.6) * 3);
    // Монета переезжает к новому варианту по рельефу, высоту между столбиками берём средней
    if (!spot || calm) spot = { col, row };
    spot = { col: lerp(spot.col, col, soft(9)), row: clamp(lerp(spot.row, row, soft(9)), 0, rows - 1) };
    const i0 = Math.floor(spot.col), j0 = Math.floor(spot.row), i1 = Math.min(cols - 1, i0 + 1), j1 = Math.min(rows - 1, j0 + 1);
    const ground = lerp(lerp(heights[j0][i0], heights[j0][i1], spot.col - i0), lerp(heights[j1][i0], heights[j1][i1], spot.col - i0), spot.row - j0);
    last = t;
    const [x, y] = at(spot.col + 0.5, spot.row + 0.5, ground + lift(spot.col, spot.row)), size = small ? 9 : 14;
    pen.strokeStyle = c.ink; pen.lineWidth = 2; pen.beginPath(); pen.moveTo(x, y); pen.lineTo(x, y - 22 - hang); pen.stroke();
    pen.fillStyle = c.ink; pen.beginPath(); pen.arc(x, y - 22 - size - hang, size, 0, 7); pen.fill(); pen.strokeStyle = c.card; pen.stroke();
    pen.fillStyle = c.card; pen.font = `700 ${size * 1.3}px Onest, sans-serif`; pen.textAlign = "center"; pen.textBaseline = "middle"; pen.fillText("₸", x, y - 21 - size - hang);
    // Подписи по двум ближним краям
    pen.fillStyle = c.mute; pen.font = `500 ${small ? 10.5 : 13}px Onest, sans-serif`; pen.textBaseline = "top";
    map.pauses.forEach((value, i) => { if ((i % (small ? 5 : 2) || i === 10) && i !== cols - 1) return; const [px, py] = at(i + 0.5, rows); pen.textAlign = "right"; pen.fillText(pauseText(value), px - 6, py + 5); });
    map.across.forEach((value, j) => { if (j % (small ? 4 : 2) || (rows - j < 2 && rows > 5)) return; const [px, py] = at(cols, j + 0.5); pen.textAlign = "left"; pen.fillText(map.by === "fee" ? `${value}%` : String(value), px + 7, py + 5); });
    if (!over) return null;
    const cell = map.cells[over.j][over.i], what = map.by === "fee" ? `комиссия ${map.across[over.j]}%` : plural(map.across[over.j], "получатель", "получателя", "получателей");
    return { text: `Пауза ${pauseText(map.pauses[over.i])}, ${what}: ${DUEL_WORDS[cell.verdict].title.toLowerCase()}. Высокий риск у ${cell.caught} из ${cell.total} переводов, средний балл по схеме ${cell.risk}`, open: () => onpick(over.i, over.j) };
  }, "Столбик это вариант схемы, высота это средний балл всех её переводов");
  box.classList.add("terrain");
  const canvas = box.querySelector("canvas");
  // На телефоне нет наведения: сначала сообщаем холсту место касания, потом сработает нажатие
  canvas.addEventListener("pointerdown", event => canvas.dispatchEvent(new PointerEvent("pointermove", { clientX: event.clientX, clientY: event.clientY })));
  box.redraw = () => { if (calmMotion.matches) canvas.dispatchEvent(new Event("pointerleave")); };   // без движения холст рисуется только по событию
  box.hit = () => { falling = true; };
  return box;
}

/* Лучшая лазейка: вариант, где схему не поймали, а мошенник меньше ждёт и меньше теряет */
function duelLoophole(map) {
  let best = null;
  map.cells.forEach((line, j) => line.forEach((cell, i) => {
    if (cell.verdict === "caught") return;
    const price = (cell.verdict === "partial" ? 100 : 0) + i + j;
    if (!best || price < best.price) best = { i, j, price };
  }));
  return best;
}
// Что изменить, чтобы исход стал другим: ближайший вариант вдоль каждой стороны карты
function duelAdvice(map, col, row) {
  const caught = map.cells[row][col].verdict === "caught", other = cell => (cell.verdict === "caught") !== caught, found = [];
  const pause = map.pauses.map((_, i) => i).filter(i => other(map.cells[row][i])).sort((a, b) => Math.abs(a - col) - Math.abs(b - col))[0];
  const cross = map.across.map((_, j) => j).filter(j => other(map.cells[j][col])).sort((a, b) => Math.abs(a - row) - Math.abs(b - row))[0];
  if (pause !== undefined) found.push(`пауза ${pauseText(map.pauses[pause])}`);
  if (cross !== undefined) found.push(map.by === "fee" ? `комиссия ${map.across[cross]}%` : plural(map.across[cross], "получатель", "получателя", "получателей"));
  if (!found.length) return caught ? "Рядом лазеек нет: ни пауза, ни второй параметр отдельно не помогут." : "Одним параметром это не исправить: здесь правилам нужен новый признак.";
  return caught ? `Ближайший вариант, который поймать уже не получится: ${found.join(" или ")}.` : `Граница правила рядом: здесь бы поймали, если ${found.join(" или ")}.`;
}

/* План и ползунки. changed() после любого изменения, remap() когда карту слепых зон нужно пересчитать */
function duelControls(setup, changed, remap = () => {}) {
  const spread = () => setup.plan === "spread", about = h("p", { class: "mute small-text" });
  function slider(title, limits, read, write, show) {
    const value = h("output", {}), input = h("input", { type: "range", min: 0, max: 20, "aria-label": title }), name = h("span", {}, title);
    const box = h("label", { class: "duel-slider" }, h("span", { class: "row between" }, name, value), input);
    const [low, high] = limits();
    input.min = low; input.max = high; input.value = read();
    const slide = softSlider(input, picked => { write(picked); changed(); });
    box.sync = () => {
      const [low, high] = limits();
      input.min = low; input.max = high; slide.set(read());
      value.textContent = show(); input.setAttribute("aria-valuetext", show());
    };
    box.rename = text => { name.textContent = text; input.setAttribute("aria-label", text); };
    return box;
  }
  const amount = slider("Сумма", () => [0, DUEL_AMOUNTS.length - 1], () => setup.amount, value => { setup.amount = value; remap(); }, () => money(DUEL_AMOUNTS[setup.amount]));
  const people = slider("Людей", () => DUEL_PLANS[setup.plan].people, () => setup.people, value => { setup.people = value; if (!spread()) remap(); }, () => String(setup.people));
  const pause = slider("Пауза между переводами", () => [0, DUEL_PAUSES.length - 1], () => setup.pause, value => { setup.pause = value; }, () => pauseText(DUEL_PAUSES[setup.pause]));
  const fee = slider("Комиссия каждого дропа", () => [0, DUEL_FEES.length - 1], () => setup.fee, value => { setup.fee = value; }, () => `${DUEL_FEES[setup.fee]}%`);
  const plans = segmented("План", Object.entries(DUEL_PLANS).map(([key, plan]) => [key, plan.name]), setup.plan, value => {
    setup.plan = value; const [low, high] = DUEL_PLANS[value].people;
    setup.people = clamp(setup.people, low, high); changed(); remap();
  });
  return { nodes: [plans, about, amount, people, pause, fee], sync() {
    const plan = DUEL_PLANS[setup.plan];
    people.rename(plan.who); about.textContent = plan.about; fee.hidden = spread();
    [amount, people, pause, fee].forEach(box => box.sync());
  } };
}
// Граф схемы и таблица: что правила увидели в каждом переводе
function duelDetails(data) {
  const row = move => h("tr", {}, h("td", {}, badge(move.risk, true)), h("td", { class: "name" }, move.from), h("td", { class: "name" }, move.to), h("td", { class: "num" }, money(move.amount)), h("td", { class: "nowrap" }, moment(move.time)), h("td", { class: "why" }, move.reasons.join(". ")));
  return [moneyGraph(data.graph, { autoplay: true }), legend(),
    h("div", {}, h("h3", { style: "margin-bottom:8px" }, "Что увидели правила"), h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": "Переводы вашей схемы" }, h("table", {}, h("thead", {}, h("tr", {},
      ["Риск", "От кого", "Кому"].map(text => h("th", {}, text)), h("th", { class: "num" }, "Сумма"), h("th", {}, "Когда"), h("th", {}, "Почему"))), h("tbody", {}, data.moves.map(row)))))];
}
const duelPost = (name, body) => ask(`/api/${name}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then(answer => answer.json());

function duelPage(mode) {
  if (mode === "hall") return hallPage();   // большой экран и телефон судьи, см. hall.js
  if (mode === "jury") return juryPage();
  let map = null, asked = 0, timer = 0;
  const setup = duelPlan, pack = () => ({ file: state.file, plan: setup.plan, amount: DUEL_AMOUNTS[setup.amount], people: setup.people });
  const spread = () => setup.plan === "spread", spot = () => ({ map, col: setup.pause, row: map ? clamp(spread() ? map.across.indexOf(setup.people) : setup.fee, 0, map.across.length - 1) : 0 });
  const terrain = duelTerrain(spot, (i, j) => { setup.pause = i; if (spread()) setup.people = map.across[j]; else setup.fee = j; sync(); });
  const summary = h("p", { class: "duel-sum", "aria-live": "polite" }), axes = h("p", { class: "small-text mute" }), result = h("div", { "aria-live": "polite" });
  const board = h("dl", { class: "duel-board" });
  const drawBoard = add => { const score = duelScore(add); board.replaceChildren(...[["Outflow", score.caught], ["Ничьи", score.partial], ["Вы", score.slipped]].map(([name, value]) => h("div", {}, h("dt", {}, name), h("dd", {}, String(value))))); };

  const controls = duelControls(setup, () => sync(), () => refresh());
  function sync() {
    axes.textContent = `Высота столбика: средний балл всех переводов схемы. Он бывает ниже 70 и у пойманной схемы: для поимки хватает высокого риска у половины переводов. Числа слева: пауза между переводами. Числа справа: ${spread() ? "сколько людей получат деньги" : "комиссия каждого дропа"}.`;
    controls.sync();
    terrain.redraw();
  }
  function refresh() {   // рельеф пересчитываем, когда ползунок остановился
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const mine = ++asked;
      try {
        const data = await duelPost("duel/map", pack());
        if (mine !== asked) return;
        map = data;
        const cells = map.cells.flat(), count = name => cells.filter(cell => cell.verdict === name).length;
        const all = plural(cells.length, "варианта", "вариантов", "вариантов"), rest = `поймали ${count("caught")}, заметили частично ${count("partial")}`;
        summary.replaceChildren(h("b", {}, `Слепых зон: ${count("slipped")} из ${all}`), ` (${rest}).`);
        loophole.disabled = !duelLoophole(map);
        terrain.redraw();
      } catch (error) { if (mine === asked) summary.textContent = error.message; }
    }, map ? 160 : 0);
  }
  const launch = h("button", { type: "button", class: "btn duel-go", onclick: async () => {
    const mine = drawing;
    launch.disabled = true; launch.textContent = "Правила проверяют…";
    try {
      const data = await duelPost("duel", { ...pack(), pause: DUEL_PAUSES[setup.pause], fee: spread() ? 0 : DUEL_FEES[setup.fee] });
      if (mine !== drawing) return;
      terrain.hit(); drawBoard(data.verdict); showResult(data);
    } catch (error) { say(error.message, "bad"); }
    launch.disabled = false; launch.textContent = "Проверить схему";
  } }, "Проверить схему");
  const loophole = h("button", { type: "button", class: "btn quiet", disabled: true, onclick: () => {
    const best = map && duelLoophole(map);
    if (!best) return;
    setup.pause = best.i; if (spread()) setup.people = map.across[best.j]; else setup.fee = best.j;
    sync(); launch.click();
  } }, "Найти лазейку за меня");

  function showResult(data) {
    const words = DUEL_WORDS[data.verdict], medium = data.moves.filter(move => move.risk >= 40 && move.risk < 70).length, place = spot();
    result.replaceChildren(h("article", { class: `card detail duel-result ${data.verdict}` },
      h("div", { class: "duel-verdict" }, h("h2", {}, words.title), h("p", {}, `Высокий риск, то есть 70 и больше, у ${data.caught} из ${plural(data.total, "перевода", "переводов", "переводов")}. Самый высокий балл ${data.highest}, средний по схеме ${data.average}.`), h("p", { class: "duel-cost" }, duelCost(data).join(" "))),
      h("p", {}, words.note, data.verdict === "slipped" && medium ? ` Но ${plural(medium, "перевод попал", "перевода попали", "переводов попали")} в средний риск: аналитик увидит их сразу после красных.` : "", map ? ` ${duelAdvice(map, place.col, place.row)}` : ""),
      duelDetails(data),
      h("p", { class: "small-text mute" }, `Играем от имени ${data.sender}: это обычный клиент из открытого файла, и правила сравнивают суммы с его прошлым. Счета дропов новые, им 14 дней. Дуэль не меняет файл, оценки и results.csv.`)));
    setTimeout(() => result.firstChild.scrollIntoView({ behavior: calmMotion.matches ? "auto" : "smooth", block: "start" }), calmMotion.matches ? 0 : 750);
  }

  drawBoard(); sync(); refresh();
  return h("section", { class: "page" }, h("div", { class: "wrap" },
    pageHead("Дуэль", h("div", {}, h("p", { class: "lead" }, "Обманите систему. Вы играете за мошенника: проводите деньги через подставные счета, их называют дропами. Настройте схему, и те же правила, что проверяют файл, попробуют её поймать. Аналитик видит, где система промолчит и смотреть нужно самому."), h("a", { class: "btn quiet duel-hall", href: "#duel/hall" }, "Дуэль с жюри на большом экране")), board),
    h("div", { class: "split duel" }, h("div", { class: "card stack duel-setup" },
      controls.nodes, launch, loophole),
    h("div", { class: "card duel-map" }, h("h3", {}, "Карта слепых зон"), summary, terrain, h("div", { class: "legend" }, DUEL_LEGEND.map(([name, text]) => h("span", {}, h("i", { style: `background:var(--duel-${name})` }), text)), h("span", {}, "Нажмите на столбик, чтобы выбрать вариант")), axes)),
    result));
}
