// Рисует граф и проигрывает путь денег: монета едет по стрелкам в порядке времени.
"use strict";

const SVG = "http://www.w3.org/2000/svg";
const NODE_W = 116, NODE_H = 48;
const SPEED = 1000;  // сколько миллисекунд монета едет по одной стрелке
const PASS = 420;    // и сколько добавляем, чтобы пройти через счёт к следующей стрелке
const SETTLE = 220;  // за сколько ползунок доезжает до деления, когда его отпустили
const easeBoth = x => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(2 - 2 * x, 3) / 2);

/* Плавный ползунок с делениями: ручка идёт за пальцем без рывков, а к ближайшему делению доезжает, когда её отпустили.
   onpick получает номер деления только тогда, когда он сменился */
function softSlider(input, onpick) {
  let notch = Math.round(input.value), held = false, move = 0;
  input.step = "any";
  const limit = value => Math.min(Number(input.max), Math.max(Number(input.min), value));
  function glide(goal) {
    const mine = ++move, from = Number(input.value), started = performance.now();
    if (calmMotion.matches || !input.isConnected || Math.abs(goal - from) < 0.001) { input.value = goal; return; }
    requestAnimationFrame(function frame(now) {
      if (mine !== move) return;
      const part = Math.min(1, Math.max(0, (now - started) / SETTLE));
      input.value = from + (goal - from) * (1 - Math.pow(1 - part, 3));
      if (part < 1) requestAnimationFrame(frame);
    });
  }
  const pick = value => { if (value !== notch) { notch = value; onpick(value); } };
  const release = () => { if (held) { held = false; glide(notch); } };
  input.addEventListener("pointerdown", () => { held = true; move += 1; });
  input.addEventListener("input", () => { move += 1; pick(Math.round(input.value)); });
  input.addEventListener("change", () => { held = false; glide(notch); });
  for (const name of ["pointerup", "pointercancel", "blur"]) input.addEventListener(name, release);
  input.addEventListener("keydown", event => {   // с клавиатуры ровно одно деление за нажатие
    const steps = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1, PageUp: 2, PageDown: -2, Home: -Infinity, End: Infinity };
    if (!(event.key in steps)) return;
    event.preventDefault();
    pick(limit(notch + steps[event.key]));
    glide(notch);
  });
  return {
    set(value) { notch = value; if (!held) glide(value); },          // доехать до деления
    follow(value) { if (!held) { move += 1; notch = Math.round(value); input.value = value; } },  // идти вслед за монетой
  };
}

function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS(SVG, tag);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

// Точка на границе прямоугольника счёта, откуда выходит стрелка
function border(node, toward, gap) {
  const dx = toward.x - node.x, dy = toward.y - node.y;
  const scale = Math.min((NODE_W / 2 + gap) / Math.abs(dx || 1e-6), (NODE_H / 2 + gap) / Math.abs(dy || 1e-6));
  return { x: node.x + dx * scale, y: node.y + dy * scale };
}

// Подпись с суммой ставим на стрелку там, где она не закрывает счета и другие подписи
const SUM_W = 96, SUM_H = 38, SPOTS = [0.5, 0.55, 0.45, 0.6, 0.4, 0.65, 0.35, 0.7, 0.3, 0.75, 0.25, 0.8, 0.2, 0.85, 0.15, 0.9, 0.1];
const overlap = (a, b) => Math.max(0, (a.w + b.w) / 2 - Math.abs(a.x - b.x)) * Math.max(0, (a.h + b.h) / 2 - Math.abs(a.y - b.y));
// Подпись может чуть сдвинуться вверх или вниз, но всегда касается своей стрелки
const SHIFTS = [0, 14, -14];
function placeSums(sums, cards) {
  const spots = sums.map(() => null);
  for (let round = 0; round < 4; round++) {  // первые подписи уступают место следующим
    sums.forEach((point, index) => {
      const others = cards.concat(spots.filter((spot, i) => spot && i !== index));
      let least = Infinity;
      for (const shift of SHIFTS) for (const t of SPOTS) {
        const { x, y } = point(t), spot = { x, y: y + shift, w: SUM_W + 4, h: SUM_H + 4 };
        const covered = others.reduce((sum, other) => sum + overlap(spot, other), 0) + Math.abs(t - 0.5) + Math.abs(shift) / 100;
        if (covered < least) { spots[index] = { ...spot, covered }; least = covered; }
      }
    });
  }
  return spots;
}

