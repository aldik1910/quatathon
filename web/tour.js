// Показ за минуту: проводит по одному делу из открытого файла, от находки до решения. Сам ничего не меняет и не отправляет.
// Гид: показывает новому человеку сам сайт, куда нажимать и в каком порядке. Открывается при первом заходе и кнопкой «Гид».
"use strict";

let tour = null;   // { steps, now, box, light }, light есть только у гида

function tourSteps() {
  const item = state.cases.find(c => c.kind === "Разделили и собрали") || state.cases.find(c => c.tx_ids.length > 1) || state.cases[0];
  const key = "cases/" + encodeURIComponent(item.key), many = item.tx_ids.length > 1;
  const row = item.tx_ids.map(id => state.byId.get(id)).sort((a, b) => b.risk_score - a.risk_score)[0];
  return [
    { page: key, target: ".list [aria-current]", title: "Система нашла подозрительное",
      text: `Проверено ${plural(state.transactions.length, "перевод", "перевода", "переводов")}. Подозрительные собраны в ${plural(state.cases.length, "дело", "дела", "дел")}, сверху самый высокий риск. Откроем одно: «${item.kind}».` },
    { page: key, target: ".detail .strip", title: "Что случилось", text: `${KINDS[item.kind] || item.story} Риск ${item.risk} из 100: чем он выше, тем раньше стоит проверить.` },
    many ? { page: key, target: ".detail .graph", title: "Куда ушли деньги", text: "Карточки это счета, стрелки это переводы. Монета идёт по порядку времени, от первого перевода к последнему.",
      ready: node => { const play = node.querySelector(".player .btn"); if (play && !calmMotion.matches) play.click(); } } : null,
    { page: "risks", target: ".side", title: "Почему такая оценка", text: `Это операция ${row.transaction_id} из того же дела. У каждой оценки есть причины простыми словами, их считают правила, а не ИИ.`,
      before: () => { query = { ...query, view: "tx", text: "", sort: "risk_score", down: true, picked: row.transaction_id, shown: PAGE_SIZE, levels: [...new Set([...query.levels, row.risk_level])] }; } },
    { page: key, target: ".detail .actions", title: "Объяснение и отчёт", text: "ИИ коротко перескажет, что было на счёте. Отчёт скачивается в PDF: оценка, граф, операции и ваш вывод." },
    { page: key, target: ".detail .decision", title: "Решает человек", text: "Система только подсказывает, что проверить первым. Вывод делаете вы: подозрительно, всё в порядке или нужны документы." },
  ].filter(Boolean);
}
function startTour() { openTour("Показ за минуту", tourSteps()); }
function openTour(name, steps, now = 0, light = null) {
  endTour();
  hideTip();
  const box = h("section", { class: "tour", role: "dialog", "aria-label": name });
  document.body.append(...[light, box].filter(Boolean));
  tour = { steps, now, box, light };
  tourStep(now);
}

/* Гид */
const guideButton = document.getElementById("guide");
const firstVisit = () => { try { return !localStorage.getItem("outflow-guide"); } catch (error) { return false; } };
// item это дело, которое человек открыл сам. Пока не открыл, показываем такое, где виден путь денег
function guideSteps(item = state.cases.find(c => c.tx_ids.length > 1) || state.cases[0]) {
  const key = item && "cases/" + encodeURIComponent(item.key);
  return [
    { target: "[data-upload]", outside: true, title: "Сначала выберите файл",
      text: ownFile ? "Ваш файл уже открыт. Другой можно загрузить этой кнопкой." : "Нажмите «Загрузить CSV» и выберите таблицу с переводами. Нет своего файла? Жмите «Дальше»: пример уже открыт." },
    item ? { page: "cases", target: ".queue .list", title: "Посмотрите опасные дела", text: "Подозрительные переводы собраны в дела. Число слева это риск от 0 до 100, самые опасные сверху. Нажмите на любое дело." }
      : { page: "risks", target: ".ops", title: "Посмотрите операции", text: "Опасных дел в этом файле нет. Здесь все операции, у каждой есть риск от 0 до 100 и причина." },
    !item ? null : item.tx_ids.length > 1 ? { page: key, target: ".detail .graph", title: "Проследите путь денег", text: "Карточки это счета, стрелки это переводы. Например: Аню обманули, она отправила деньги Борису, он сразу переслал их Вике, а она Гене. Так мошенник запутывает следы. Идите по стрелкам и увидите, куда ушли деньги." }
      : { page: key, target: ".detail .strip", title: "Прочитайте, что случилось", text: "В этом деле один перевод. Здесь написано, почему он выглядит подозрительно." },
    item ? { page: key, target: ".detail .decision", above: true, title: "Сделайте вывод", text: "Решаете вы, а не система. Выберите вывод, и он попадёт в отчёт PDF." } : null,
    { page: "ai", target: ".ask-box", title: "Спросите ИИ", text: "Напишите вопрос обычными словами или нажмите на готовый пример. Ответ программа найдёт в открытом файле." },
    { page: "check", target: ".quality", wait: 30000, title: "Проверьте саму систему", text: "Здесь видно, сколько подозрительных операций система находит и как часто ошибается." },
  ].filter(Boolean);
}
function startGuide(now = 0) {
  const light = h("div", { class: "tour-light", hidden: true });
  openTour("Гид", guideSteps(), now, light);
  // Светлое окошко едет за нужным местом, даже если страницу прокрутили
  (function follow() {
    if (!light.isConnected) return;
    const node = tour.node, place = node && node.isConnected && node.getBoundingClientRect();
    light.hidden = !(place && place.height);
    if (!light.hidden) Object.assign(light.style, { left: place.left - 6 + "px", top: place.top - 6 + "px", width: place.width + 12 + "px", height: place.height + 12 + "px" });
    // Вывод по делу держится у нижнего края, поэтому подсказку поднимаем над ним
    tour.box.style.bottom = !light.hidden && tour.steps[tour.now].above && innerWidth > 860 ? innerHeight - place.top + 20 + "px" : "";
    requestAnimationFrame(follow);
  })();
}
// Облачко со стрелкой: показывает новичку, где кнопка гида
let guideTip = null;
function hideTip() { if (guideTip) guideTip.remove(); guideTip = null; }
// Кнопка вверху: облачко под ней закрыло бы заголовок, поэтому пишем у нижнего края, где искать кнопку
function showTip(text, onclick = hideTip, textBelow = text) {
  hideTip();
  const tip = guideTip = h("button", { type: "button", class: "guide-tip", onclick }, text);
  document.body.append(tip);
  setTimeout(() => { if (guideTip === tip) hideTip(); }, 12000);
  (function follow() {   // меню на главной и в разделах стоит по-разному, поэтому облачко держится за кнопку
    if (!tip.isConnected) return;
    const place = guideButton.getBoundingClientRect(), middle = place.left + place.width / 2, above = place.top > innerHeight / 2;
    tip.classList.toggle("down", !above);
    if (tip.textContent !== (above ? text : textBelow)) tip.textContent = above ? text : textBelow;
    const left = clamp(middle - tip.offsetWidth / 2, 12, document.documentElement.clientWidth - tip.offsetWidth - 12);
    tip.classList.toggle("above", above);
    tip.style.left = left + "px"; tip.style.top = (above ? place.top - tip.offsetHeight - 14 : innerHeight - tip.offsetHeight - 24) + "px";
    tip.style.setProperty("--arrow-x", middle - left + "px");
    requestAnimationFrame(follow);
  })();
}
guideButton.classList.toggle("new", firstVisit());
// Человек нажал на дело, как просит гид: дальше рассказываем про это дело
document.addEventListener("click", event => {
  const link = tour && tour.light && tour.steps[tour.now].page === "cases" && event.target.closest(".queue .case");
  if (!link) return;
  event.preventDefault();
  tour.steps = guideSteps(state.cases.find(c => link.hash === "#cases/" + encodeURIComponent(c.key)));
  tourStep(tour.now + 1);
});
guideButton.addEventListener("click", () => { if (state) { openMenu(false); startGuide(); } });

