// Робот-мошенник: сервер придумывает 500 схем, а страница показывает бой по раундам, слабое место правил и цену правки.
"use strict";

const ROBOT_ROUND = 50, ROBOT_STEP = 750;   // схем в раунде и пауза между раундами, мс
const ROBOT_SCORE = [["caught", "Поймали"], ["partial", "Заметили часть"], ["slipped", "Пропустили"]];

// Итог есть всегда: как падала доля пойманных и чем кончился бой
function robotSummary(data) {
  const count = (list, name) => list.filter(one => one === name).length, { verdicts } = data, missed = count(verdicts, "slipped"), part = count(verdicts, "partial");
  const first = count(verdicts.slice(0, ROBOT_ROUND), "caught"), last = count(verdicts.slice(-ROBOT_ROUND), "caught");
  return h("section", { class: "card stack robot-summary" }, h("p", { class: "mute" }, "Итог боя"),
    h("h2", {}, last < first ? `Робот учится: в первом раунде поймали ${first} из ${ROBOT_ROUND}, в последнем ${last}` : `Робот не стал сильнее: в первом раунде поймали ${first} из ${ROBOT_ROUND}, в последнем ${last}`),
    h("p", {}, missed ? `Совсем незаметно прошли ${missed} из ${verdicts.length} схем. Ещё ${part} правила заметили только частично.` : `Совсем незаметно не прошла ни одна схема. Но ${part} из ${verdicts.length} правила заметили только частично.`));
}
function robotWeak(data) {
  const { weak, best, verdicts } = data, missed = verdicts.filter(name => name === "slipped").length;
  if (!weak) {
    const red = best.moves.filter(move => move.risk >= 70).length, middle = best.moves.filter(move => move.risk >= 40 && move.risk < 70).length;
    return h("section", { class: "card stack" }, h("p", { class: "mute" }, "Лучшая попытка робота"), h("h2", {}, `План «${DUEL_PLANS[best.plan].name}»`), h("p", {}, DUEL_PLANS[best.plan].about),
      h("p", {}, `Переводов в схеме: ${best.moves.length}. Высокий риск получили ${red}, средний ${middle}. Робот провёл бы ${money(best.arrived)}, но аналитик увидел бы предупреждение.`));
  }
  const spread = weak.plan === "spread";
  return h("section", { class: "card stack" }, h("p", { class: "mute" }, "Слабое место"),
    h("h2", {}, spread ? "Деньги напрямую раздают многим людям" : `План «${DUEL_PLANS[weak.plan].name}»`),
    h("p", {}, spread ? `Чаще всего робот делит сумму примерно на ${plural(weak.people, "человека", "человека", "человек")}.` : DUEL_PLANS[weak.plan].about,
      spread && weak.covered > weak.count / 2 ? " Раньше эти люди уже платили в магазинах, поэтому их счета похожи на обычные." : ""),
    h("p", {}, `Так прошло ${weak.count} из ${missed} пропущенных схем. Самая большая сумма, которую робот провёл: ${money(best.arrived)}.`));
}
function robotAdvice(data) {
  const { advice, strict, now, honest } = data;
  if (!data.weak) return null;
  const missed = data.verdicts.filter(name => name === "slipped").length;
  const line = (name, caught, wrong, mark) => h("tr", { class: mark }, h("th", { scope: "row" }, name), h("td", { class: "num" }, `${caught} из ${missed}`), h("td", { class: "num" }, number(wrong)));
  const table = h("table", { class: "robot-price" }, h("thead", {}, h("tr", {}, h("th", {}, "Правило"), h("th", { class: "num" }, "Поймали бы"), h("th", { class: "num" }, "Ложных тревог"))),
    h("tbody", {}, line("Сейчас", 0, now), advice ? line("С этой правкой", advice.caught, now + advice.false, "now") : null, strict ? line(advice ? "Ещё строже" : "Строгое правило", strict.caught, now + strict.false) : null));
  const warning = !strict ? null : !advice ? h("p", {}, strict.quick ? "Строгое правило не советуем: оно начнёт подозревать зарплату." : "Строгое правило не советуем: оно начнёт подозревать больше честных людей.")
    : h("p", {}, strict.quick ? "Строже делать не советуем: правило начнёт подозревать зарплату." : "Строже делать не советуем: правило начнёт подозревать больше честных людей.");
  if (!advice) return h("section", { class: "card stack" }, h("p", { class: "mute" }, "Что можно изменить"), h("h2", {}, "Дешёвой правки нет"),
    h("p", {}, "Мы перебрали варианты правила «Раздача». Без лишних ложных тревог ни один не ловит и половины этих схем."), strict ? table : h("p", {}, "Здесь нужно новое правило."), warning);
  return h("section", { class: "card stack" }, h("p", { class: "mute" }, "Что можно изменить"),
    h("h2", {}, `Замечать раздачу от ${advice.people} новых людей за ${plural(advice.hours / 24, "день", "дня", "дней")}`),
    h("p", {}, `Каждая сумма должна быть хотя бы в ${String(advice.ratio).replace(".", ",")} раза выше обычной для счёта.`), table, warning,
    h("h3", {}, "Почему не включили сразу"),
    h("p", {}, `Ложные тревоги мы посчитали на ${number(honest)} честных переводах, которые придумали сами. В настоящем банке их может быть больше, поэтому сначала правку проверяют на его данных. Решает человек, а оценки на сайте не меняются.`),
    advice.in_file ? h("p", { class: "small-text mute" }, `В открытом файле красных операций стало бы больше на ${number(advice.in_file)}.`) : null);
}

