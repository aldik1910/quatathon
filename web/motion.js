// Живые картинки в шапках разделов. У каждого раздела своя, и каждая нарисована по данным открытого файла.
"use strict";

const paint = place => {   // цвета берём там, где стоит картинка: шапка раздела тёмная в обеих темах
  const style = getComputedStyle(place), color = name => style.getPropertyValue(name).trim();
  return { ink: color("--ink"), mute: color("--mute"), line: color("--line"), edge: color("--edge"), card: color("--card"), alt: color("--alt"), bg: color("--shell"), red: "#ff3a1d", amber: "#c07a10" };
};
const heat = (score, c) => (score >= 70 ? c.red : score >= 40 ? c.amber : c.edge);
const settle = x => 1 - Math.pow(1 - clamp(x), 3);
const bounce = x => { const t = clamp(x) - 1; return 1 + 2.4 * t * t * t + 1.4 * t * t; };   // чуть проскакивает и возвращается

/* Холст, который сам останавливается за пределами экрана. scene(pen, { w, h, t, mouse, c }) возвращает подсказку и действие под мышью */
function living(scene, label) {
  const canvas = h("canvas", {}), hint = h("span", { class: "living-hint" }), box = h("div", { class: "living", "aria-hidden": "true", title: "" }, canvas, hint);
  const pen = canvas.getContext("2d"), mouse = { x: -999, y: -999, on: false };
  let seen = false, running = false, born = null, target = null, c = null, theme = document.documentElement.dataset.theme, size = { w: 0, h: 0 };
  function resize() {
    const scale = Math.min(devicePixelRatio || 1, 2);
    size = { w: box.clientWidth, h: box.clientHeight };
    canvas.width = size.w * scale; canvas.height = size.h * scale;
    pen.setTransform(scale, 0, 0, scale, 0, 0);
  }
  function once(t) {
    if (!c || !c.ink || theme !== document.documentElement.dataset.theme) { theme = document.documentElement.dataset.theme; c = paint(box); }
    pen.clearRect(0, 0, size.w, size.h);
    target = scene(pen, { ...size, t, mouse, c }) || null;
    hint.textContent = target && mouse.on ? target.text : label;
    canvas.style.cursor = target && target.open && mouse.on ? "pointer" : "";
  }
  function frame(now) {
    if (!seen || !box.isConnected) { running = false; return; }
    born ??= now;
    once((now - born) / 1000);
    requestAnimationFrame(frame);
  }
  const wake = () => { if (calmMotion.matches) { if (size.w) once(60); } else if (!running && seen) { running = true; requestAnimationFrame(frame); } };
  new ResizeObserver(() => { resize(); if (calmMotion.matches && size.w) once(60); }).observe(box);
  new IntersectionObserver(list => { seen = list.at(-1).isIntersecting; wake(); }).observe(box);
  canvas.addEventListener("pointermove", event => { const place = canvas.getBoundingClientRect(); mouse.x = event.clientX - place.left; mouse.y = event.clientY - place.top; mouse.on = true; if (calmMotion.matches) once(60); });
  canvas.addEventListener("pointerleave", () => { mouse.x = mouse.y = -999; mouse.on = false; if (calmMotion.matches) once(60); });
  canvas.addEventListener("click", () => { if (target && target.open) target.open(); });
  // Без анимации картинка сама не перерисуется: после смены темы делаем это один раз
  addEventListener("recolor", function recolor() { if (!box.isConnected) removeEventListener("recolor", recolor); else if (calmMotion.matches && size.w) once(60); });
  return box;
}
// Шапка раздела: слева название и что здесь делать, справа живая картинка
const pageHead = (title, lead, picture, low) => h("div", { class: "page-head" + (low ? " low" : "") }, h("div", {}, h("h1", {}, title), lead), picture);

