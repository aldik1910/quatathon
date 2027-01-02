// Главная в 3D: город счетов, по которому течёт красная река денег. Камера идёт за прокруткой.
// Каждый столб это счёт из открытого файла, каждая лента это настоящий перевод, каждый этаж башни это дело.
import * as THREE from "./three.js";

// Контуры букв логотипа из шрифта Sofia Sans Extra Condensed (OFL): [ширина, путь]
const LETTERS = {
  O: [472, "M 236 -6 Q 133 -6 79 53 Q 26 111 26 225 L 26 429 Q 26 544 79 602 Q 133 661 236 661 Q 339 661 393 602 Q 446 544 446 429 L 446 225 Q 446 111 393 53 Q 339 -6 236 -6 M 236 127 Q 269 127 284 150 Q 298 173 298 230 L 298 424 Q 298 482 284 505 Q 269 528 236 528 Q 203 528 188 505 Q 174 482 174 424 L 174 230 Q 174 173 188 150 Q 203 127 236 127"],
  U: [472, "M 236 -6 Q 134 -6 83 52 Q 32 111 32 229 L 32 642 Q 32 655 43 655 L 169 655 Q 180 655 180 642 L 180 233 Q 180 172 193 149 Q 207 127 236 127 Q 266 127 279 149 Q 293 172 293 233 L 293 642 Q 293 655 303 655 L 430 655 Q 441 655 441 642 L 441 229 Q 441 111 389 52 Q 338 -6 236 -6"],
  T: [404, "M 139 0 Q 128 0 128 13 L 128 524 L 24 524 Q 13 524 13 537 L 13 642 Q 13 655 24 655 L 380 655 Q 391 655 391 642 L 391 537 Q 391 524 380 524 L 276 524 L 276 13 Q 276 0 265 0"],
  F: [389, "M 45 0 Q 34 0 34 13 L 34 642 Q 34 655 45 655 L 356 655 Q 367 655 367 642 L 367 537 Q 367 524 356 524 L 182 524 L 182 384 L 330 384 Q 342 384 342 370 L 342 268 Q 342 255 330 255 L 182 255 L 182 13 Q 182 0 172 0"],
  L: [361, "M 46 0 Q 34 0 34 13 L 34 642 Q 34 655 46 655 L 170 655 Q 182 655 182 642 L 182 131 L 338 131 Q 350 131 350 118 L 350 13 Q 350 0 339 0"],
  W: [645, "M 122 0 Q 112 0 110 10 L 5 640 Q 2 655 15 655 L 140 655 Q 151 655 153 645 L 182 442 Q 188 393 192 349 Q 195 305 197 259 Q 199 212 200 156 L 202 156 Q 205 190 210 226 Q 215 261 222 296 L 264 514 L 241 622 Q 237 639 250 639 L 371 639 Q 380 639 382 629 L 430 302 Q 435 265 439 229 Q 444 193 446 156 L 448 156 Q 449 213 451 260 Q 453 306 456 351 Q 460 397 466 449 L 493 644 Q 495 655 505 655 L 630 655 Q 642 655 639 640 L 532 11 Q 530 0 521 0 L 385 0 Q 373 0 371 10 L 343 200 Q 338 233 334 265 Q 329 298 325 331 L 323 331 Q 318 298 313 266 Q 308 233 302 200 L 270 10 Q 269 5 265 2 Q 261 0 257 0"],
};

const UNIT = 24 / 667;             // высота буквы 24 метра сцены
const RED3 = new THREE.Color("#ff2a0c");
const NIGHT = "#0a0d11";
const FLOOR_H = 2.9;               // этаж башни
const TOWER = { x: 0, z: -430 };
const STORY_GAP = 34;              // расстояние между счетами вдоль долины
const MAX_PILLARS = 420, MAX_ARCS = 160, MAX_FLOORS = 25;

// Когда что показываем: доли прокрутки
const TIME = { gate: 0.17, story: 0.22, days: [0.62, 0.81], tower: 0.89 };
/* Перелёты без текста проходим быстрее: [начало, конец, во сколько раз]. PACE это узлы [доля прокрутки, место в истории] */
const FLIGHTS = [[0.08, 0.185, 2.4], [0.568, 0.62, 2.4], [0.815, 0.91, 2.4]];
const PACE = (() => {
  const knots = [[0, 0]];
  let way = 0, at = 0;
  for (const [from, to, speed] of [...FLIGHTS, [1, 1, 1]]) {
    way += from - at; knots.push([way, from]);
    way += (to - from) / speed; knots.push([way, to]);
    at = to;
  }
  return knots.map(([scroll, place]) => [scroll / way, place]);
})();
function along(value, from, to) {   // from и to это номера колонок в PACE
  const i = Math.max(1, PACE.findIndex(knot => knot[from] >= value)), a = PACE[i - 1], b = PACE[i];
  return b[from] > a[from] ? a[to] + (b[to] - a[to]) * (value - a[from]) / (b[from] - a[from]) : b[to];
}

const wave = x => x - Math.floor(x);
const chance = n => wave(Math.sin(n * 127.1 + 11.7) * 43758.5453);   // одинаковая «случайность» при каждом открытии
const ease = x => x * x * x * (x * (x * 6 - 15) + 10);

/* Текстуры рисуем сами: рябь денег, штрихи течения, мягкий туман */
function noise(size, grid, seed) {
  const cells = Array.from({ length: grid * grid }, (_, i) => chance(i + seed * 991)), out = new Float32Array(size * size);
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    const u = x / size * grid, v = y / size * grid, i = Math.floor(u), j = Math.floor(v), a = smooth(u - i), b = smooth(v - j);
    const at = (p, q) => cells[(q % grid) * grid + (p % grid)];
    out[y * size + x] = lerp(lerp(at(i, j), at(i + 1, j), a), lerp(at(i, j + 1), at(i + 1, j + 1), a), b);
  }
  return out;
}
function texture(size, paint, color) {
  const canvas = document.createElement("canvas"), pen = canvas.getContext("2d");
  canvas.width = canvas.height = size;
  paint(pen, size);
  const map = new THREE.CanvasTexture(canvas);
  map.wrapS = map.wrapT = THREE.RepeatWrapping;
  map.colorSpace = color ? THREE.SRGBColorSpace : THREE.NoColorSpace;
  map.anisotropy = 4;
  return map;
}
function normals(size, layers, power) {
  const height = new Float32Array(size * size);
  layers.forEach(([grid, weight], n) => noise(size, grid, n + 3).forEach((v, i) => { height[i] += v * weight; }));
  return texture(size, pen => {
    const image = pen.createImageData(size, size);
    for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
      const at = (p, q) => height[((q + size) % size) * size + ((p + size) % size)];
      const dx = (at(x - 1, y) - at(x + 1, y)) * power, dy = (at(x, y - 1) - at(x, y + 1)) * power, k = 1 / Math.hypot(dx, dy, 1), i = (y * size + x) * 4;
      image.data[i] = (dx * k * 0.5 + 0.5) * 255; image.data[i + 1] = (dy * k * 0.5 + 0.5) * 255; image.data[i + 2] = (k * 0.5 + 0.5) * 255; image.data[i + 3] = 255;
    }
    pen.putImageData(image, 0, 0);
  });
}
const streaks = () => texture(256, (pen, size) => {
  pen.fillStyle = "#3a3a3a"; pen.fillRect(0, 0, size, size);
  for (let i = 0; i < 46; i++) {
    const x = chance(i) * size, y = chance(i + 60) * size, long = 30 + chance(i + 120) * 90;
    pen.fillStyle = `rgb(255 255 255 / ${0.25 + chance(i + 180) * 0.6})`;
    for (const shift of [0, -size]) pen.fillRect(x + shift, y, long, 1 + chance(i + 9) * 1.6);
  }
});
const puff = () => texture(128, (pen, size) => {
  const cloud = noise(size, 5, 7), fine = noise(size, 13, 8), image = pen.createImageData(size, size);
  for (let i = 0; i < size * size; i++) {
    const x = (i % size) / size * 2 - 1, y = Math.floor(i / size) / size * 2 - 1;
    image.data[i * 4] = image.data[i * 4 + 1] = image.data[i * 4 + 2] = 255;
    image.data[i * 4 + 3] = 255 * smooth(clamp(1 - Math.hypot(x, y))) * clamp(cloud[i] * 1.1 + fine[i] * 0.5 - 0.2);
  }
  pen.putImageData(image, 0, 0);
});