function robotPage() {
  const score = h("dl", { class: "robot-score" }), field = h("div", { class: "robot-field", role: "img", "aria-label": "Каждый квадрат это одна схема робота" }), result = h("div", { "aria-live": "polite" });
  const values = ROBOT_SCORE.map(([name, title]) => { const value = h("dd", {}, "0"); score.append(h("div", { class: name }, h("dt", {}, title), value)); return value; });
  const count = list => ROBOT_SCORE.forEach(([name], i) => { values[i].textContent = String(list.filter(one => one === name).length); });
  const totals = [], columns = Array.from({ length: 10 }, (_, i) => { const dots = h("div", {}, Array.from({ length: ROBOT_ROUND }, () => h("i", {}))); const caught = h("b", {}, "\u00a0"); field.append(h("div", { class: "robot-round" }, dots, h("span", {}, `Раунд ${i + 1}`), caught)); totals.push(caught); return dots; });
  // В раунде пропущенные схемы внизу, пойманные сверху: видно, как робот учится
  const order = { caught: 0, partial: 1, slipped: 2 };
  const paint = (round, verdicts) => verdicts.slice(round * ROBOT_ROUND, (round + 1) * ROBOT_ROUND).sort((a, b) => order[a] - order[b]).forEach((name, i) => { columns[round].children[i].className = name; });
  const total = (round, verdicts) => { totals[round].textContent = `${verdicts.slice(round * ROBOT_ROUND, (round + 1) * ROBOT_ROUND).filter(name => name === "caught").length} из ${ROBOT_ROUND}`; };

  const launch = h("button", { type: "button", class: "btn robot-go", onclick: async () => {
    const mine = drawing;
    launch.disabled = true; launch.textContent = "Робот придумывает схемы…";
    result.replaceChildren(); count([]); columns.forEach(dots => [...dots.children].forEach(dot => { dot.className = ""; })); totals.forEach(caught => { caught.textContent = "\u00a0"; });
    try {
      const data = await duelPost("robot", { file: state.file, seed: Math.floor(Math.random() * 1e6) });
      for (let round = 0; round < columns.length; round++) {
        if (mine !== drawing) return;
        launch.textContent = `Раунд ${round + 1} из ${columns.length}`;
        paint(round, data.verdicts); total(round, data.verdicts); count(data.verdicts.slice(0, (round + 1) * ROBOT_ROUND));
        if (!calmMotion.matches) await new Promise(done => setTimeout(done, ROBOT_STEP));
      }
      if (mine !== drawing) return;
      result.replaceChildren(h("div", { class: "robot-result" }, robotSummary(data), robotWeak(data), robotAdvice(data)));
      const best = h("details", { class: "glossary more" }, h("summary", {}, "Самая удачная схема робота")), inside = h("div", { class: "stack" });
      best.append(inside);
      best.addEventListener("toggle", () => { if (best.open && !inside.firstChild) inside.append(...duelDetails(data.best)); });   // граф рисуем, когда его видно
      result.append(best);
      result.scrollIntoView({ behavior: calmMotion.matches ? "auto" : "smooth", block: "nearest" });
    } catch (error) { if (mine === drawing) result.replaceChildren(h("p", { class: "note-line bad", role: "alert" }, error.message)); }
    launch.disabled = false; launch.textContent = "Ещё один бой";
  } }, "Начать бой");

  return h("section", { class: "page robot" }, h("div", { class: "wrap" },
    pageHead("Робот-мошенник", h("div", {}, duelModes("robot"), h("p", { class: "lead" }, "Робот сам придумывает 500 схем и пробует провести от 500\u00a0000\u00a0₸ мимо правил сайта. Удачные схемы он запоминает и улучшает. Так видно, где правила слабее всего."), launch), score),
    field, h("p", { class: "small-text mute robot-note" }, "Квадрат это одна схема, столбик это раунд, под ним написано, сколько поймали. Поймали: высокий риск у половины переводов или больше. Пропустили: высокого риска нет ни у одного, а средний меньше чем у половины."), result));
}