/* Дела: картотека. Каждая папка это дело, высота это риск, закрытые папки опускаются в ящик */
function drawerScene() {
  const cases = state.cases.slice(0, 40), lift = cases.map(() => 0), sunk = cases.map(c => (work.statuses[c.key] === "Закрыто" ? 1 : 0));
  return living((pen, { w, h: tall, t, mouse, c }) => {
    const n = cases.length, step = Math.min(26, (w - 150) / n), left = (w - step * n - 74) / 2 + 6, floor = tall - 34, slope = 0.42;
    let best = -1;
    for (let i = 0; i < n; i++) { const x = left + i * step; if (mouse.on && mouse.x >= x && mouse.x < x + step + (i === n - 1 ? 74 : 0) && mouse.y > 14) best = i; }
    for (let i = n - 1; i >= 0; i--) {   // дальние папки рисуем первыми
      const item = cases[i], closed = work.statuses[item.key] === "Закрыто", enter = bounce((t - i * 0.028) / 0.55), ripple = Math.max(0, Math.sin(t * 1.1 - i * 0.24)) ** 14 * 9;
      lift[i] = lerp(lift[i], i === best ? 1 : 0, 0.22); sunk[i] = lerp(sunk[i], closed ? 1 : 0, 0.08);
      const x = left + i * step, high = (36 + item.risk * 1.12) * (tall / 230) * enter * (1 - sunk[i] * 0.62) + lift[i] * 20 + (best < 0 ? ripple : 0), wide = 74, y = floor - high;
      pen.beginPath(); pen.moveTo(x, y); pen.lineTo(x + wide, y - wide * slope * 0.36); pen.lineTo(x + wide, floor - wide * slope * 0.36); pen.lineTo(x, floor); pen.closePath();
      pen.fillStyle = closed ? c.alt : i === best ? c.red : i % 2 ? c.ink : c.mute; pen.fill();
      pen.strokeStyle = c.bg; pen.lineWidth = 1.5; pen.stroke();
      pen.fillStyle = closed ? c.edge : i === best ? c.ink : c.red;   // язычок папки
      pen.beginPath(); pen.moveTo(x + 3, y - 1); pen.lineTo(x + 25, y - 4.4); pen.lineTo(x + 25, y - 12); pen.lineTo(x + 3, y - 8.6); pen.closePath(); pen.fill();
    }
    pen.strokeStyle = c.ink; pen.lineWidth = 3; pen.beginPath(); pen.moveTo(left - 10, floor + 2); pen.lineTo(left + step * n + 80, floor + 2); pen.stroke();
    if (best < 0) return null;
    const item = cases[best];
    return { text: `${item.kind}, ${money(item.amount)}, риск ${item.risk}`, open: () => go("cases", item.key) };
  }, "Картотека: папка это дело, высота это риск");
}

/* Группы: дела и общие счета вращаются, как молекулы */
function moleculesScene(current) {
  const groups = state.groups.slice(0, 7), byKey = new Map(state.cases.map(item => [item.key, item]));
  const bodies = groups.map(group => {
    const atoms = [], bonds = [], total = group.cases.length + group.links.length, put = (kind, name, score) => {
      const i = atoms.length, y = total > 1 ? 1 - 2 * (i + 0.5) / total : 0, r = Math.sqrt(1 - y * y), a = i * 2.39996;
      atoms.push({ kind, name, score, x: Math.cos(a) * r, y, z: Math.sin(a) * r });
      return i;
    };
    const where = new Map(group.cases.map(key => [key, put("case", byKey.get(key).kind, byKey.get(key).risk)]));
    group.links.forEach(link => { const i = put("account", link.account, state.accountById.get(link.account).risk_score); Object.keys(link.roles).forEach(key => bonds.push([i, where.get(key)])); });
    return { group, atoms, bonds, turn: 0 };
  });
  const sizes = bodies.map(b => 0.55 + Math.sqrt(b.group.cases.length) * 0.32), all = sizes.reduce((sum, s) => sum + s, 0);
  return living((pen, { w, h: tall, t, mouse, c }) => {
    const unit = Math.min(tall * 0.86, (w - 10) / all);
    let x = (w - unit * all) / 2, hit = null;
    bodies.forEach((body, n) => {
      const size = sizes[n] * unit, cx = x + size / 2, cy = tall * 0.48 + Math.sin(t * 0.7 + n * 1.7) * 5, near = mouse.on && Math.abs(mouse.x - cx) < size / 2 && Math.abs(mouse.y - cy) < size * 0.6;
      x += size;
      body.turn += (near ? 0.003 : 0.0075) * (n % 2 ? -1 : 1);
      const grow = bounce((t - n * 0.1) / 0.7), turn = body.turn + (calmMotion.matches ? 0.6 : 0), reach = Math.min(size * 0.42, tall * 0.34) * grow, cos = Math.cos(turn), sin = Math.sin(turn);
      const spots = body.atoms.map(a => { const z = a.z * cos - a.x * sin, k = 1 / (1.9 - z * 0.55) * 1.75; return { x: cx + (a.x * cos + a.z * sin) * reach * k, y: cy + (a.y * 0.95 + z * 0.16) * reach * k, z, k }; });
      pen.lineCap = "round";
      body.bonds.forEach(([a, b], i) => {
        const p = spots[a], q = spots[b];
        pen.strokeStyle = n === current || near ? c.red : c.edge; pen.globalAlpha = 0.45 + (p.z + q.z) * 0.2; pen.lineWidth = 2.4;
        pen.beginPath(); pen.moveTo(p.x, p.y); pen.lineTo(q.x, q.y); pen.stroke();
        const run = wave01(t * 0.5 + i * 0.31); pen.globalAlpha = 1; pen.fillStyle = c.red;   // импульс бежит по связи
        pen.beginPath(); pen.arc(lerp(p.x, q.x, run), lerp(p.y, q.y, run), 2.6, 0, 7); pen.fill();
      });
      spots.map((s, i) => [s, body.atoms[i]]).sort((a, b) => a[0].z - b[0].z).forEach(([s, atom]) => {
        const r = (atom.kind === "case" ? 11 : 6.5) * s.k * Math.max(0.01, grow);
        pen.fillStyle = atom.kind === "case" ? (n === current || near ? c.red : c.ink) : heat(atom.score, c);
        pen.beginPath(); if (atom.kind === "case") pen.rect(s.x - r, s.y - r * 0.8, r * 2, r * 1.6); else pen.arc(s.x, s.y, r, 0, 7);
        pen.fill(); pen.strokeStyle = c.bg; pen.lineWidth = 2; pen.stroke();
      });
      if (near) hit = { text: `Группа ${n + 1}: ${plural(body.group.cases.length, "дело", "дела", "дел")}`, open: () => go("groups", String(n + 1)) };
    });
    return hit;
  }, "Квадрат это дело, круг это общий счёт");
}
const wave01 = x => x - Math.floor(x);