/* Дымка: гуще у земли, ночью у реки подсвечена красным */
const HAZE_VARS = `uniform vec3 uHaze; uniform vec3 uGlow; uniform float uDense; uniform float uNight; uniform float uClear; varying vec3 vWorld;`;
const HAZE = `{ float far = length(vWorld - cameraPosition), low = exp(-max(vWorld.y, 0.) * .075);
  float hide = 1. - exp(-mix(max(far - uClear, 0.) * 3., far, uNight) * uDense * mix(.75 + .5 * low, .4 + 1.5 * low, uNight));
  float valley = exp(-abs(vWorld.x) * .11) * exp(-max(vWorld.y, 0.) * .2) * smoothstep(-345., -300., vWorld.z);
  gl_FragColor.rgb = mix(gl_FragColor.rgb, uHaze + uGlow * uNight * valley * .1, hide) + uGlow * uNight * valley * .006; }`;

/* Поток: лента шириной w и толщиной thick вдоль кривой. at(t) = { x, y, z, w } */
function ribbonGeometry(at, steps, thick, start = 0) {
  const ring = [];
  for (let i = 0; i < 12; i++) {   // прямоугольник с мягкими краями
    const a = (i + 0.5) / 12 * Math.PI * 2, c = Math.cos(a), s = Math.sin(a);
    ring.push([Math.sign(c) * Math.abs(c) ** 0.35, Math.sign(s) * Math.abs(s) ** 0.5]);
  }
  const place = [], uv = [], index = [], n = ring.length;
  let long = start, last = null;
  for (let i = 0; i <= steps; i++) {
    const t = i / steps, p = at(t), a = at(Math.max(0, t - 0.01)), b = at(Math.min(1, t + 0.01));
    const dir = new THREE.Vector3(b.x - a.x, b.y - a.y, b.z - a.z).normalize(), side = new THREE.Vector3(-dir.z, 0, dir.x).normalize(), up = new THREE.Vector3().crossVectors(side, dir);
    if (last) long += Math.hypot(p.x - last.x, p.y - last.y, p.z - last.z);
    last = p;
    for (let j = 0; j <= n; j++) {
      const [c, s] = ring[j % n], w = p.w / 2 * c, u = thick / 2 * s;
      place.push(p.x + side.x * w + up.x * u, p.y + side.y * w + up.y * u, p.z + side.z * w + up.z * u);
      uv.push(long / 14, j / n * 2);
    }
    if (i) for (let j = 0; j < n; j++) { const q = (i - 1) * (n + 1) + j, r = i * (n + 1) + j; index.push(q, q + 1, r, r, q + 1, r + 1); }
  }
  const shape = new THREE.BufferGeometry();
  shape.setAttribute("position", new THREE.BufferAttribute(new Float32Array(place), 3));
  shape.setAttribute("uv", new THREE.BufferAttribute(new Float32Array(uv), 2));
  shape.setIndex(index);
  shape.computeVertexNormals();
  shape.long = long;
  return shape;
}
function letterShapes(path) {
  const parts = path.split(" "), rings = [];
  for (let i = 0; i < parts.length;) {
    const op = parts[i++], take = () => Number(parts[i++]) * UNIT;
    if (op === "M") { rings.push(new THREE.Path()); rings.at(-1).moveTo(take(), take()); }
    else if (op === "L") rings.at(-1).lineTo(take(), take());
    else rings.at(-1).quadraticCurveTo(take(), take(), take(), take());
  }
  const shape = new THREE.Shape(rings[0].getPoints(8));
  shape.holes = rings.slice(1);
  return shape;
}