const cut = text => (text.length > 12 ? text.slice(0, 11) + "…" : text);

/* data: { nodes, edges, steps? } с сервера. options: { focus, onNode, autoplay, zoom, minScale } */
function moneyGraph(data, options = {}) {
  const box = document.createElement("div");
  box.className = "graph";
  const area = document.createElement("div");
  area.className = "graph-area";
  box.append(area);

  const places = new Map(data.nodes.map(n => [n.id, n]));
  const xs = data.nodes.map(n => n.x), ys = data.nodes.map(n => n.y);
  const pad = { x: NODE_W / 2 + 14, y: NODE_H / 2 + 22 };
  const left = Math.min(...xs) - pad.x, top = Math.min(...ys) - pad.y;
  const width = Math.max(...xs) - left + pad.x, height = Math.max(...ys) - top + pad.y;
  const uid = "g" + Math.random().toString(36).slice(2, 8);
  const picture = svg("svg", { viewBox: `${left} ${top} ${width} ${height}`, role: "group",
    "aria-label": `Граф: счетов ${data.nodes.length}, стрелок ${data.edges.length}` });
  const marker = (name, cls) => svg("marker", { id: `${uid}-${name}`, viewBox: "0 0 10 10", refX: 8, refY: 5,
    markerWidth: 13, markerHeight: 13, markerUnits: "userSpaceOnUse", orient: "auto" },
    svg("path", { d: "M0 0 10 5 0 10z", class: cls }));
  picture.append(svg("defs", {}, marker("risk", "tip risk"), marker("calm", "tip")));

  const pairs = new Set(data.edges.map(e => JSON.stringify([e.from, e.to])));
  const edges = new Map(), nodes = new Map();
  const lines = svg("g"), labels = svg("g"), cards = svg("g");
  const sums = [];
  const showLabels = data.edges.length <= 24;
  for (const edge of data.edges) {
    const a = places.get(edge.from), b = places.get(edge.to), risky = edge.risk >= 70;
    const both = edge.from !== edge.to && pairs.has(JSON.stringify([edge.to, edge.from]));
    let d, point;
    if (a === b) {  // перевод самому себе рисуем петлёй
      d = `M${a.x - 22} ${a.y - NODE_H / 2} c-14 -40 58 -40 44 -4`;
      point = () => ({ x: a.x, y: a.y - NODE_H / 2 - 28 });
    } else {
      const length = Math.hypot(b.x - a.x, b.y - a.y), bend = both ? 34 : 0;
      const turn = { x: (a.x + b.x) / 2 - (b.y - a.y) / length * bend, y: (a.y + b.y) / 2 + (b.x - a.x) / length * bend };
      const start = border(a, turn, 2), end = border(b, turn, 5);
      d = `M${start.x} ${start.y} Q${turn.x} ${turn.y} ${end.x} ${end.y}`;
      const along = (t, axis) => (1 - t) ** 2 * start[axis] + 2 * t * (1 - t) * turn[axis] + t ** 2 * end[axis];
      point = t => ({ x: along(t, "x"), y: along(t, "y") });
    }
    const line = svg("path", { d, class: "edge" + (risky ? " risk" : "") + (edge.guess ? " guess" : ""),
      "marker-end": `url(#${uid}-${risky ? "risk" : "calm"})` });
    line.append(svg("title", {}, `${edge.from} → ${edge.to}, ${edge.amount}, переводов: ${edge.count}`));
    lines.append(line);
    let label = null;
    if (showLabels && (risky || data.steps)) {
      const under = edge.guess ? "возможно" : edge.count > 1 ? `переводов: ${edge.count}` : edge.time;
      label = svg("g", { class: "sum" },
        svg("rect", { x: -SUM_W / 2, y: -SUM_H / 2, width: SUM_W, height: SUM_H, rx: 0 }),
        svg("text", { y: -3 }, edge.amount), svg("text", { y: 13, class: "when" }, under));
      labels.append(label);
      sums.push({ label, point });
    }
    edges.set(JSON.stringify([edge.from, edge.to]), { line, label });
  }
  placeSums(sums.map(sum => sum.point), data.nodes.map(n => ({ x: n.x, y: n.y, w: NODE_W, h: NODE_H })))
    .forEach((spot, i) => {
      sums[i].label.setAttribute("transform", `translate(${spot.x} ${spot.y})`);
      if (spot.covered > SUM_W * SUM_H / 8) sums[i].label.remove();  // места нет: сумма видна при наведении и в таблице
    });
  const levels = { "высокий": "high", "средний": "mid", "низкий": "low" };
  for (const node of data.nodes) {
    const card = svg("g", { class: `node ${levels[node.level]}` + (node.id === options.focus ? " focus" : "") + (node.wallet ? " wallet" : ""),
      transform: `translate(${node.x - NODE_W / 2} ${node.y - NODE_H / 2})` });
    card.append(svg("title", {}, `${node.id}: риск ${node.risk}, ${node.level}`),
      svg("rect", { class: "edge3d", y: 5, width: NODE_W, height: NODE_H, rx: 0 }),
      svg("rect", { class: "face", width: NODE_W, height: NODE_H, rx: 0 }),
      svg("text", { x: NODE_W / 2, y: 21 }, cut(node.id)),
      svg("text", { x: NODE_W / 2, y: 38, class: "score" }, `риск ${node.risk}`));
    if (options.onNode) {
      card.setAttribute("role", "button");
      card.setAttribute("tabindex", "0");
      card.setAttribute("aria-label", `Счёт ${node.id}, риск ${node.risk}. Показать связи`);
      card.addEventListener("click", () => options.onNode(node.id));
      card.addEventListener("keydown", event => {
        if (event.key === "Enter" || event.key === " ") { event.preventDefault(); options.onNode(node.id); }
      });
    }
    cards.append(card);
    nodes.set(node.id, card);
  }
  const coin = svg("g", { class: "coin" }, svg("circle", { r: 13 }),
    svg("path", { d: "M-5 -6h10M-5 -2h10M0 -2v9" }));
  picture.append(lines, labels, cards, coin);
  area.append(picture);

  // Размер: вписываем в рамку, но не мельче, чем можно прочитать
  let zoom = 1;
  function fit() {
    const room = area.clientWidth;
    if (!room) return;
    const whole = room / width;   // чуть мельче, но целиком лучше, чем с обрезанным счётом у края
    const scale = Math.min(options.maxScale || 1.1, whole >= 0.52 ? whole : Math.max(options.minScale || 0.62, whole)) * zoom;
    picture.setAttribute("width", width * scale);
    picture.setAttribute("height", height * scale);
  }
  function center() {
    const home = places.get(options.focus);
    if (!home) return;
    const scale = picture.clientWidth / width;
    area.scrollLeft = (home.x - left) * scale - area.clientWidth / 2;
    area.scrollTop = (home.y - top) * scale - area.clientHeight / 2;
  }
  let placed = false;
  new ResizeObserver(() => { fit(); if (!placed && area.clientWidth) { placed = true; center(); } }).observe(area);

  const tools = document.createElement("div");
  if (options.zoom !== false) {
    tools.className = "zoom";
    for (const [sign, name, step] of [["+", "Крупнее", 1.25], ["−", "Мельче", 0.8]]) {
      const button = document.createElement("button");
      button.type = "button"; button.textContent = sign; button.setAttribute("aria-label", name);
      button.onclick = () => { zoom = Math.min(3, Math.max(0.4, zoom * step)); fit(); center(); };
      tools.append(button);
    }
  }

  const steps = data.steps || [];
  unrollGraph(edges, nodes, steps);
  if (steps.length > 1) box.append(player());
  (box.querySelector(".player") || box).append(tools);
  return box;

  function player() {
    const panel = document.createElement("div");
    panel.className = "player";
    const play = document.createElement("button");
    play.type = "button"; play.className = "btn"; play.textContent = "Показать по шагам";
    const seek = document.createElement("input");
    seek.type = "range"; seek.min = 0; seek.max = steps.length; seek.value = steps.length;
    seek.setAttribute("aria-label", "Шаг пути денег");
    const text = document.createElement("p");
    text.setAttribute("aria-live", "polite");
    text.textContent = `Всего переводов: ${steps.length}. Нажмите кнопку, и монета пройдёт весь путь.`;
    panel.append(play, seek, text);

    const calm = calmMotion, middle = id => places.get(id);
    let run = 0, playing = false;  // run меняется при каждом запуске и паузе, старый показ сам остановится
    let rest = null;               // где монета остановилась: { id счёта, x, y }
    const slider = softSlider(seek, count => { stop(); show(Math.max(1, count)); tell(Math.max(1, count) - 1); });

    function show(count) {
      const seenEdges = new Set(), seenNodes = new Set([steps[0].from]);
      steps.slice(0, count).forEach(s => {
        seenEdges.add(JSON.stringify([s.from, s.to])); seenNodes.add(s.from); seenNodes.add(s.to);
      });
      edges.forEach(({ line, label }, key) => {
        line.classList.toggle("off", !seenEdges.has(key));
        if (label) label.classList.toggle("off", !seenEdges.has(key));
      });
      nodes.forEach((card, id) => card.classList.toggle("off", !seenNodes.has(id)));
    }
    function tell(index) {
      const s = steps[index];
      text.replaceChildren();
      const main = document.createElement("b");
      main.textContent = `${s.from} → ${s.to}, ${s.amount}`;
      text.append(`Шаг ${index + 1} из ${steps.length}. `, main, ` ${s.time}${s.passed ? ", " + s.passed : ""}`);
    }
    function follow(point) {  // на узком экране прокручиваем граф за монетой
      const scale = picture.clientWidth / width, x = (point.x - left) * scale;
      if (area.scrollWidth > area.clientWidth + 1) area.scrollLeft += (x - area.clientWidth / 2 - area.scrollLeft) * 0.1;
    }
    const put = point => coin.setAttribute("transform", `translate(${point.x} ${point.y})`);
    /* Проход через счёт: от края, куда монета приехала, мимо середины к началу следующей стрелки.
       Точки берём через равные расстояния, чтобы скорость не прыгала */
    function crossing(from, center, to) {
      const at = t => ({ x: (1 - t) ** 2 * from.x + 2 * t * (1 - t) * center.x + t * t * to.x, y: (1 - t) ** 2 * from.y + 2 * t * (1 - t) * center.y + t * t * to.y });
      const points = Array.from({ length: 41 }, (_, i) => at(i / 40)), far = [0];
      for (let i = 1; i < points.length; i++) far.push(far[i - 1] + Math.hypot(points[i].x - points[i - 1].x, points[i].y - points[i - 1].y));
      return { length: far.at(-1), at(distance) {
        const i = Math.max(1, far.findIndex(value => value >= distance)), share = (distance - far[i - 1]) / (far[i] - far[i - 1] || 1);
        return { x: points[i - 1].x + (points[i].x - points[i - 1].x) * share, y: points[i - 1].y + (points[i].y - points[i - 1].y) * share };
      } };
    }
    async function ride(line, step, index, mine) {
      const length = line.getTotalLength(), start = line.getPointAtLength(0);
      if (!rest || rest.id !== step.from) {   // следующий перевод начинается в другом месте: монета гаснет и появляется там
        if (rest) { coin.classList.remove("on"); await wait(200); if (mine !== run) return; }
        put(start); coin.getBoundingClientRect(); coin.classList.add("on");
        rest = null;
      }
      const inside = rest ? crossing(rest, middle(step.from), start) : null, before = inside ? inside.length : 0, time = SPEED + (inside ? PASS : 0);
      await new Promise(done => {
        const started = performance.now();
        requestAnimationFrame(function frame(now) {
          if (mine !== run || !box.isConnected) return done();
          const part = Math.min(1, Math.max(0, (now - started) / time)), distance = easeBoth(part) * (before + length);
          const point = distance < before ? inside.at(distance) : line.getPointAtLength(distance - before);
          put(point); follow(point); slider.follow(index + easeBoth(part));
          if (part < 1) return requestAnimationFrame(frame);
          rest = { id: step.to, x: point.x, y: point.y };
          done();
        });
      });
    }
    const wait = time => new Promise(done => setTimeout(done, time));
    function stop() {
      run += 1; playing = false;
      play.textContent = "Показать по шагам";
      rest = null;
      coin.classList.remove("on");
    }
    async function start() {
      const mine = ++run;
      playing = true; play.textContent = "Пауза";
      const from = Number(seek.value) >= steps.length ? 0 : Math.floor(Number(seek.value));
      show(from);
      slider.set(from);
      if (!calm.matches) await wait(SETTLE);
      if (mine !== run) return;
      for (let i = from; i < steps.length; i += 1) {
        tell(i);
        const { line } = edges.get(JSON.stringify([steps[i].from, steps[i].to]));
        line.classList.remove("off");
        nodes.get(steps[i].from).classList.remove("off");
        if (!calm.matches) await ride(line, steps[i], i, mine);
        if (mine !== run || !box.isConnected) return;
        show(i + 1);
        if (calm.matches) slider.set(i + 1);
        nodes.get(steps[i].to).classList.add("hit");
        await wait(calm.matches ? 1500 : 260);
        nodes.get(steps[i].to).classList.remove("hit");
        if (mine !== run || !box.isConnected) return;
      }
      stop();
    }
    play.onclick = () => (playing ? stop() : start());
    if (options.autoplay && !calm.matches) setTimeout(() => { if (box.isConnected && !run) start(); }, 700);
    return panel;
  }
}