/* Операции: луч проходит по всем переводам файла и подсвечивает рискованные */
function scannerScene(onpick) {
  const tx = state.transactions.length > 4000 ? state.transactions.filter((row, i) => row.risk_score >= 40 || i % Math.ceil(state.transactions.length / 3000) === 0) : state.transactions;
  const from = +new Date(tx[0].timestamp), till = +new Date(tx.at(-1).timestamp), high = Math.log10(Math.max(...tx.map(row => row.amount), 10)), low = Math.log10(Math.max(1, Math.min(...tx.map(row => row.amount))));
  const dots = tx.map(row => ({ row, x: till > from ? (new Date(row.timestamp) - from) / (till - from) : 0.5, y: high > low ? (Math.log10(Math.max(1, row.amount)) - low) / (high - low) : 0.5 }));
  return living((pen, { w, h: tall, t, mouse, c }) => {
    const left = 8, wide = w - 16, top = 16, deep = tall - 54, beam = wave01(t / 6), first = t < 6;
    let hit = null, least = 14;
    pen.fillStyle = c.line; pen.fillRect(left, top + deep + 8, wide, 1.5);
    for (const dot of dots) {
      const x = left + dot.x * wide, y = top + (1 - dot.y) * deep, risky = dot.row.risk_score >= 70, behind = beam - dot.x, fresh = behind >= 0 ? Math.exp(-behind * 11) : first ? 0 : Math.exp(-(behind + 1) * 11);
      const found = !first || behind >= 0;
      if (risky && found) {
        pen.fillStyle = c.red; pen.globalAlpha = 1; const r = 2.6 + fresh * 6;
        pen.fillRect(x - r / 2 - 0.8, y - r / 2 - 0.8, r + 1.6, r + 1.6);
        pen.globalAlpha = 0.25; pen.fillRect(x - 0.6, y, 1.2, top + deep + 8 - y);
      } else { pen.fillStyle = dot.row.risk_score >= 40 && found ? c.amber : c.mute; pen.globalAlpha = found ? 0.42 + fresh * 0.5 : 0.14; pen.fillRect(x - 1.1, y - 1.1, 2.2, 2.2); }
      if (mouse.on) { const far = Math.hypot(mouse.x - x, mouse.y - y) - (risky ? 5 : 0); if (far < least) { least = far; hit = { x, y, row: dot.row }; } }
    }
    pen.globalAlpha = 1;
    if (!calmMotion.matches) {
      const x = left + beam * wide, glow = pen.createLinearGradient(x - 90, 0, x, 0);
      glow.addColorStop(0, "rgb(255 58 29 / 0)"); glow.addColorStop(1, "rgb(255 58 29 / .2)");
      pen.fillStyle = glow; pen.fillRect(Math.max(left, x - 90), top - 8, x - Math.max(left, x - 90), deep + 16); pen.fillStyle = c.red; pen.fillRect(x - 1, top - 8, 2.5, deep + 16);
    }
    if (!hit) return null;
    pen.strokeStyle = c.ink; pen.lineWidth = 2; pen.strokeRect(hit.x - 8, hit.y - 8, 16, 16);
    return { text: `${hit.row.transaction_id}: ${money(hit.row.amount)}, риск ${hit.row.risk_score}`, open: () => onpick(hit.row) };
  }, "Точка это перевод, выше больше сумма");
}

