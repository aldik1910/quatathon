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
// Ничья бывает и без красных переводов: система насторожилась и поставила средний риск
const DUEL_WORDS = {
  caught: { title: "Пойман", note: "Правила отметили высоким риском половину переводов или больше. Очко Outflow." },
  partial: { title: "Почти ушёл", note: "Правила увидели только часть схемы. Ничья: аналитик заметит первый перевод, но не весь путь.", doubt: "Правила насторожились, но не уверены: хотя бы половина переводов получила средний риск. Ничья: аналитик увидит их сразу после красных." },
  slipped: { title: "Ушёл", note: "Ни один перевод не получил высокий риск. Очко вам, а нам подсказка, какое правило усилить." },
};
const duelNote = (data, words) => (data.verdict === "partial" && !data.caught ? words.doubt : words.note);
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
const DUEL_LEGEND = [["slipped", "слепая зона, пропустили"], ["partial", "заметили часть или насторожились"], ["caught", "поймали"]];
const duelColors = place => { const style = getComputedStyle(place); return Object.fromEntries(DUEL_LEGEND.map(([name]) => [name, style.getPropertyValue(`--duel-${name}`).trim()])); };

/* Рельеф: столбик это вариант схемы, высота это средний риск. look() отдаёт карту и выбранную клетку. Карту можно повернуть на полный круг */
function duelTerrain(look, onpick) {
  let heights = [], raised = [], shape = "", drop = null, falling = false, spot = null, last = 0, theme = null, paintCell = null;
  let angle = 0, speed = 0, held = null, turned = false, sides = "", shown = 1;   // поворот в радианах, скорость после броска, палец или мышь
  const box = living((pen, { w, h: tall, t, mouse, c }) => {
    const { map, col, row } = look();
    if (!map) return null;
    const cols = map.pauses.length, rows = map.across.length, small = w < 520, calm = calmMotion.matches;
    const span = Math.SQRT2 * Math.hypot(cols, rows);   // размах по диагонали: карта помещается при любом повороте
    const side = Math.min((w - (small ? 62 : 90)) / span, (tall - (small ? 130 : 192)) / span * 2), flat = side / 2;
    const peak = small ? 70 : 118, middle = peak + (small ? 42 : 26) + span * flat / 2;
    if (!held && !calm) { const pass = Math.min(0.1, Math.max(0, t - last)); angle += speed * pass; speed *= Math.exp(-pass * 3); }   // после броска докручивается и замирает
    const cos = Math.cos(angle), sin = Math.sin(angle), di = cos + sin, dj = cos - sin;   // насколько столбики приближаются к нам вдоль каждой стороны
    const at = (i, j, up = 0) => { const u = i - cols / 2, v = j - rows / 2; return [w / 2 + (u * dj - v * di) * side, middle + (u * di + v * dj) * flat - up]; };
    const order = [];   // от дальних столбиков к ближним
    for (let a = 0; a < rows; a++) for (let b = 0; b < cols; b++) order.push([di > 0 ? b : cols - 1 - b, dj > 0 ? a : rows - 1 - a]);
    const walls = (i, j, up) => {   // две стенки, которые видно сейчас
      const x = di > 0 ? i + 1 : i, y = dj > 0 ? j + 1 : j;
      return [[at(i, y, up), at(i + 1, y, up), at(i + 1, y), at(i, y)], [at(x, j, up), at(x, j + 1, up), at(x, j + 1), at(x, j)]];
    };
    const roof = (i, j, up) => [at(i, j, up), at(i + 1, j, up), at(i + 1, j + 1, up), at(i, j + 1, up)];
    if (shape !== `${cols}x${rows}`) { shape = `${cols}x${rows}`; [heights, raised] = [0, 0].map(() => map.cells.map(line => line.map(() => 0))); }
    const soft = rate => 1 - Math.exp(-Math.min(0.1, Math.max(0, t - last)) * rate);   // одинаково плавно на любом экране
    if (falling) { falling = false; drop = t; }
    const wave = drop === null ? 99 : t - drop;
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
    if (mouse.on && !turned) for (const [i, j] of order) {   // ближние столбики перекрывают дальние
      const up = heights[j][i];
      if ([roof(i, j, up), ...walls(i, j, up)].some(body => Math.abs(inside(body, mouse.x, mouse.y)) === body.length)) over = { i, j };
    }
    if (theme !== c) { theme = c; paintCell = duelColors(box); }   // новая тема, новые цвета
    const face = (points, color, shade) => {
      pen.beginPath(); points.forEach(([x, y], k) => (k ? pen.lineTo(x, y) : pen.moveTo(x, y))); pen.closePath();
      pen.fillStyle = color; pen.fill();
      if (shade) { pen.fillStyle = `rgb(0 0 0 / ${shade})`; pen.fill(); }
      pen.strokeStyle = c.card; pen.lineWidth = 1; pen.stroke();
    };
    // Свет стоит на месте: стенка, повёрнутая вправо, темнее
    const shades = [0.45 - 0.11 * Math.sign(dj) * di, 0.45 + 0.11 * Math.sign(di) * dj];
    for (const [i, j] of order) {
      const up = heights[j][i] + lift(i, j) + (raised[j][i] = lerp(raised[j][i], over && over.i === i && over.j === j ? 6 : 0, calm ? 1 : soft(14))), color = paintCell[map.cells[j][i].verdict];
      walls(i, j, up).forEach((wall, k) => face(wall, color, shades[k]));
      face(roof(i, j, up), color, 0);
      if (over && over.i === i && over.j === j) { pen.fillStyle = "rgb(255 255 255 / .28)"; pen.fill(); }
    }
    // Монета над выбранным вариантом видна всегда, даже если столбик закрыт соседями
    const fall = calm ? 1 : clamp(wave / 0.32), hang = (wave < 0.32 ? (1 - fall * fall) * 120 : 0) + (calm ? 0 : Math.sin(t * 2.6) * 3);
    // Монета переезжает к новому варианту по рельефу, высоту между столбиками берём средней
    if (!spot || calm) spot = { col, row };
    spot = { col: lerp(spot.col, col, soft(9)), row: clamp(lerp(spot.row, row, soft(9)), 0, rows - 1) };
    const i0 = Math.floor(spot.col), j0 = Math.floor(spot.row), i1 = Math.min(cols - 1, i0 + 1), j1 = Math.min(rows - 1, j0 + 1);
    const ground = lerp(lerp(heights[j0][i0], heights[j0][i1], spot.col - i0), lerp(heights[j1][i0], heights[j1][i1], spot.col - i0), spot.row - j0);
    shown = calm ? 1 : lerp(shown, 1, soft(7));
    last = t;
    const [x, y] = at(spot.col + 0.5, spot.row + 0.5, ground + lift(spot.col, spot.row)), size = small ? 9 : 14;
    pen.strokeStyle = c.ink; pen.lineWidth = 2; pen.beginPath(); pen.moveTo(x, y); pen.lineTo(x, y - 22 - hang); pen.stroke();
    pen.fillStyle = c.ink; pen.beginPath(); pen.arc(x, y - 22 - size - hang, size, 0, 7); pen.fill(); pen.strokeStyle = c.card; pen.stroke();
    pen.fillStyle = c.card; pen.font = `700 ${size * 1.3}px Onest, sans-serif`; pen.textAlign = "center"; pen.textBaseline = "middle"; pen.fillText("₸", x, y - 21 - size - hang);
    // Подписи по двум ближним краям. Когда ближним становится другой край, они проявляются на нём заново
    const near = `${di > 0}${dj > 0}`;
    if (sides !== near) { shown = sides && !calm ? 0 : 1; sides = near; }
    pen.globalAlpha = shown; pen.fillStyle = c.mute; pen.font = `500 ${small ? 10.5 : 13}px Onest, sans-serif`; pen.textBaseline = "top"; pen.textAlign = "center";
    const sign = (text, [px, py], out) => pen.fillText(text, px + clamp(out, -1, 1) * (pen.measureText(text).width / 2 + 6), py + 5);   // out: край слева -1, справа 1, прямо перед нами 0
    map.pauses.forEach((value, i) => { if ((i % (small ? 5 : 2) || i === 10) && i !== cols - 1) return; sign(pauseText(value), at(i + 0.5, dj > 0 ? rows : 0), -Math.sign(dj) * di); });
    map.across.forEach((value, j) => { if (j % (small ? 4 : 2) || ((dj > 0 ? rows - j : j + 1) < 2 && rows > 5)) return; sign(map.by === "fee" ? `${value}%` : String(value), at(di > 0 ? cols : 0, j + 0.5), Math.sign(di) * dj); });
    pen.globalAlpha = 1;
    if (!over) return null;
    const cell = map.cells[over.j][over.i], what = map.by === "fee" ? `комиссия ${map.across[over.j]}%` : plural(map.across[over.j], "получатель", "получателя", "получателей");
    return { text: `Пауза ${pauseText(map.pauses[over.i])}, ${what}: ${DUEL_WORDS[cell.verdict].title.toLowerCase()}. Высокий риск у ${cell.caught} из ${cell.total} переводов, средний балл по схеме ${cell.risk}`, open: () => onpick(over.i, over.j) };
  }, "Потяните в сторону, чтобы повернуть. Столбик это вариант схемы, высота это средний балл всех её переводов");
  box.classList.add("terrain");
  const canvas = box.querySelector("canvas");
  // Поворот: потянуть на ширину карты значит пройти полный круг. Вертикальный жест на телефоне по-прежнему листает страницу
  box.addEventListener("pointerdown", event => { if (event.isTrusted && event.isPrimary && !event.button) { held = { id: event.pointerId, from: event.clientX, x: event.clientX, when: event.timeStamp }; speed = 0; turned = false; } }, true);
  box.addEventListener("pointermove", event => {
    if (!held || event.pointerId !== held.id) return;
    if (!turned) {   // пока палец почти на месте, это нажатие на столбик
      if (Math.abs(event.clientX - held.from) < 6) return;
      turned = true; held.x = event.clientX; held.when = event.timeStamp; canvas.setPointerCapture(held.id); box.classList.add("turning");
    }
    const step = (held.x - event.clientX) / Math.max(1, box.clientWidth) * 2 * Math.PI, pass = (event.timeStamp - held.when) / 1000;
    angle += step;
    if (pass > 0) speed = clamp(lerp(speed, step / pass, 0.5), -8, 8);
    held.x = event.clientX; held.when = event.timeStamp;
  }, true);
  const release = event => { if (!held || event.pointerId !== held.id) return; if (event.timeStamp - held.when > 80) speed = 0; held = null; box.classList.remove("turning"); setTimeout(() => { if (!held) turned = false; }, 50); };
  box.addEventListener("pointerup", release, true);
  box.addEventListener("pointercancel", release, true);
  box.addEventListener("click", event => { if (turned) event.stopPropagation(); }, true);   // поворот не выбирает столбик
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
  const { verdict, caught: red } = map.cells[row][col], caught = verdict === "caught", other = cell => (cell.verdict === "caught") !== caught, found = [];
  const pause = map.pauses.map((_, i) => i).filter(i => other(map.cells[row][i])).sort((a, b) => Math.abs(a - col) - Math.abs(b - col))[0];
  const cross = map.across.map((_, j) => j).filter(j => other(map.cells[j][col])).sort((a, b) => Math.abs(a - row) - Math.abs(b - row))[0];
  if (pause !== undefined) found.push(`пауза ${pauseText(map.pauses[pause])}`);
  if (cross !== undefined) found.push(map.by === "fee" ? `комиссия ${map.across[cross]}%` : plural(map.across[cross], "получатель", "получателя", "получателей"));
  if (!found.length && verdict === "partial" && !red) return "";   // правила схему заметили, просто не уверены
  if (!found.length) return caught ? "Рядом лазеек нет: ни пауза, ни второй параметр отдельно не помогут." : "Одним параметром это не исправить: здесь нужно новое правило.";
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

// Ошибку пишем под кнопкой, которую нажали, и показываем, если она ниже края экрана
function duelTrouble(line, error) {
  line.textContent = error.message;
  line.scrollIntoView({ behavior: calmMotion.matches ? "auto" : "smooth", block: "nearest" });
}
// Кто атакует: человек или программа. Робот живёт по прежнему адресу #robot
const duelModes = mode => h("div", { class: "modes" }, segmented("Кто играет", [["duel", "Играю я"], ["robot", "Играет робот"]], mode, value => go(value)));
function duelPage(mode) {
  if (mode === "hall") return hallPage();   // большой экран и телефон судьи, см. hall.js
  if (mode === "jury") return juryPage();
  let map = null, asked = 0, timer = 0;
  const setup = duelPlan;
  const spread = () => setup.plan === "spread", spot = () => ({ map, col: setup.pause, row: map ? clamp(spread() ? map.across.indexOf(setup.people) : setup.fee, 0, map.across.length - 1) : 0 });
  // Карта отстаёт от ползунков, пока сервер считает. Помним, для какой схемы она построена
  const mapKey = one => JSON.stringify([state.file, one.plan, one.amount, one.plan === "spread" ? 0 : one.people]);
  const getMap = async one => ({ ...await duelPost("duel/map", { file: state.file, plan: one.plan, amount: DUEL_AMOUNTS[one.amount], people: one.people }), key: mapKey(one), plan: one.plan });
  const terrain = duelTerrain(spot, (i, j) => { if (map.plan !== setup.plan) return; setup.pause = i; if (spread()) setup.people = map.across[j]; else setup.fee = j; sync(); });
  const summary = h("p", { class: "duel-sum", "aria-live": "polite" }), axes = h("p", { class: "small-text mute" }), result = h("div", { "aria-live": "polite" });
  const board = h("dl", { class: "duel-board" });
  const drawBoard = add => { const score = duelScore(add); board.replaceChildren(...[["Outflow", score.caught], ["Ничьи", score.partial], ["Вы", score.slipped]].map(([name, value]) => h("div", {}, h("dt", {}, name), h("dd", {}, String(value))))); };

  const controls = duelControls(setup, () => sync(), () => refresh());
  function sync() {
    axes.textContent = `Высота столбика: средний балл всех переводов схемы. Он бывает ниже 70 и у пойманной схемы: для поимки хватает высокого риска у половины переводов. Время у края карты: пауза между переводами. ${spread() ? "Числа у другого края: сколько людей получат деньги" : "Проценты: комиссия каждого дропа"}.`;
    controls.sync();
    terrain.redraw();
  }
  function refresh() {   // рельеф пересчитываем, когда ползунок остановился
    clearTimeout(timer);
    loophole.disabled = true;   // по прежней карте лазейку не ищем
    timer = setTimeout(async () => {
      const mine = ++asked;
      try {
        const data = await getMap({ ...setup });
        if (mine !== asked) return;
        map = data;
        const cells = map.cells.flat(), count = name => cells.filter(cell => cell.verdict === name).length;
        const all = plural(cells.length, "варианта", "вариантов", "вариантов"), rest = `поймали ${count("caught")}, ничья ${count("partial")}`;
        summary.replaceChildren(h("b", {}, `Слепых зон: ${count("slipped")} из ${all}`), ` (${rest}).`);
        loophole.disabled = !duelLoophole(map);
        terrain.redraw();
      } catch (error) { if (mine === asked) summary.textContent = error.message; }
    }, map ? 160 : 0);
  }
  const trouble = h("p", { class: "duel-wrong", role: "alert" });
  const launch = h("button", { type: "button", class: "btn duel-go", onclick: async () => {
    const mine = drawing, sent = { ...setup };   // ползунки можно двигать и во время проверки: результат и совет остаются про отправленную схему
    launch.disabled = true; launch.textContent = "Правила проверяют…"; trouble.textContent = "";
    try {
      const data = await duelPost("duel", { file: state.file, plan: sent.plan, amount: DUEL_AMOUNTS[sent.amount], people: sent.people, pause: DUEL_PAUSES[sent.pause], fee: sent.plan === "spread" ? 0 : DUEL_FEES[sent.fee] });
      const itsMap = map && map.key === mapKey(sent) ? map : await getMap(sent).catch(() => null);   // без карты покажем результат без совета
      if (mine !== drawing) return;
      terrain.hit(); drawBoard(data.verdict); showResult(data, sent, itsMap);
    } catch (error) { duelTrouble(trouble, error); }
    launch.disabled = false; launch.textContent = "Проверить схему";
  } }, "Проверить схему");
  const loophole = h("button", { type: "button", class: "btn quiet", disabled: true, onclick: () => {
    const best = map && duelLoophole(map);
    if (!best) return;
    setup.pause = best.i; if (spread()) setup.people = map.across[best.j]; else setup.fee = best.j;
    sync(); launch.click();
  } }, "Найти лазейку за меня");

  function showResult(data, sent, itsMap) {
    const words = DUEL_WORDS[data.verdict], medium = data.moves.filter(move => move.risk >= 40 && move.risk < 70).length;
    const advice = itsMap ? ` ${duelAdvice(itsMap, sent.pause, sent.plan === "spread" ? itsMap.across.indexOf(sent.people) : sent.fee)}` : "";
    result.replaceChildren(h("article", { class: `card detail duel-result ${data.verdict}` },
      h("div", { class: "duel-verdict" }, h("h2", {}, words.title), h("p", {}, `Высокий риск, то есть 70 и больше, у ${data.caught} из ${plural(data.total, "перевода", "переводов", "переводов")}. Самый высокий балл ${data.highest}, средний по схеме ${data.average}.`), h("p", { class: "duel-cost" }, duelCost(data).join(" "))),
      h("p", {}, duelNote(data, words), data.verdict === "slipped" && medium ? ` Но ${plural(medium, "перевод попал", "перевода попали", "переводов попали")} в средний риск: аналитик увидит их сразу после красных.` : "", advice),
      duelDetails(data),
      h("p", { class: "small-text mute" }, `Играем от имени ${data.sender}: это обычный клиент из открытого файла, и правила сравнивают суммы с его прошлым. Счета дропов новые, им 14 дней. Дуэль не меняет файл, оценки и results.csv.`),
      h("p", {}, h("a", { class: "btn quiet", href: "#robot" }, "А теперь посмотрите, как нас атакует робот"))));
    setTimeout(() => result.firstChild.scrollIntoView({ behavior: calmMotion.matches ? "auto" : "smooth", block: "start" }), calmMotion.matches ? 0 : 750);
  }

  drawBoard(); sync(); refresh();
  return h("section", { class: "page" }, h("div", { class: "wrap" },
    pageHead("Дуэль", h("div", {}, duelModes("duel"), h("p", { class: "lead" }, "Обманите систему. Вы играете за мошенника: проводите деньги через подставные счета, их называют дропами. Настройте схему, и те же правила, что проверяют файл, попробуют её поймать. Аналитик видит, где система промолчит и смотреть нужно самому."), h("a", { class: "btn quiet duel-hall", href: "#duel/hall" }, "Дуэль с жюри на большом экране")), board),
    h("div", { class: "split duel" }, h("div", { class: "card stack duel-setup" },
      controls.nodes, launch, trouble, loophole),
    h("div", { class: "card duel-map" }, h("h3", {}, "Карта слепых зон"), summary, terrain, h("div", { class: "legend" }, DUEL_LEGEND.map(([name, text]) => h("span", {}, h("i", { style: `background:var(--duel-${name})` }), text)), h("span", {}, "Нажмите на столбик, чтобы выбрать вариант")), axes)),
    result));
}
