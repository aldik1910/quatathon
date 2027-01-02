// Казахская версия. Сайт и сервер говорят по-русски, а эта программа меняет готовые фразы на перевод из kk.txt.
// Поэтому правила, названия схем и сохранённые выводы у двух языков общие. Тот же словарь читает trace_lite/lang.py для PDF.
"use strict";
(function () {
  const root = document.documentElement, asked = new URLSearchParams(location.search).get("lang");
  let lang = asked === "kk" || asked === "ru" ? asked : null;
  try { if (lang) localStorage.setItem("outflow-lang", lang); else lang = localStorage.getItem("outflow-lang"); } catch (error) { /* память браузера закрыта */ }
  lang = lang === "kk" ? "kk" : "ru";
  root.lang = lang;
  window.siteLang = lang;
  window.tr = text => text;
  window.langReady = Promise.resolve();

  addEventListener("DOMContentLoaded", () => document.querySelectorAll("#lang button").forEach(button => {
    button.setAttribute("aria-pressed", String(button.lang === lang));
    button.addEventListener("click", () => {
      if (button.lang === lang) return;
      try { localStorage.setItem("outflow-lang", button.lang); } catch (error) { /* хватит адреса */ }
      const address = new URL(location.href);
      address.searchParams.set("lang", button.lang);   // ссылку с языком можно отправить другому человеку
      location.href = address.href;
    });
  }));
  if (lang !== "kk") return;

  const exact = new Map(), patterns = [], ready = new Map(), kazakh = new Set();
  const RUSSIAN = /[а-яё]/i, NEW_SENTENCE = /[.!?] (?=[А-ЯЁ])/, MAX_READY = 6000;
  const escape = text => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/ /g, "[ \u00a0]");   // перед ₸ стоит неразрывный пробел
  function learn(dictionary) {
    for (const line of dictionary.split(/\r?\n/)) {
      const at = line.indexOf(" => ");
      if (at < 0 || line.startsWith("#")) continue;
      const from = line.slice(0, at), to = line.slice(at + 4).replace(/ ₸/g, "\u00a0₸");
      if (!/\{n?\}/.test(from)) { exact.set(from, to); continue; }
      const parts = from.split(/(\{n?\}|\([^()|]+(?:\|[^()|]+)+\))/);
      const source = parts.map(part => part === "{}" ? "(.+?)" : part === "{n}" ? "(\\d[\\d\\s.,–]*)" : /^\(.*\|.*\)$/.test(part) ? "(?:" + part.slice(1, -1).split("|").map(escape).join("|") + ")" : escape(part)).join("");
      patterns.push({ size: from.replace(/\{n?\}/g, "").length, rule: new RegExp(`^${source}$`), to, first: from.startsWith("{}. "), last: from.endsWith(": {}") });
    }
    patterns.sort((a, b) => b.size - a.size);   // сначала самые точные фразы
  }
  // strict: всё внутри фразы тоже должно перевестись. Имена и города из чужого файла оставляем как есть только со второй попытки
  function byPattern(text, strict, depth) {
    for (const { rule, to, first, last } of patterns) {
      const found = rule.exec(text);
      if (!found) continue;
      // Несколько предложений подряд бывают только перед добавкой «{}. Других операций нет» и после слов «Что спросить: {}»
      const inside = found.slice(1).map((part, i) => NEW_SENTENCE.test(part) && !(first && i === 0 || last && i === found.length - 2) ? null : find(part, strict, depth + 1));
      if (inside.every(part => part !== null)) return to.replace(/\{(\d)\}/g, (_, i) => inside[i]);
    }
    return null;
  }
  function find(text, strict, depth = 0) {
    if (!RUSSIAN.test(text)) return text;
    const plain = text.replace(/\u00a0/g, " ");
    if (exact.has(plain)) return exact.get(plain);
    if (depth > 6) return strict ? null : text;
    const whole = byPattern(text, true, depth);
    if (whole !== null) return whole;
    for (const [split, join] of [[/(?<=[.!?]) (?=[А-ЯЁA-Z0-9«])/, " "], ["; ", "; "], [" → ", " → "], [", ", ", "]]) {
      const parts = text.split(split);
      if (parts.length < 2) continue;
      const ours = parts.map(part => find(part, true, depth + 1));
      if (ours.every(part => part !== null)) return ours.join(join);
    }
    if (text.endsWith(".")) {   // причина оценки внутри рассказа стоит с точкой
      const ours = find(text.slice(0, -1), true, depth + 1);
      if (ours !== null) return ours + ".";
    }
    if (strict) return null;
    return byPattern(text, false, depth) ?? text;
  }
  function translate(value) {
    const text = String(value), body = text.trim();
    if (!body || !RUSSIAN.test(body) || kazakh.has(body)) return text;
    if (!ready.has(body)) {
      if (ready.size > MAX_READY) { ready.clear(); kazakh.clear(); }
      const ours = find(body, false);
      ready.set(body, ours); kazakh.add(ours);
    }
    const start = text.indexOf(body);
    return text.slice(0, start) + ready.get(body) + text.slice(start + body.length);
  }

  const NAMES = ["aria-label", "aria-valuetext", "title", "placeholder", "content"];
  const setText = node => { const ours = translate(node.nodeValue); if (ours !== node.nodeValue) node.nodeValue = ours; };
  function setNames(element) {
    for (const name of NAMES) {
      const value = element.getAttribute(name), ours = value && translate(value);
      if (value && ours !== value) element.setAttribute(name, ours);
    }
  }
  function sweep(node) {
    if (node.nodeType === Node.TEXT_NODE) { if (!/^(SCRIPT|STYLE|TEXTAREA)$/.test(node.parentNode?.nodeName || "")) setText(node); return; }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    setNames(node);
    node.childNodes.forEach(sweep);
  }
  // Меняем фразы до того, как браузер их нарисует, поэтому русский текст не мигает
  const watcher = new MutationObserver(changes => changes.forEach(change => {
    if (change.type === "childList") change.addedNodes.forEach(sweep);
    else if (change.type === "attributes") setNames(change.target);
    else sweep(change.target);
  }));
  const pen = CanvasRenderingContext2D.prototype;
  for (const name of ["fillText", "strokeText", "measureText"]) {
    const draw = pen[name];
    pen[name] = function (text, ...rest) { return draw.call(this, translate(text), ...rest); };
  }

  root.classList.add("translating");
  const loaded = new Promise(done => (document.readyState === "loading" ? addEventListener("DOMContentLoaded", done) : done()));
  const read = name => fetch(name).then(answer => { if (!answer.ok) throw new Error(answer.status); return answer.text(); });
  window.langReady = Promise.all([read("kk.txt"), read("kk-robot.txt"), loaded]).then(([dictionary, robot]) => {
    learn(dictionary + "\n" + robot);
    window.tr = translate;
    sweep(root);
    watcher.observe(root, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: NAMES });
  }).catch(() => { root.lang = "ru"; }).finally(() => root.classList.remove("translating"));   // без словаря сайт работает на русском
})();