/* Граф: крупнейшая схема файла как река. Ширина рукава равна сумме перевода, штрихи бегут по течению */
function riverScene() {
  const item = state.cases.find(c => c.kind === "Разделили и собрали") || state.cases.find(c => c.tx_ids.length > 1);
  const flow = item ? flowScene(item) : null;
  return living((pen, { w, h: tall, t, mouse, c }) => {
    if (!flow) return null;
    const small = w < 480;
    placeScene(flow, -w * 0.12, w * 1.24, tall * 1.5, tall * (small ? 0.22 : 0.3) / flow.most, small ? 1.1 : 1);
    const y0 = tall * (small ? 0.5 : 0.46), head = calmMotion.matches ? w * 2 : t * w * 0.55, at = (r, p) => lerp(r.y0, r.y1, smooth(Math.min(1, p / 0.55))) + y0 + Math.sin(p * 5 - t * 1.3) * Math.min(3, r.size * 0.08) * Math.sin(p * Math.PI);
    let hit = null;
    const over = r => mouse.on && mouse.x > r.x0 && mouse.x < r.x1 && Math.abs(mouse.y - at(r, (mouse.x - r.x0) / (r.x1 - r.x0))) < Math.max(9, r.size / 2);
    pen.save(); pen.beginPath(); pen.rect(0, 0, head, tall); pen.clip();
    flow.sources.forEach(s => { if (s.size > 6) { pen.fillStyle = c.red; pen.fillRect(-4, s.y + y0 - s.size / 2, s.x + 5, s.size); } });
    flow.sinks.forEach(s => { pen.fillStyle = c.red; pen.fillRect(s.x - 1, s.y + y0 - s.size / 2, w, s.size); });
    for (const r of flow.ribbons) {
      const lit = over(r), half = p => lerp(r.size, r.end, p) / 2;
      if (lit) hit = { text: `${r.row.sender_account} → ${r.row.receiver_account.replace("\u200b", "")}: ${money(r.row.amount)}`, open: () => go("cases", item.key) };
      pen.fillStyle = lit ? c.ink : c.red; pen.beginPath();
      for (let i = 0; i <= 30; i++) pen.lineTo(lerp(r.x0 - 0.5, r.x1 + 0.5, i / 30), at(r, i / 30) - half(i / 30));
      for (let i = 30; i >= 0; i--) pen.lineTo(lerp(r.x0 - 0.5, r.x1 + 0.5, i / 30), at(r, i / 30) + half(i / 30));
      pen.fill();
      pen.fillStyle = "rgb(255 255 255 / .55)";
      for (let k = 0; k < Math.max(2, r.size / 7); k++) { const p = wave01(k * 0.379 + r.y0 * 0.01 + t * 0.2); pen.fillRect(lerp(r.x0, r.x1, p), at(r, p) + (wave01(k * 0.618) - 0.5) * r.size * 0.75, 15, 1.8); }
    }
    [...flow.sources, ...flow.middle, ...flow.sinks].forEach(s => {   // счета: пороги, через которые проходит река
      pen.fillStyle = c.ink; pen.fillRect(s.x - 4, s.y + y0 - s.size / 2 - 7, 8, s.size + 14);
      const name = s.account.replace("\u200b", "").slice(0, 12), side = small ? 30 : 40;
      pen.font = `650 ${small ? 11 : 13}px Onest`; pen.textAlign = "center";
      const half = pen.measureText(name).width / 2 + 3, x = clamp(s.x, side, w - side), y = s.y + y0 - s.size / 2 - 13;
      pen.fillStyle = c.bg; pen.fillRect(x - half, y - (small ? 10 : 12), half * 2, small ? 13 : 16);   // плашка: подпись читается и поверх реки
      pen.fillStyle = c.ink; pen.fillText(name, x, y);
    });
    pen.restore();
    return hit;
  }, item ? `${item.kind}: ширина реки это сумма` : "Рискованных схем в файле нет");
}

