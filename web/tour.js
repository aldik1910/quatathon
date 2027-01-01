// Показ за минуту: проводит по одному делу из открытого файла, от находки до решения. Сам ничего не меняет и не отправляет.
"use strict";

let tour = null;   // { steps, now, box, back }

function tourSteps() {
  const item = state.cases.find(c => c.kind === "Разделили и собрали") || state.cases.find(c => c.tx_ids.length > 1) || state.cases[0];
  const key = "cases/" + encodeURIComponent(item.key), many = item.tx_ids.length > 1;
  const row = item.tx_ids.map(id => state.byId.get(id)).sort((a, b) => b.risk_score - a.risk_score)[0];
  return [
    { page: key, target: ".list [aria-current]", title: "Система нашла подозрительное",
      text: `Проверено ${plural(state.transactions.length, "перевод", "перевода", "переводов")}. Подозрительные собраны в ${plural(state.cases.length, "дело", "дела", "дел")}, сверху самый высокий риск. Откроем одно: «${item.kind}».` },
    { page: key, target: ".detail .head", title: "Что случилось", text: `${KINDS[item.kind] || item.story} Риск ${item.risk} из 100: чем он выше, тем раньше стоит проверить.` },
    many ? { page: key, target: ".detail .graph", title: "Куда ушли деньги", text: "Карточки это счета, стрелки это переводы. Монета идёт по порядку времени, от первого перевода к последнему.",
      ready: node => { const play = node.querySelector(".player .btn"); if (play && !calmMotion.matches) play.click(); } } : null,
    { page: "risks", target: ".side", title: "Почему такая оценка", text: `Это операция ${row.transaction_id} из того же дела. У каждой оценки есть причины простыми словами, их считают правила, а не ИИ.`,
      before: () => { query = { ...query, view: "tx", text: "", sort: "risk_score", down: true, picked: row.transaction_id, shown: PAGE_SIZE, levels: [...new Set([...query.levels, row.risk_level])] }; } },
    { page: key, target: ".detail .actions", title: "Объяснение и отчёт", text: "ИИ коротко перескажет, что было на счёте. Отчёт скачивается в PDF: оценка, граф, операции и ваш вывод." },
    { page: key, target: ".detail .decision", title: "Решает человек", text: "Система только подсказывает, что проверить первым. Вывод делаете вы: подозрительно, всё в порядке или нужны документы." },
  ].filter(Boolean);
}
function startTour() {
  endTour();
  const box = h("section", { class: "tour", role: "dialog", "aria-label": "Показ за минуту" });
  document.body.append(box);
  tour = { steps: tourSteps(), now: 0, box };
  tourStep(0);
}
function endTour() {
  document.querySelectorAll(".tour-target").forEach(node => node.classList.remove("tour-target"));
  if (tour) tour.box.remove();
  tour = null;
}
async function tourStep(index) {
  const mine = tour, step = mine.steps[index], last = index === mine.steps.length - 1;
  mine.now = index;
  const next = h("button", { type: "button", class: "btn small", onclick: () => (last ? endTour() : tourStep(index + 1)) }, last ? "Закончить" : "Дальше");
  mine.box.replaceChildren(h("div", { "aria-live": "polite" }, h("p", { class: "small-text mute" }, `Шаг ${index + 1} из ${mine.steps.length}`), h("h2", {}, step.title), h("p", {}, step.text)),
    h("div", { class: "row" }, next, index ? h("button", { type: "button", class: "btn small quiet", onclick: () => tourStep(index - 1) }, "Назад") : null,
      last ? null : h("button", { type: "button", class: "linkish", onclick: endTour }, "Закрыть показ")));
  next.focus({ preventScroll: true });
  if (step.before) step.before();
  if (location.hash === "#" + step.page) { if (step.before) show(); } else location.hash = step.page;
  document.querySelectorAll(".tour-target").forEach(node => node.classList.remove("tour-target"));
  // Страница и граф появляются не сразу: ждём нужное место, но не дольше пяти секунд
  const until = performance.now() + 5000;
  let node = null;
  while (tour === mine && mine.now === index && performance.now() < until) {
    await new Promise(done => setTimeout(done, 60));
    node = decodeURIComponent(location.hash) === decodeURIComponent("#" + step.page) ? main.querySelector(step.target) : null;
    if (node && node.offsetHeight && !main.querySelector(".detail .drawing")) break;   // граф выше уже нарисован, место не сдвинется
  }
  if (!node || tour !== mine || mine.now !== index) return;
  node.classList.add("tour-target");
  const free = innerHeight - (innerWidth <= 860 ? mine.box.offsetHeight + 30 : 0), place = node.getBoundingClientRect();
  const way = place.top - Math.max(84, (free - place.height) / 2);   // далеко не едем, а сразу переходим
  scrollBy({ top: way, behavior: calmMotion.matches || Math.abs(way) > innerHeight * 2 ? "auto" : "smooth" });
  if (step.ready) step.ready(node);
}
addEventListener("keydown", event => { if (event.key === "Escape" && tour) endTour(); });