/* Весь мир: день снаружи буквы O и ночной город внутри */
function buildWorld(renderer, stories, floors) {
  const scene = new THREE.Scene(), outside = new THREE.Group(), inside = new THREE.Group();
  scene.add(outside, inside);
  const shared = { uHaze: { value: new THREE.Color() }, uGlow: { value: RED3.clone() }, uDense: { value: 0.004 }, uNight: { value: 0 }, uTime: { value: 0 }, uHead: { value: 1e4 }, uDay: { value: 1e4 }, uArcs: { value: 0 }, uClear: { value: 135 } };

  function hazy(material, { vars = "", vertexVars = "", vertex = "", color = "", end = "" } = {}) {
    material.onBeforeCompile = shader => {
      Object.assign(shader.uniforms, shared);
      shader.vertexShader = shader.vertexShader.replace("#include <common>", `#include <common>\nvarying vec3 vWorld; ${vertexVars}`)
        .replace("#include <project_vertex>", `#include <project_vertex>\nvec4 spot = vec4(transformed, 1.);\n#ifdef USE_INSTANCING\nspot = instanceMatrix * spot;\n#endif\nvWorld = (modelMatrix * spot).xyz; ${vertex}`);
      shader.fragmentShader = shader.fragmentShader.replace("#include <common>", `#include <common>\n${HAZE_VARS} ${vars}`)
        .replace("#include <emissivemap_fragment>", `#include <emissivemap_fragment>\n${color}`)
        .replace("#include <dithering_fragment>", `${end}\n${HAZE}\n#include <dithering_fragment>`);
    };
    material.customProgramCacheKey = () => vars + vertex + color + end;
    return material;
  }

  // Свет и отражения
  const sky = new THREE.Scene(), makeLight = (w, hgt, x, y, z, value) => {
    const lamp = new THREE.Mesh(new THREE.PlaneGeometry(w, hgt), new THREE.MeshBasicMaterial({ color: new THREE.Color(value, value, value), side: THREE.DoubleSide }));
    lamp.position.set(x, y, z); lamp.lookAt(0, 0, 0); sky.add(lamp);
  };
  sky.add(new THREE.Mesh(new THREE.SphereGeometry(60, 24, 16), new THREE.ShaderMaterial({ side: THREE.BackSide, vertexShader: "varying float h; void main(){ h = normalize(position).y; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }",
    fragmentShader: "varying float h; void main(){ gl_FragColor = vec4(mix(vec3(.24,.27,.29), vec3(.78,.84,.88), smoothstep(-.25, .5, h)), 1.); }" })));
  makeLight(26, 10, -20, 26, 14, 7); makeLight(8, 30, 34, 12, 6, 4); makeLight(40, 3, 0, 14, -34, 5);
  const maker = new THREE.PMREMGenerator(renderer);
  scene.environment = maker.fromScene(sky, 0.03).texture;
  maker.dispose();
  const sun = new THREE.DirectionalLight("#fff6ee", 2.6);
  sun.position.set(-70, 90, 70); sun.target.position.set(45, 0, 0);
  sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.bias = -0.0006; sun.shadow.normalBias = 0.05; sun.shadow.radius = 5;
  Object.assign(sun.shadow.camera, { left: -90, right: 90, top: 70, bottom: -70, near: 10, far: 260 });
  sun.shadow.autoUpdate = false; sun.shadow.needsUpdate = true;
  scene.add(sun, sun.target);

  const wavy = normals(256, [[4, 1], [9, 0.6], [21, 0.25]], 9), grain = normals(256, [[24, 0.5], [70, 0.5], [128, 0.4]], 2.2), lines = streaks();
  const steel = hazy(new THREE.MeshStandardMaterial({ color: "#050607", roughness: 0.5, metalness: 0.1, envMapIntensity: 0.32, normalMap: grain, normalScale: new THREE.Vector2(0.28, 0.28) }));
  grain.repeat.set(0.16, 0.16);
  const flows = [];
  function flow(cut) {
    const map = wavy.clone(), glow = lines.clone();
    map.repeat.set(1, 0.5); glow.repeat.set(1, 1);
    const material = hazy(new THREE.MeshPhysicalMaterial({ color: "#f01a02", roughness: 0.34, metalness: 0, envMapIntensity: 0.5, specularColor: new THREE.Color("#ff2a10"), specularIntensity: 1, clearcoat: 0.12, clearcoatRoughness: 0.2, normalMap: map, normalScale: new THREE.Vector2(0.75, 0.75), emissive: "#ff3310", emissiveMap: glow, emissiveIntensity: 0.4 }),
      cut ? { vars: "uniform float uHead;", color: "float tip = vWorld.z - uHead; if (tip < 0.) discard; totalEmissiveRadiance += vec3(1., .5, .3) * exp(-tip * .35) * 1.6;" } : {});
    flows.push({ map, glow, material });
    return material;
  }

  // Снаружи: буквы, пол и река, которая уходит в букву O
  const letters = new THREE.Group();
  let x = -236 * UNIT;
  for (const letter of "OUTFLOW") {
    const [width, path] = LETTERS[letter];
    const body = new THREE.Mesh(new THREE.ExtrudeGeometry(letterShapes(path), { depth: 11.4, bevelEnabled: true, bevelThickness: 0.3, bevelSize: 0.16, bevelOffset: -0.16, bevelSegments: 3, curveSegments: 10 }), steel);
    body.position.set(x, 0, -11.7); body.castShadow = body.receiveShadow = true;
    letters.add(body);
    x += width * UNIT;
  }
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(1400, 1400), hazy(new THREE.MeshStandardMaterial({ color: "#c9d1d6", roughness: 0.62, metalness: 0, normalMap: grain.clone(), normalScale: new THREE.Vector2(0.25, 0.25) })));
  floor.material.normalMap.repeat.set(120, 120);
  floor.rotation.x = -Math.PI / 2; floor.receiveShadow = true;
  const course = new THREE.CatmullRomCurve3([[170, 1.6, 46], [118, 1.9, 40], [78, 3.4, 21], [44, 2.4, 25], [18, 2.2, 37], [2, 4.2, 30], [0, 6.6, 12], [0, 7, 0], [0, 7, -12]].map(p => new THREE.Vector3(...p)), false, "centripetal");
  const river = new THREE.Mesh(ribbonGeometry(t => ({ ...course.getPoint(t), w: 3.7 }), 320, 1.25), flow(false));
  river.castShadow = river.receiveShadow = true;
  const curtain = new THREE.Mesh(new THREE.PlaneGeometry(6, 18), new THREE.MeshBasicMaterial({ color: "#020304" }));
  curtain.position.set(0, 11.8, -11.95);
  outside.add(letters, floor, river, curtain);

  // Внутри: долина со счетами одного или двух дел
  const curves = [], labels = [], pillars = new Map();
  let z = -46, id = 0;
  const views = [];
  for (const story of stories) {
    const long = STORY_GAP * (story.columns.length - 1), thick = 6.4 / story.most;
    placeScene(story, 0, long / 0.55, 60, thick);
    const near = story.sources[0].x, toZ = v => z - (v - near), side = 1.5;
    const material = flow(true);
    const add = (at, tall = 1.1) => {
      const shape = ribbonGeometry(at, 44, tall, id++ * 3), body = new THREE.Mesh(shape, material);
      body.frustumCulled = false;
      inside.add(body); curves.push(at);
    };
    for (const r of story.ribbons) {
      const bend = t => lerp(r.y0, r.y1, smooth(Math.min(1, t / 0.55))) * side;
      add(t => ({ x: bend(t), y: 1.1 + Math.sin(t * Math.PI) * 0.7, z: toZ(lerp(r.x0, r.x1, t)), w: Math.max(0.5, lerp(r.size, r.end, t)) }));
      if (story.ribbons.length <= 14) labels.push({ kind: "sum", text: money(r.row.amount), spot: new THREE.Vector3(bend(0.66), 3, toZ(lerp(r.x0, r.x1, 0.66))) });
    }
    for (const [account, sum] of story.sums) {
      const all = [...story.sources, ...story.middle, ...story.sinks].find(s => s.account === account), name = account.replace("\u200b", ""), risk = state.accountById.get(name)?.risk_score || 0;
      const spot = { x: all.y * side, z: toZ(all.x) }, wide = clamp(all.size + 2.6, 3.4, 11), tall = 3.4 + risk / 100 * 3.4;
      const own = { x: spot.x, z: spot.z, w: wide, d: 4.6, tall, risk, story: true };
      pillars.set(pillars.has(name) ? account : name, own);
      labels.push({ kind: "account", text: name, risk, spot: new THREE.Vector3(spot.x, tall + 1.3, spot.z) });
      void sum;
    }
    // Река входит в первый счёт из предыдущей сцены
    const first = story.sources[0], w = Math.min(3.7, first.size), from = views.length ? views.at(-1).end + 18 : -10;
    if (story.sources.length === 1) add(t => ({ x: lerp(0, first.y * side, smooth(t)), y: lerp(views.length ? 1.1 : 7, 1.1, smooth(clamp(t * 1.4))), z: lerp(from, toZ(first.x), t), w: lerp(views.length ? 0.6 : 3.7, w, t) }), 1.2);
    views.push({ start: z, end: z - long, story });
    z -= long + 58;
  }

  // Остальные счета файла: город вокруг долины. Высота столба это оборот, красная крыша это высокий риск
  const turnover = a => a.sent_sum + a.received_sum, most = Math.max(...state.accounts.map(turnover));
  const others = [...state.accounts].filter(a => !pillars.has(a.account)).sort((a, b) => b.risk_score - a.risk_score || turnover(b) - turnover(a)).slice(0, MAX_PILLARS);
  const cells = [];
  for (let row = 0; row < 26; row++) for (let col = 0; col < 9; col++) for (const half of [-1, 1]) cells.push({ x: half * (25 + col * 15), z: 6 - row * 15, order: col * 0.55 + chance(row * 31 + col * 7 + half) * 5 });
  cells.sort((a, b) => a.order - b.order);
  others.forEach((account, i) => {
    const cell = cells[i % cells.length], wide = 5 + chance(i + 5) * 4.4;
    pillars.set(account.account, { x: cell.x + (chance(i + 1) - 0.5) * 5, z: cell.z + (chance(i + 2) - 0.5) * 5, w: wide, d: 5 + chance(i + 3) * 4.4, tall: 5 + 48 * Math.sqrt(turnover(account) / most), risk: account.risk_score });
  });
  // Сколько денег прошло через счёт к каждому дню: столб растёт вместе со счётчиком
  const list = [...pillars.values()], names = [...pillars.keys()], place = new Map(names.map((name, i) => [name, i]));
  const tx = state.transactions, first = new Date(tx[0].timestamp.slice(0, 10)), dayOf = time => Math.round((new Date(time.slice(0, 10)) - first) / DAY_MS) + 1;
  const total = dayOf(tx.at(-1).timestamp), marksAt = Math.min(total, 60), grown = list.map(() => new Float32Array(marksAt + 1));
  tx.forEach(row => {
    const at = Math.ceil(dayOf(row.timestamp) / total * marksAt);
    for (const account of [row.sender_account, row.receiver_account]) { const i = place.get(account); if (i !== undefined) grown[i][at] += row.amount; }
  });
  grown.forEach(sums => { for (let i = 1; i <= marksAt; i++) sums[i] += sums[i - 1]; const all = sums[marksAt] || 1; for (let i = 0; i <= marksAt; i++) sums[i] = Math.sqrt(sums[i] / all); });

  const box = new THREE.BoxGeometry(1, 1, 1); box.translate(0, 0.5, 0);
  box.setAttribute("aRisk", new THREE.InstancedBufferAttribute(new Float32Array(list.map(p => p.risk)), 1));
  const city = new THREE.InstancedMesh(box, hazy(new THREE.MeshStandardMaterial({ color: "#2b343b", roughness: 0.5, metalness: 0.55 }), {
    vertexVars: "attribute float aRisk; varying float vRisk; varying float vRoof; varying float vTall;", vertex: "vRisk = aRisk; vRoof = position.y; vTall = length(instanceMatrix[1].xyz);",
    vars: "varying float vRisk; varying float vRoof; varying float vTall;",
    color: `float under = (1. - vRoof) * vTall, seam = smoothstep(.03, .07, abs(fract(vWorld.y / 2.6) - .5));
      diffuseColor.rgb *= mix(.45, 1., seam);
      vec3 lamp = vRisk >= 70. ? vec3(1., .055, .012) : vRisk >= 40. ? vec3(1., .42, .06) : vec3(.5, .66, .76);
      float side = step(.001, 1. - vRoof), power = vRisk >= 70. ? 1.7 : vRisk >= 40. ? .7 : .12;
      totalEmissiveRadiance += lamp * power * mix(.32, smoothstep(.34, .26, under), side);
      totalEmissiveRadiance += lamp * power * .1 * exp(-under * .7) * side;` }), list.length);
  city.instanceMatrix.setUsage(THREE.DynamicDrawUsage); city.frustumCulled = false;
  const matrix = new THREE.Matrix4();
  let grownAt = -1;
  function grow(d) {   // d: день от 0 до total
    const at = clamp(d / total) * marksAt;
    if (at === grownAt) return;
    grownAt = at;
    const low = Math.floor(at), high = Math.min(marksAt, low + 1);
    list.forEach((p, i) => {
      const tall = Math.max(0.35, p.tall * lerp(grown[i][low], grown[i][high], at - low));
      matrix.makeScale(p.w, tall, p.d).setPosition(p.x, 0, p.z);
      city.setMatrixAt(i, matrix);
    });
    city.instanceMatrix.needsUpdate = true;
  }
  grow(total);
  inside.add(city);

  // Рискованные переводы между счетами: дуги появляются в свой день
  const risky = tx.filter(row => row.risk_score >= 70 && place.has(row.sender_account) && place.has(row.receiver_account) && row.sender_account !== row.receiver_account).slice(0, MAX_ARCS);
  const arcs = [];
  for (const row of risky) {
    const a = list[place.get(row.sender_account)], b = list[place.get(row.receiver_account)], far = Math.hypot(a.x - b.x, a.z - b.z);
    const curve = new THREE.QuadraticBezierCurve3(new THREE.Vector3(a.x, a.tall, a.z), new THREE.Vector3((a.x + b.x) / 2, Math.max(a.tall, b.tall) + 8 + far * 0.32, (a.z + b.z) / 2), new THREE.Vector3(b.x, b.tall, b.z));
    arcs.push({ shape: new THREE.TubeGeometry(curve, 26, 0.3, 5), day: dayOf(row.timestamp) });
  }
  if (arcs.length) inside.add(new THREE.Mesh(joinArcs(arcs), new THREE.ShaderMaterial({ uniforms: shared, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    vertexShader: "attribute float aDay; varying vec2 vUv; varying float vDay; varying vec3 vWorld; void main(){ vUv = uv; vDay = aDay; vWorld = position; gl_Position = projectionMatrix * viewMatrix * vec4(position, 1.); }",
    fragmentShader: "uniform float uDay, uArcs, uTime, uDense; varying vec2 vUv; varying float vDay; varying vec3 vWorld; void main(){ float grown = (uDay - vDay) * 1.6; if (vUv.x > grown || uArcs < .01) discard; float tip = exp(-(grown - vUv.x) * 9.), run = smoothstep(.93, 1., fract(vUv.x * 2. - uTime * .5 + vDay * .37)); float fade = exp(-length(vWorld - cameraPosition) * uDense * .3); gl_FragColor = vec4((vec3(1., .1, .025) * (.42 + run * 1.1) + vec3(1., .6, .4) * tip) * uArcs * fade, 1.); }" })));

  const ground = new THREE.Mesh(new THREE.PlaneGeometry(1400, 1400), hazy(new THREE.MeshStandardMaterial({ color: "#1a2126", roughness: 0.36, metalness: 0.4, normalMap: floor.material.normalMap, normalScale: new THREE.Vector2(0.5, 0.5) }),
    { color: "float way = exp(-abs(vWorld.x) * .17) * smoothstep(-345., -300., vWorld.z) * step(uHead - 6., vWorld.z); totalEmissiveRadiance += vec3(1., .1, .02) * way * .05;", vars: "uniform float uHead;" }));
  ground.rotation.x = -Math.PI / 2;
  inside.add(ground);

  // Башня дел: этаж это дело, сверху самый высокий риск
  const tower = new THREE.Group(), levels = [];
  tower.position.set(TOWER.x, 0, TOWER.z);
  const slab = new THREE.BoxGeometry(25, FLOOR_H - 0.7, 25);
  floors.forEach((item, i) => {
    const material = hazy(new THREE.MeshStandardMaterial({ color: "#5b6972", roughness: 0.34, metalness: 0.55, emissive: "#ff2a0c", emissiveIntensity: 0 }));
    const level = new THREE.Mesh(slab, material), top = floors.length - 1 - i;
    level.position.y = (top + 0.5) * FLOOR_H; level.rotation.y = 0.5 + top * 0.028; level.userData.case = i;
    levels.push(level); tower.add(level);
  });
  const core = new THREE.Mesh(new THREE.BoxGeometry(17, floors.length * FLOOR_H, 17), new THREE.MeshBasicMaterial({ color: "#ff3a14" }));
  core.position.y = floors.length * FLOOR_H / 2; core.rotation.y = 0.8;
  tower.add(core);
  inside.add(tower);

  // Туман в долине: мягкие облака, которые медленно плывут
  const cloud = new THREE.InstancedBufferGeometry(), sheet = new THREE.PlaneGeometry(1, 1), many = 90, spots = new Float32Array(many * 4);
  cloud.index = sheet.index; cloud.attributes.position = sheet.attributes.position; cloud.attributes.uv = sheet.attributes.uv;
  for (let i = 0; i < many; i++) {
    const night = i >= 26;
    spots.set(night ? [(chance(i) - 0.5) * 190, 1 + chance(i + 40) * 6, 0 - chance(i + 80) * 400, 34 + chance(i + 120) * 46] : [-70 + chance(i) * 230, 1 + chance(i + 40) * 5, 16 - chance(i + 80) * 110, 36 + chance(i + 120) * 44], i * 4);
  }
  cloud.setAttribute("aSpot", new THREE.InstancedBufferAttribute(spots, 4));
  const mist = new THREE.Mesh(cloud, new THREE.ShaderMaterial({ uniforms: { ...shared, uMap: { value: puff() } }, transparent: true, depthWrite: false,
    vertexShader: "attribute vec4 aSpot; uniform float uTime, uNight; varying vec2 vUv; varying vec3 vWorld; varying float vShow; void main(){ vUv = uv; vec3 c = aSpot.xyz; c.x += sin(uTime * .05 + aSpot.w) * 9.; vShow = step(26., float(gl_InstanceID)) > .5 ? uNight : 1. - uNight; vec4 view = viewMatrix * vec4(c, 1.); vShow *= smoothstep(8., 40., -view.z); view.xy += position.xy * vec2(aSpot.w, aSpot.w * .42); vWorld = c + vec3(position.x * aSpot.w, position.y * aSpot.w * .42, 0.); gl_Position = projectionMatrix * view; }",
    fragmentShader: "uniform sampler2D uMap; uniform vec3 uHaze, uGlow; uniform float uNight; varying vec2 vUv; varying vec3 vWorld; varying float vShow; void main(){ float a = texture2D(uMap, vUv).a * vShow; float valley = exp(-abs(vWorld.x) * .05) * smoothstep(-345., -290., vWorld.z); vec3 c = mix(uHaze * 1.06, uHaze * 2.2 + uGlow * valley * .035, uNight); gl_FragColor = vec4(c, a * mix(.22, .42, uNight)); }" }));
  mist.frustumCulled = false; mist.renderOrder = 5;
  scene.add(mist);

  // Искры над рекой считает видеокарта: каждая точка сама находит место на своей ленте
  const STEPS = 64, way = new Float32Array((curves.length + 1) * STEPS * 4);
  [t => ({ ...course.getPoint(t), w: 3.7 }), ...curves].forEach((at, row) => { for (let i = 0; i < STEPS; i++) { const p = at(i / (STEPS - 1)); way.set([p.x, p.y, p.z, p.w], (row * STEPS + i) * 4); } });
  const ways = new THREE.DataTexture(way, STEPS, curves.length + 1, THREE.RGBAFormat, THREE.FloatType);
  ways.needsUpdate = true;
  const count = 900 + curves.length * 170, seeds = new Float32Array(count * 4);
  for (let i = 0; i < count; i++) seeds.set([chance(i), chance(i + 0.31), chance(i + 0.67), i < 900 ? 0 : 1 + (i % curves.length)], i * 4);
  const dust = new THREE.BufferGeometry();
  dust.setAttribute("position", new THREE.BufferAttribute(new Float32Array(count * 3), 3));
  dust.setAttribute("aSeed", new THREE.BufferAttribute(seeds, 4));
  const sparks = new THREE.Points(dust, new THREE.ShaderMaterial({ uniforms: { ...shared, uWays: { value: ways }, uRows: { value: curves.length + 1 }, uPixel: { value: 1 } }, transparent: true, depthWrite: false,
    vertexShader: `attribute vec4 aSeed; uniform sampler2D uWays; uniform float uTime, uRows, uPixel, uNight, uHead; varying float vFade; varying float vHot;
      void main(){ float age = fract(aSeed.x + uTime * (.05 + aSeed.y * .05)), t = fract(aSeed.z + age * .35), row = (aSeed.w + .5) / uRows;
        float cell = t * 63.; vec4 a = texture2D(uWays, vec2((floor(cell) + .5) / 64., row)), b = texture2D(uWays, vec2((min(floor(cell) + 1., 63.) + .5) / 64., row)), p = mix(a, b, fract(cell));
        vec3 c = p.xyz; c.x += (aSeed.y - .5) * p.w * (1. + age * 1.5) + sin(uTime * .7 + aSeed.x * 40.) * age * 1.4; c.y += .6 + age * age * (3. + aSeed.y * 9.);
        vec4 view = viewMatrix * vec4(c, 1.); float mine = aSeed.w < .5 ? 1. - uNight : uNight; vHot = aSeed.y;
        vFade = sin(age * 3.1416) * mine * smoothstep(1., 9., -view.z) * step(uHead, c.z + aSeed.w * 0.); gl_PointSize = uPixel * (.1 + aSeed.y * .16) / -view.z; gl_Position = projectionMatrix * view; }`,
    fragmentShader: "uniform float uNight; varying float vFade; varying float vHot; void main(){ float d = length(gl_PointCoord - .5) * 2.; float a = smoothstep(1., .1, d) * vFade; if (a < .01) discard; gl_FragColor = vec4(mix(vec3(1., .1, .02), vec3(1., .42, .18), vHot) * mix(1., 2.4, uNight), a); }" }));
  sparks.frustumCulled = false; sparks.renderOrder = 6;
  scene.add(sparks);

  return { scene, outside, inside, letters, floor, curtain, sun, shared, flows, labels, levels, tower, views, grow, total, first, dayOf, sparks, steel, core };
}
function joinArcs(arcs) {
  const count = arcs.reduce((n, a) => n + a.shape.attributes.position.count, 0), place = new Float32Array(count * 3), uv = new Float32Array(count * 2), days = new Float32Array(count), index = [];
  let from = 0;
  for (const { shape, day: number } of arcs) {
    place.set(shape.attributes.position.array, from * 3); uv.set(shape.attributes.uv.array, from * 2); days.fill(number, from, from + shape.attributes.position.count);
    for (const i of shape.index.array) index.push(i + from);
    from += shape.attributes.position.count; shape.dispose();
  }
  const all = new THREE.BufferGeometry();
  all.setAttribute("position", new THREE.BufferAttribute(place, 3)); all.setAttribute("uv", new THREE.BufferAttribute(uv, 2)); all.setAttribute("aDay", new THREE.BufferAttribute(days, 1));
  all.setIndex(index);
  all.computeBoundingSphere();
  return all;
}