/* Крипта: тенге переходят мост и превращаются в монеты кошелька */
function bridgeScene() {
  return living((pen, { w, h: tall, t, c }) => {
    const y = tall * 0.56, a = w * 0.17, b = w * 0.83, deck = x => y - Math.sin(clamp((x - a) / (b - a)) * Math.PI) * tall * 0.2;
    pen.fillStyle = c.ink;   // банк
    pen.beginPath(); pen.moveTo(a - 76, y - 32); pen.lineTo(a - 32, y - 62); pen.lineTo(a + 12, y - 32); pen.fill();
    pen.fillRect(a - 76, y - 28, 88, 6); for (let i = 0; i < 4; i++) pen.fillRect(a - 70 + i * 22, y - 18, 10, 46); pen.fillRect(a - 80, y + 32, 96, 8);
    const hex = (x, cy, r, turn) => { pen.beginPath(); for (let i = 0; i < 6; i++) pen.lineTo(x + Math.cos(turn + i * Math.PI / 3) * r, cy + Math.sin(turn + i * Math.PI / 3) * r); pen.closePath(); };
    for (const [dx, dy, r] of [[34, -32, 25], [34, 18, 25], [-8, -7, 25]]) { hex(b + dx, y + dy, r + Math.sin(t * 1.6 + dx) * 1.2, Math.PI / 6); pen.strokeStyle = c.ink; pen.lineWidth = 3.5; pen.setLineDash([8, 5]); pen.lineDashOffset = -t * 12; pen.stroke(); }
    pen.lineDashOffset = -t * 26; pen.setLineDash([12, 10]); pen.strokeStyle = c.red; pen.lineWidth = 3; pen.beginPath(); for (let x = a + 22; x <= b - 38; x += 6) pen.lineTo(x, deck(x) + 17); pen.stroke(); pen.setLineDash([]);
    for (let i = 0; i < 7; i++) {   // по дороге квадратная купюра становится шестигранной монетой
      const p = wave01(t * 0.085 + i / 7), x = lerp(a + 22, b - 38, p), morph = smooth(part(p, 0.4, 0.6)), fade = Math.min(part(p, 0, 0.06), 1 - part(p, 0.94, 1)), sides = 60, turn = p * Math.PI * 2;
      pen.globalAlpha = fade; pen.fillStyle = c.red; pen.beginPath();
      for (let k = 0; k < sides; k++) {
        const q = k / sides * Math.PI * 2, box = 1 / Math.max(Math.abs(Math.cos(q)) / 1.35, Math.abs(Math.sin(q)) / 0.8), hx = Math.cos(Math.PI / 6) / Math.cos(((q % (Math.PI / 3)) + Math.PI / 3) % (Math.PI / 3) - Math.PI / 6), r = lerp(box, hx, morph) * 13;
        pen.lineTo(x + Math.cos(q + turn * morph) * r, deck(x) - 2 + Math.sin(q + turn * morph) * r);
      }
      pen.closePath(); pen.fill(); pen.fillStyle = "#0b0d10"; pen.font = "800 13px Onest"; pen.textAlign = "center"; pen.fillText(morph < 0.5 ? "₸" : "K", x, deck(x) + 2.5); pen.globalAlpha = 1;
    }
    return null;
  }, "Пунктир: связь предполагаемая");
}