/* Группа: слева дела по порядку времени, справа общие счета, линия означает участие счёта в деле */
function groupGraph(cases, links, { main, score, onCase, onAccount }) {
  const narrow = innerWidth < 700, CARD_W = narrow ? 190 : 260, GAP = narrow ? 90 : 300, STEP = 66, right = CARD_W + GAP;
  const rowOf = new Map(cases.map((item, i) => [item.key, i])), levels = { "высокий": "high", "средний": "mid", "низкий": "low" };
  // счёт стоит напротив середины своих дел, но не ближе шага к соседнему
  const spots = links.map(link => {
    const rows = Object.keys(link.roles).map(key => rowOf.get(key));
    return { link, y: rows.reduce((a, b) => a + b, 0) / rows.length * STEP };
  }).sort((a, b) => a.y - b.y);
  const space = Math.max(cases.length, links.length) * STEP;
  spots.forEach((spot, i) => { spot.y = Math.max(spot.y, i ? spots[i - 1].y + STEP : 0); });
  for (let i = spots.length - 1; i >= 0; i--) spots[i].y = Math.min(spots[i].y, i === spots.length - 1 ? space - STEP : spots[i + 1].y - STEP);
  const width = right + NODE_W + 24, height = space + 8, picture = svg("svg", { viewBox: `-12 -8 ${width} ${height}`, role: "group", "aria-label": `Дел ${cases.length}, общих счетов ${links.length}` });
  const lines = svg("g"), cards = svg("g");
  const card = (x, y, w, level, top, under, name, action, chief) => {   // карточки спокойные, цвет риска только у числа
    const node = svg("g", { class: `node calm ${level}${chief ? " chief" : ""}`, transform: `translate(${x} ${y})`, role: "button", tabindex: 0, "aria-label": name },
      svg("title", {}, name), svg("rect", { class: "face", width: w, height: NODE_H }),
      svg("text", { x: w / 2, y: 21 }, top), svg("text", { x: w / 2, y: 38, class: "score" }, under));
    node.addEventListener("click", action);
    node.addEventListener("keydown", event => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); action(); } });
    cards.append(node);
  };
  cases.forEach((item, i) => {
    const date = `${item.start.slice(8, 10)}.${item.start.slice(5, 7)}, ${item.start.slice(11, 16)}`;
    card(0, i * STEP, CARD_W, levels[item.risk >= 70 ? "высокий" : item.risk >= 40 ? "средний" : "низкий"], item.kind, `${date}, риск ${item.risk}`, `Дело: ${item.kind}, ${date}, риск ${item.risk}`, () => onCase(item));
  });
  for (const { link, y } of spots) {
    const risk = score(link.account);
    card(right, y, NODE_W, risk >= 70 ? "high" : risk >= 40 ? "mid" : "low", cut(link.account), `риск ${risk}`, `Счёт ${link.account}, риск ${risk}${link.account === main ? ", начните с него" : ""}`, () => onAccount(link.account), link.account === main);
    for (const key of Object.keys(link.roles)) {
      const from = rowOf.get(key) * STEP + NODE_H / 2, to = y + NODE_H / 2;
      const line = svg("path", { d: `M${CARD_W} ${from} C${CARD_W + GAP / 2} ${from} ${right - GAP / 2} ${to} ${right} ${to}`, class: `edge tie${link.account === main ? " chief" : ""}` });
      if (link.account === main) lines.append(line); else lines.prepend(line);   // выделенные линии поверх остальных
    }
  }
  picture.append(lines, cards);
  const area = document.createElement("div");
  area.className = "graph-area";
  area.append(picture);
  picture.setAttribute("width", width);
  picture.setAttribute("height", height);
  picture.style.cssText = "max-width:100%;height:auto;margin:0 auto;display:block";
  return area;
}