/* Последняя обработка кадра: свечение красного, мягкая глубина резкости, цвет, зерно */
function buildLens(renderer) {
  const screen = new THREE.Mesh(new THREE.PlaneGeometry(2, 2)), camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1), scene = new THREE.Scene();
  screen.frustumCulled = false;
  scene.add(screen);
  const target = (samples, depth) => new THREE.WebGLRenderTarget(4, 4, { type: THREE.HalfFloatType, samples, depthBuffer: depth });
  const full = target(4, true), soft = [target(0, false), target(0, false)], glow = [target(0, false), target(0, false)];
  const pass = (uniforms, code) => new THREE.ShaderMaterial({ uniforms, depthTest: false, depthWrite: false, vertexShader: "varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0., 1.); }", fragmentShader: "varying vec2 vUv; " + code });
  const blur = pass({ uMap: { value: null }, uStep: { value: new THREE.Vector2() }, uHot: { value: 0 } }, `uniform sampler2D uMap; uniform vec2 uStep; uniform float uHot;
    vec3 take(vec2 p){ vec3 c = min(texture2D(uMap, p).rgb, vec3(6.)); if (uHot > .5) c *= smoothstep(.12, .7, c.r - max(c.g, c.b) * 1.1); return c; }
    void main(){ vec3 c = take(vUv) * .227; c += (take(vUv + uStep * 1.385) + take(vUv - uStep * 1.385)) * .316; c += (take(vUv + uStep * 3.231) + take(vUv - uStep * 3.231)) * .0703; gl_FragColor = vec4(c, 1.); }`);
  const final = pass({ uSharp: { value: full.texture }, uSoft: { value: soft[1].texture }, uGlow: { value: glow[1].texture }, uTime: { value: 0 }, uNight: { value: 0 }, uFocus: { value: 0.5 }, uBlur: { value: 0.6 }, uGlowing: { value: 0.4 }, uDark: { value: 0 } },
    `uniform sampler2D uSharp, uSoft, uGlow; uniform float uTime, uNight, uFocus, uBlur, uGlowing, uDark;
    void main(){ vec3 sharp = texture2D(uSharp, vUv).rgb, c = mix(sharp, texture2D(uSoft, vUv).rgb, smoothstep(.16, .6, abs(vUv.y - uFocus)) * uBlur);
      c += texture2D(uGlow, vUv).rgb * uGlowing;
      float edge = smoothstep(.45, 1.05, length((vUv - .5) * vec2(1.05, 1.15))); c *= 1. - edge * .5 * uNight;
      vec3 rich = c / (1. + max(vec3(0.), c - .8) * .55); c = mix(c, rich, .9);
      c = mix(c, c * c * (3. - 2. * min(c, 1.)) , .18 * uNight); c *= 1. - uDark;
      c = mix(c * 12.92, 1.055 * pow(max(c, vec3(.0001)), vec3(1. / 2.4)) - .055, step(.0031308, c));
      c += (fract(sin(dot(gl_FragCoord.xy + fract(uTime) * 91., vec2(12.9898, 78.233))) * 43758.5453) - .5) * mix(.008, .028, uNight);
      gl_FragColor = vec4(c, 1.); }`);
  function run(material, to) { screen.material = material; renderer.setRenderTarget(to); renderer.render(scene, camera); }
  function smear(from, pair, spread, hot) {
    const { width, height } = pair[0];
    blur.uniforms.uMap.value = from; blur.uniforms.uStep.value.set(spread / width, 0); blur.uniforms.uHot.value = hot; run(blur, pair[0]);
    blur.uniforms.uMap.value = pair[0].texture; blur.uniforms.uStep.value.set(0, spread / height); blur.uniforms.uHot.value = 0; run(blur, pair[1]);
  }
  return {
    final,
    size(w, height) { full.setSize(w, height); soft.forEach(t => t.setSize(w >> 1, height >> 1)); glow.forEach(t => t.setSize(w >> 3, height >> 3)); },
    render(world, view) {
      renderer.setRenderTarget(full); renderer.render(world, view);
      smear(full.texture, soft, 1.6, 0); smear(soft[1].texture, glow, 1.2, 1); smear(glow[1].texture, glow, 2.4, 0);
      run(final, null);
    },
    dispose() { [full, ...soft, ...glow].forEach(t => t.dispose()); },
  };
}