/* Проверка: 320 спрятанных схем падают на сито. Сколько поймано и пропущено, берём из результата проверки */
function sieveScene() {
  const balls = [], order = 180, hash = n => wave01(Math.sin(n * 91.7 + 4.1) * 43758.5);
  let from = null, last = null;
  function fill(data) {
    balls.length = 0;
    const list = data ? data.schemes.flatMap(s => Array.from({ length: s.planted }, (_, i) => i < s.found)) : Array.from({ length: 320 }, () => null);
    list.forEach((caught, i) => balls.push({ caught, x: hash(i), start: hash(i + 700) * 3.4, r: 3.4 + hash(i + 300) * 1.8, pile: 0 }));
    const heights = new Array(order).fill(0);   // пойманные ложатся на сито горкой
    balls.filter(b => b.caught).sort((a, b) => a.start - b.start).forEach(b => { const i = Math.floor(b.x * order); b.pile = heights[i]; for (let k = -1; k <= 1; k++) if (heights[i + k] !== undefined) heights[i + k] = b.pile + 7; });
  }
  return living((pen, { w, h: tall, t, c }) => {
    if (last !== (state.check || null) || from === null) { last = state.check || null; from = calmMotion.matches ? t - 30 : t; fill(last); }
    const time = t - from, net = tall * 0.62, left = 12, wide = w - 24, busy = state.checking;
    pen.fillStyle = c.ink; for (let x = left; x < left + wide; x += 13) pen.fillRect(x + (busy ? Math.sin(t * 34) * 2 : 0), net, 8, 4);
    pen.fillRect(left - 6, net - 20, 4, 26); pen.fillRect(left + wide + 1, net - 20, 4, 26);
    let caught = 0, missed = 0;
    for (const b of balls) {
      const x = left + 8 + b.x * (wide - 16);
      if (b.caught === null) {   // проверка ещё не запускалась: шары просто летят по кругу
        const y = wave01(b.start / 3.4 + t * (busy ? 0.55 : 0.09)) * (tall - 34); pen.fillStyle = y > net ? c.edge : c.mute; pen.globalAlpha = 0.55; pen.beginPath(); pen.arc(x, y, b.r, 0, 7); pen.fill(); pen.globalAlpha = 1; continue;
      }
      const fall = Math.max(0, time - b.start), end = b.caught ? net - b.r - 1 - b.pile : tall - 36 - b.r, y = Math.min(end, -10 + 420 * fall * fall);
      if (fall > 0 && y >= end - 0.5) { if (b.caught) caught += 1; else missed += 1; }
      pen.fillStyle = b.caught ? c.red : c.edge; pen.beginPath(); pen.arc(x, y, b.r, 0, 7); pen.fill();
    }
    if (last) return { text: `Поймали ${caught} из ${balls.length} спрятанных схем, пропустили ${missed}` };
    return null;
  }, "Шар это схема, сито это наши правила");
}

/* Короткие движения внутри страницы. Работе не мешают: число и список видны сразу */
function rollNumbers(root) {
  if (calmMotion.matches) return;
  root.querySelectorAll(".big b, .stat b").forEach(node => {
    const text = node.textContent, goal = parseInt(text, 10);
    if (!Number.isFinite(goal) || node.dataset.rolled) return;
    node.dataset.rolled = "1";
    const from = performance.now(), needle = node.closest("div").parentNode.querySelector(".meter b");
    (function frame(now) {
      const p = settle((now - from) / 650);
      node.textContent = text.replace(/^\d+/, Math.round(goal * p));
      if (needle) needle.style.left = goal * p + "%";
      if (p < 1 && node.isConnected) requestAnimationFrame(frame); else node.textContent = text;
    })(from);
  });
}
function stampOn(card) {   // печать на закрытом деле
  if (!card || calmMotion.matches) return;
  const stamp = h("span", { class: "stamp", "aria-hidden": "true" }, "Закрыто");
  card.append(stamp);
  stamp.addEventListener("animationend", () => stamp.remove());
}
// Переводы в графе появляются по порядку времени, потом по красным стрелкам бежит поток
function unrollGraph(edges, nodes, steps) {
  if (calmMotion.matches) return;
  const list = steps && steps.length ? steps.map(s => JSON.stringify([s.from, s.to])) : [...edges.keys()], pause = Math.min(110, 900 / Math.max(1, list.length)), seen = new Set();
  list.forEach((key, i) => {
    const edge = edges.get(key);
    if (!edge || seen.has(key)) return;
    seen.add(key);
    const [from, to] = JSON.parse(key), delay = `${i * pause}ms`;
    edge.line.classList.add("unroll"); edge.line.style.animationDelay = delay;
    if (!edge.line.classList.contains("guess")) edge.line.setAttribute("pathLength", "1");
    if (edge.label) { edge.label.classList.add("fade-in"); edge.label.style.animationDelay = `${i * pause + 160}ms`; }
    for (const id of [from, to]) if (!seen.has("node " + id)) { seen.add("node " + id); const node = nodes.get(id); if (node) { node.classList.add("fade-in"); node.style.animationDelay = delay; } }
  });
}
// Красная черта под вкладкой переезжает к открытому разделу
function moveMarker(link) {
  const row = link.parentElement, mark = row.querySelector(".tab-mark") || row.appendChild(h("i", { class: "tab-mark", "aria-hidden": "true" }));
  mark.style.width = link.offsetWidth + "px"; mark.style.transform = `translateX(${link.offsetLeft}px)`;
}