function endTour() {
  document.querySelectorAll(".tour-target").forEach(node => node.classList.remove("tour-target"));
  if (tour) tour.box.remove();
  if (tour && tour.light) {
    tour.light.remove();
    if (firstVisit()) showTip("Запутаетесь? Гид всегда здесь.", hideTip, "Запутаетесь? Нажмите «Гид» вверху.");
    guideButton.classList.remove("new");
    try { localStorage.setItem("outflow-guide", "seen"); } catch (error) { /* запоминать негде */ }
  }
  tour = null;
}
async function tourStep(index) {
  const mine = tour, step = mine.steps[index], last = index === mine.steps.length - 1;
  mine.now = index; mine.node = null;
  const next = h("button", { type: "button", class: "btn small", onclick: () => (last ? endTour() : tourStep(index + 1)) }, last ? "Закончить" : "Дальше");
  mine.box.replaceChildren(h("div", { "aria-live": "polite" }, h("p", { class: "small-text mute" }, `Шаг ${index + 1} из ${mine.steps.length}`), h("h2", {}, step.title), h("p", {}, step.text)),
    h("div", { class: "row" }, next, index ? h("button", { type: "button", class: "btn small quiet", onclick: () => tourStep(index - 1) }, "Назад") : null,
      last ? null : h("button", { type: "button", class: "linkish", onclick: endTour }, mine.light ? "Пропустить" : "Закрыть показ")));
  next.focus({ preventScroll: true });
  if (step.before) step.before();
  if (!step.page) { /* остаёмся на этой странице */ } else if (location.hash === "#" + step.page) { if (step.before) show(); } else location.hash = step.page;
  document.querySelectorAll(".tour-target").forEach(node => node.classList.remove("tour-target"));
  // Страница и граф появляются не сразу: ждём нужное место, но не дольше пяти секунд (проверка считается дольше)
  const until = performance.now() + (step.wait || 5000);
  let node = null;
  while (tour === mine && mine.now === index && performance.now() < until) {
    await new Promise(done => setTimeout(done, 60));
    node = step.outside ? document.querySelector(step.target) : decodeURIComponent(location.hash) === decodeURIComponent("#" + step.page) ? main.querySelector(step.target) : null;
    if (node && node.offsetHeight && !main.querySelector(".detail .drawing")) break;   // граф выше уже нарисован, место не сдвинется
  }
  if (!node || tour !== mine || mine.now !== index) return;
  if (mine.light) mine.node = node; else node.classList.add("tour-target");
  if (step.outside) return;   // кнопка в меню всегда на виду
  const free = innerHeight - (innerWidth <= 860 ? mine.box.offsetHeight + 30 : 0), place = node.getBoundingClientRect();
  const way = place.top - Math.max(84, (free - place.height) / 2);   // далеко не едем, а сразу переходим
  scrollBy({ top: way, behavior: calmMotion.matches || Math.abs(way) > innerHeight * 2 ? "auto" : "smooth" });
  if (step.ready) step.ready(node);
}
addEventListener("keydown", event => { if (event.key === "Escape" && tour) endTour(); });