/* Сцена с текстом поверх. Возвращает то же, что и простая версия: box, stage, measure, draw */
export function cityStory(items) {
  const canvas = h("canvas", { "aria-hidden": "true" }), filming = localStorageGet("outflow-motion") === "film";   // film: съёмка ролика, качество не снижаем
  const context = canvas.getContext("webgl2", { alpha: true, antialias: false, stencil: false, powerPreference: "high-performance", failIfMajorPerformanceCaveat: !filming });
  if (!context) throw new Error("видеокарта недоступна");
  const chip = context.getExtension("WEBGL_debug_renderer_info"), name = chip ? context.getParameter(chip.UNMASKED_RENDERER_WEBGL) : "";
  if (!filming && /swiftshader|llvmpipe|basic render|software/i.test(name)) throw new Error("компьютер рисует 3D без видеокарты");
  const renderer = new THREE.WebGLRenderer({ canvas, context, antialias: false });
  renderer.toneMapping = THREE.NoToneMapping;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFShadowMap;
  const stories = items.slice(0, 2).map(flowScene), floors = state.cases.slice(0, MAX_FLOORS);
  const world = buildWorld(renderer, stories, floors), lens = buildLens(renderer), camera = new THREE.PerspectiveCamera(35, 1, 0.1, 900);
  const { shared, views } = world;

  // Текст: заголовок, подписи к двум делам, счётчик дней, выбор этажа
  const hero = h("div", { class: "city-hero" }, heroTitle(),
    h("p", {}, heroText()),
    heroButtons(), heroFoot());
  const captions = stories.map(({ item }) => h("article", { class: "city-caption" }, h("h2", {}, item.kind), h("p", {}, item.story), h("a", { class: "btn light", href: "#cases/" + encodeURIComponent(item.key) }, `Открыть дело, риск ${item.risk}`)));
  const tags = world.labels.map(label => h("div", { class: `city-tag ${label.kind}${label.risk >= 70 ? " hot" : ""}` }, label.text, label.kind === "account" ? h("small", {}, `риск ${label.risk}`) : null));

  const count = h("b", {}), date = h("p", { class: "date" }), seen = h("dd", {}), found = h("dd", {}), bar = h("i", {}), digits = Math.max(2, String(world.total).length);
  const kinds = new Map();
  [...state.cases].sort((a, b) => a.start.localeCompare(b.start)).forEach(c => { if (c.tx_ids.length > 1 && !kinds.has(c.kind)) kinds.set(c.kind, c); });
  const wanted = ["Сбор и вывод", "Кольцо", "Цепочка посредников", "Разделили и собрали"];
  const marks = [...kinds.values()].sort((a, b) => wanted.includes(b.kind) - wanted.includes(a.kind)).slice(0, 4).sort((a, b) => a.start.localeCompare(b.start))
    .map(c => ({ day: world.dayOf(c.start), node: h("li", {}, h("b", {}, c.kind), h("span", {}, `день ${world.dayOf(c.start)}`)) }));
  const days = h("div", { class: "city-days" }, h("h2", {}, "День за днём"), h("div", { class: "counter" }, h("span", {}, "День"), count, h("span", {}, `из ${world.total}`)), date,
    h("dl", {}, h("div", {}, h("dt", {}, "Операций"), seen), h("div", {}, h("dt", {}, "С высоким риском"), found)), h("div", { class: "days-bar" }, bar), h("ol", { class: "marks" }, marks.map(m => m.node)),
    h("p", { class: "city-key" }, "Столб это счёт, высота это оборот. Красная крыша: высокий риск."));

  const info = h("div", { class: "pick-info" }), code = i => String(i + 1).padStart(2, "0");
  const doors = floors.map((item, i) => h("a", { class: "door", href: "#cases/" + encodeURIComponent(item.key), "aria-label": `Дело ${code(i)}: ${item.kind}, ${money(item.amount)}, риск ${item.risk}`, onmouseenter: () => pick(i), onfocus: () => pick(i), onclick: event => { event.preventDefault(); enter(i); } }, code(i)));
  const lobby = h("div", { class: "city-lobby" }, h("h2", {}, "С чего начать"), h("p", { class: "city-key" }, `Каждый этаж это дело. Сверху самый высокий риск.${state.cases.length > floors.length ? ` Здесь ${floors.length} из ${state.cases.length}.` : ""} Наведите на этаж и нажмите, чтобы войти.`), info, h("div", { class: "doors" }, doors));
  let chosen = 0, entering = null;
  function pick(i) {
    chosen = i;
    const item = floors[i];
    doors.forEach((door, n) => door.classList.toggle("lit", n === i));
    info.replaceChildren(h("p", { class: "huge" }, money(item.amount)), h("div", { class: "row" }, badge(item.risk), h("h3", {}, `Дело ${code(i)}. ${item.kind}`)), h("p", {}, item.story));
  }
  function enter(i) { pick(i); entering = { i, at: performance.now() }; setTimeout(() => go("cases", floors[i].key), 620); }
  pick(0);

  const STOPS = [["Начало", 0], ["Путь денег", 0.27], ["По дням", 0.76], ["Дела", 0.97]];
  const jump = p => { const place = box.getBoundingClientRect(); scrollTo({ top: scrollY + place.top + along(p, 1, 0) * (place.height - stage.clientHeight), behavior: "smooth" }); };
  const rail = h("nav", { class: "city-rail", "aria-label": "Части истории" }, STOPS.map(([name, p]) => h("button", { type: "button", onclick: () => jump(p) }, name)));
  const layer = h("div", { class: "city-layer" }, tags, hero, captions, days, lobby, rail);
  const stage = h("div", { class: "stage city-stage" }, canvas, layer);
  const box = h("section", { class: "city", "aria-label": "История денег из открытого файла" }, stage);

  // Маршрут камеры: доля прокрутки, место, куда смотрит
  let route = [], size = { width: 1, height: 1 }, tall = false;
  const mouse = { x: 0, y: 0, dx: 0, dy: 0 }, ray = new THREE.Raycaster();
  function plan() {
    const wide = size.width / size.height;
    tall = wide < 0.9;
    const back = tall ? clamp(96 / wide, 120, 235) : clamp(212 / wide, 104, 170), side = tall ? 46 : 47, first = views[0], last = views.at(-1), storyEnd = TIME.days[0] - 0.035;
    route = [[0, [side + (tall ? 3 : 6), tall ? 15 : 10, back], [side + 3, tall ? 42 : 19, 0]], [0.05, [side, 10.5, back * 0.93], [side - 3, tall ? 36 : 18, 0]], [0.12, [0.6, 12, 36], [0, 11.8, 0]], [TIME.gate - 0.02, [0, 11.8, 9], [0, 11.8, -20]], [TIME.gate + 0.02, [0, 11.8, -13], [0, 9, -50]]];
    if (tall) {   // на низком телефоне кнопки длиннее: взгляд выше, и буквы опускаются под кнопки
      const button = hero.querySelector(".btn"), under = button.getBoundingClientRect().bottom - hero.getBoundingClientRect().top + 10, look = route[0][2], eye = camera.clone();
      const head = Math.max(...world.letters.children.map(body => { body.geometry.computeBoundingBox(); return body.position.y + body.geometry.boundingBox.max.y * body.scale.y; }));
      for (; look[1] < 60; look[1] += 1) {
        eye.position.set(...route[0][1]); eye.lookAt(...look); eye.updateMatrixWorld();
        if ((0.5 - new THREE.Vector3(0, head, 0).project(eye).y * 0.5) * size.height >= under) break;
      }
    }
    views.forEach((view, i) => {
      const from = lerp(TIME.story, storyEnd, i / views.length), to = lerp(TIME.story, storyEnd, (i + 1) / views.length);
      route.push([from + 0.015, [i ? -5 : 2, 13, view.start + 36], [0, 2, view.start - 16]], [lerp(from, to, 0.55), [9, 15, lerp(view.start, view.end, 0.5) + 34], [-1, 1, lerp(view.start, view.end, 0.5) - 14]], [to - 0.015, [-3, 15, view.end + 40], [0, 2, view.end - 6]]);
    });
    route.push([TIME.days[0], [-120, tall ? 210 : 128, first.start + 40], [tall ? 0 : -34, 0, -150]], [TIME.days[1], [-96, tall ? 240 : 146, -40], [tall ? 0 : -42, 0, -196]]);
    const high = floors.length * FLOOR_H, away = Math.max(62, high * 2.25) * (tall ? 1.15 : 1);
    route.push([TIME.tower, [-34, high * 0.72 + 6, TOWER.z + away + 40], [tall ? 0 : -14, high * 0.5, TOWER.z]], [1, [tall ? 0 : -22, high * 0.52 + 3, TOWER.z + away], [tall ? 0 : -21, high * (tall ? 0.2 : 0.58), TOWER.z]]);
    void last;
    shared.uClear.value = Math.max(135, back + 25);   // издалека буквы не должны тонуть в дымке
  }
  function measure() {
    const width = stage.clientWidth, height = stage.clientHeight;
    size = { width, height };
    size.text = Math.min(height * (width < height ? 0.6 : 0.42), ...captions.map(caption => caption.offsetTop - 8));   // выше этой линии можно ставить подписи счетов
    camera.aspect = width / height;
    camera.fov = 2 * Math.atan(Math.tan(17.5 * Math.PI / 180) * clamp(1.25 / camera.aspect, 1, 2)) * 180 / Math.PI;
    camera.updateProjectionMatrix();
    sharpen(quality);
    plan();
    const style = getComputedStyle(document.documentElement);
    shared.day = new THREE.Color(style.getPropertyValue("--bg").trim());
    shared.dark = document.documentElement.dataset.theme === "dark";
    world.steel.color.set(shared.dark ? "#a3afb5" : "#050607");   // в тёмной теме чёрные буквы сливались с фоном
    world.floor.material.color.set(shared.dark ? "#1a2024" : "#c9d1d6");
    world.sun.shadow.needsUpdate = true;
  }
  // Если компьютер не успевает, рисуем мельче: плавность важнее
  const LEVELS3 = [1.75, 1.25, 1, 0.75, 0.55];
  let quality = 0, slow = 0, lastTime = 0, crawl = 0;
  function sharpen(level) {
    quality = level;
    const ratio = Math.min(devicePixelRatio || 1, LEVELS3[level]);
    renderer.setPixelRatio(ratio); renderer.setSize(size.width, size.height, false);
    lens.size(Math.round(size.width * ratio), Math.round(size.height * ratio));
    world.sparks.material.uniforms.uPixel.value = size.height * ratio / Math.tan(camera.fov * Math.PI / 360) / 2 * 1.6;
  }
  function watch(time) {
    const passed = time - lastTime;
    lastTime = time;
    if (filming || passed > 0.5 || passed <= 0) return;
    crawl = quality === LEVELS3.length - 1 && passed > 0.06 ? crawl + 1 : Math.max(0, crawl - 1);
    if (crawl > 40) scene.tooSlow = true;   // даже мелкая картинка дёргается: главная переключится на плоскую
    slow = lerp(slow, passed > 0.03 ? 1 : 0, 0.03);
    if (slow > 0.6 && quality < LEVELS3.length - 1) { slow = 0; sharpen(quality + 1); }
  }
  const spot = new THREE.Vector3(), look = new THREE.Vector3(), flat = new THREE.Vector3();
  function follow(p) {
    let i = 0;
    while (i < route.length - 2 && p > route[i + 1][0]) i += 1;
    const before = route[Math.max(0, i - 1)], a = route[i], b = route[i + 1], after = route[Math.min(route.length - 1, i + 2)], t = part(p, a[0], b[0]), long = b[0] - a[0];
    // Кривая Эрмита с учётом времени: камера не дёргается на стыках
    for (const [to, n] of [[spot, 1], [look, 2]]) for (const [axis, k] of [["x", 0], ["y", 1], ["z", 2]]) {
      const slope = (l, m, r) => { const u = (m[n][k] - l[n][k]) / Math.max(1e-6, m[0] - l[0]), v = (r[n][k] - m[n][k]) / Math.max(1e-6, r[0] - m[0]); return u * v <= 0 ? 0 : 2 * u * v / (u + v); };
      const m0 = i ? slope(before, a, b) : 0, m1 = i + 2 < route.length ? slope(a, b, after) : 0;
      to[axis] = (2 * t ** 3 - 3 * t * t + 1) * a[n][k] + (t ** 3 - 2 * t * t + t) * long * m0 + (3 * t * t - 2 * t ** 3) * b[n][k] + (t ** 3 - t * t) * long * m1;
    }
  }
  const between = (p, a, b, fade = 0.018) => Math.min(part(p, a - fade, a), 1 - part(p, b, b + fade));
  const reveal = (node, value) => { node.style.opacity = value; node.style.visibility = value > 0.01 ? "visible" : "hidden"; };
  let shownDay = 0;
  const numbers = state.transactions.map(row => world.dayOf(row.timestamp));
  function tick(today) {
    if (today === shownDay) return;
    shownDay = today;
    count.textContent = String(today).padStart(digits, "0");
    date.textContent = day(new Date(world.first.getTime() + (today - 1) * DAY_MS).toISOString());
    let all = 0, hot = 0;
    state.transactions.forEach((row, n) => { if (numbers[n] <= today) { all += 1; if (row.risk_score >= 70) hot += 1; } });
    seen.textContent = number(all); found.textContent = number(hot);
    marks.forEach(m => m.node.classList.toggle("on", today >= m.day));
  }
  function draw(p, time) {
    watch(time);
    follow(p);
    mouse.x = lerp(mouse.x, mouse.dx, 0.05); mouse.y = lerp(mouse.y, mouse.dy, 0.05);
    const free = 1 - between(p, TIME.gate - 0.07, TIME.gate + 0.03, 0.03), sway = p < 0.1 ? 3.2 : 1.4;
    camera.position.copy(spot); camera.position.x += (mouse.x * sway + Math.sin(time * 0.25) * 0.5) * free; camera.position.y += (-mouse.y * sway * 0.5 + Math.sin(time * 0.33) * 0.25) * free;
    if (entering) { const t = ease(clamp((performance.now() - entering.at) / 600)); flat.copy(world.levels[entering.i].position).add(world.tower.position); camera.position.lerp(flat, t * 0.86); look.lerp(flat, t); lens.final.uniforms.uDark.value = part(t, 0.55, 1); }
    camera.lookAt(look);
    const night = camera.position.z < -4 ? 1 : 0, gloom = 1 - part(camera.position.z, -3, 16), over = between(p, TIME.days[0], TIME.days[1], 0.05);
    world.outside.visible = !night; world.inside.visible = !!night;
    if (shared.day) shared.uHaze.value.copy(shared.day);
    if (night) shared.uHaze.value.set(NIGHT);
    renderer.setClearColor(shared.uHaze.value);
    shared.uNight.value = night; shared.uTime.value = time;
    shared.uDense.value = night ? lerp(0.0125, 0.0026, Math.max(over, part(p, TIME.days[1], TIME.tower))) : shared.dark ? 0.0022 : 0.0011;
    world.scene.environmentIntensity = night ? 0.62 : (shared.dark ? 0.4 : 0.62) * lerp(1, 0.02, gloom);
    world.sun.intensity = night ? 1.3 : (shared.dark ? 1.5 : 3.1) * lerp(1, 0.02, gloom); world.sun.shadow.intensity = night ? 0 : 1;
    world.flows.forEach(({ map, glow, material }, i) => { map.offset.x = -time * 0.16; glow.offset.x = -time * 0.42; material.emissiveIntensity = night ? 0.8 : lerp(0.3, 0.6, gloom); void i; });
    shared.uHead.value = p > TIME.days[0] - 0.03 ? -1e4 : camera.position.z - lerp(64, 96, part(p, TIME.gate, TIME.story + 0.05));

    const place = part(p, TIME.days[0], TIME.days[1] - 0.01), today = Math.round(1 + place * (world.total - 1));
    world.grow(p < TIME.days[0] - 0.035 ? world.total : p < TIME.days[0] ? lerp(world.total, 1, ease(part(p, TIME.days[0] - 0.035, TIME.days[0]))) : 1 + place * (world.total - 1));
    shared.uDay.value = 1 + place * (world.total - 1) + (place >= 1 ? 1 : 0); shared.uArcs.value = over > 0 ? over : 0;
    bar.style.width = place * 100 + "%";
    tick(today); rail.style.opacity = part(p, 0.12, 0.2); rail.inert = p < 0.12;

    const here = part(p, TIME.tower, 0.97);
    world.levels.forEach((level, i) => {
      const lit = i === chosen && here > 0.2 ? 1 : 0, now = level.userData.lit = lerp(level.userData.lit || 0, lit, 0.16);
      level.material.emissiveIntensity = now * 0.95; level.scale.setScalar(1); level.scale.x = level.scale.z = 1 + now * 0.16;
    });
    const f = lens.final.uniforms;
    f.uTime.value = time; f.uNight.value = night; f.uGlowing.value = night ? 0.85 : shared.dark ? 0.5 : 0.12; f.uBlur.value = night ? lerp(0.85, 0.35, here) : 0.55 * (1 - gloom); f.uFocus.value = night ? 0.47 : 0.45;
    if (!entering) f.uDark.value = between(p, TIME.gate - 0.004, TIME.gate + 0.006, 0.012);
    lens.render(world.scene, camera);

    const leave = part(p, 0.03, 0.09);
    reveal(hero, 1 - leave); hero.style.transform = `translateY(${-leave * 60}px)`;
    views.forEach((view, i) => {
      const end = TIME.days[0] - 0.05, from = lerp(TIME.story, end, i / views.length), to = lerp(TIME.story, end, (i + 1) / views.length), show = between(p, from + 0.012, to - 0.016, 0.014);
      reveal(captions[i], show); captions[i].style.transform = `translateY(${(1 - show) * 24}px)`;
    });
    reveal(days, between(p, TIME.days[0], TIME.days[1] + 0.005)); reveal(lobby, part(p, TIME.tower + 0.02, TIME.tower + 0.05)); lobby.inert = p < TIME.tower + 0.03; hero.inert = leave > 0.8;
    stage.classList.toggle("night", !!night || gloom > 0.7);
    stage.classList.toggle("in-tower", here > 0.5);
    document.documentElement.classList.toggle("under-night", !!night && box.getBoundingClientRect().bottom > 70);
    const now = STOPS.findLastIndex(([, at]) => p >= at - 0.1);
    [...rail.children].forEach((b, i) => { if (i === now) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current"); });
    tagsNow(night && p < TIME.days[0] - 0.02);
  }
  const taken = [];
  function tagsNow(on) {
    taken.length = 0;
    world.labels.forEach((label, i) => {
      const tag = tags[i];
      flat.copy(label.spot).project(camera);
      const far = camera.position.distanceTo(label.spot), x = (flat.x * 0.5 + 0.5) * size.width, y = (-flat.y * 0.5 + 0.5) * size.height;
      let show = on && flat.z < 1 && label.spot.z > shared.uHead.value + 2 ? part(far, 14, 22) * (1 - part(far, 84, 100)) : 0;
      if (tall ? y > size.text || x < 50 || x > size.width - 50 : ((x < Math.max(32, (size.width - 1220) / 2) + 470 && y > size.text) || x > size.width - 190)) show = 0;   // место занято текстом
      if (show > 0.02) {   // подписи не накладываются друг на друга и на текст дела
        const w = 118, tallness = 44;
        if (taken.some(t => Math.abs(t.x - x) < w && Math.abs(t.y - y) < tallness)) show = 0; else taken.push({ x, y });
      }
      tag.style.opacity = show; tag.style.visibility = show > 0.02 ? "visible" : "hidden";
      if (show > 0.02) tag.style.transform = `translate(${x}px, ${y}px) translate(-50%, -100%)`;
    });
  }
  // Этажи: наведение и нажатие на саму башню
  function floorAt(event) {
    const place = canvas.getBoundingClientRect();
    ray.setFromCamera(new THREE.Vector2((event.clientX - place.left) / place.width * 2 - 1, 1 - (event.clientY - place.top) / place.height * 2), camera);
    const hit = ray.intersectObjects(world.levels)[0];
    return hit ? hit.object.userData.case : -1;
  }
  stage.addEventListener("pointermove", event => {
    mouse.dx = event.clientX / innerWidth * 2 - 1; mouse.dy = event.clientY / innerHeight * 2 - 1;
    if (!stage.classList.contains("in-tower") || event.target !== canvas) return;
    const i = floorAt(event);
    canvas.style.cursor = i >= 0 ? "pointer" : "";
    if (i >= 0 && i !== chosen) pick(i);
  });
  canvas.addEventListener("click", event => { if (stage.classList.contains("in-tower")) { const i = floorAt(event); if (i >= 0) enter(i); } });
  function dispose() {
    document.documentElement.classList.remove("under-night");
    world.scene.traverse(node => { if (node.geometry) node.geometry.dispose(); if (node.material) node.material.dispose(); });
    lens.dispose(); renderer.dispose(); renderer.forceContextLoss();
  }
  const scene = { box, stage, measure, draw, dispose, pace: scroll => along(scroll, 0, 1) };
  return scene;
}
function localStorageGet(name) { try { return localStorage.getItem(name); } catch (error) { return null; } }
