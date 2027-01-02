// Робот-мошенник: сервер придумывает 500 схем, а страница показывает бой по раундам, слабое место правил и цену правки.
"use strict";

const ROBOT_ROUND = 50, ROBOT_STEP = 750;   // схем в раунде и пауза между раундами, мс
const ROBOT_SCORE = [["caught", "Поймали"], ["partial", "Заметили часть"], ["slipped", "Пропустили"]];

function robotWeak(data) {
  const { weak, verdicts } = data, missed = verdicts.filter(name => name === "slipped").length;
  if (!weak) return h("section", { class: "card stack" }, h("h2", {}, "Робот не нашёл лазейку"), h("p", {}, "Ни одна схема не прошла совсем незаметно. Это не значит, что лазеек нет: попробуйте ещё раз, робот придумает другие схемы."));
  const spread = weak.plan === "spread";
  return h("section", { class: "card stack" }, h("p", { class: "mute" }, "Слабое место"),
    h("h2", {}, spread ? "Деньги сразу раздают многим людям" : `План «${DUEL_PLANS[weak.plan].name}»`),
    h("p", {}, spread ? `Чаще всего робот делит сумму примерно на ${plural(weak.people, "человека", "человека", "человек")}.` : DUEL_PLANS[weak.plan].about,
      spread && weak.covered > weak.count / 2 ? " Раньше эти люди уже платили в магазинах, поэтому их счета похожи на обычные." : ""),
    h("p", {}, `Так прошло ${weak.count} из ${missed} пропущенных схем. Самая большая сумма, которую робот провёл: ${money(weak.arrived)}.`));
}
function robotAdvice(data) {
  const { advice, now, honest } = data;
  if (!data.weak) return null;
  if (!advice) return h("section", { class: "card stack" }, h("p", { class: "mute" }, "Что можно изменить"), h("h2", {}, "Простой правки нет"), h("p", {}, "Мы перебрали варианты правила «Раздача», и ни один не ловит эти схемы. Здесь нужно новое правило."));
  const missed = data.verdicts.filter(name => name === "slipped").length;
  const line = (name, caught, wrong, mark) => h("tr", { class: mark }, h("th", { scope: "row" }, name), h("td", { class: "num" }, `${caught} из ${missed}`), h("td", { class: "num" }, number(wrong)));
  return h("section", { class: "card stack" }, h("p", { class: "mute" }, "Что можно изменить"),
    h("h2", {}, `Замечать раздачу от ${advice.people} новых людей за ${plural(advice.hours / 24, "день", "дня", "дней")}`),
    h("p", {}, `Каждая сумма должна быть хотя бы в ${String(advice.ratio).replace(".", ",")} раза выше обычной для счёта.`),
    h("table", { class: "robot-price" }, h("thead", {}, h("tr", {}, h("th", {}, "Правило"), h("th", { class: "num" }, "Поймали бы"), h("th", { class: "num" }, "Ложных тревог"))),
      h("tbody", {}, line("Сейчас", 0, now), line("С этой правкой", advice.caught, now + advice.false, "now"), advice.strict ? line("Ещё строже", advice.strict.caught, now + advice.strict.false) : null)),
    advice.strict ? h("p", {}, advice.strict.quick ? "Строже делать не советуем: правило начнёт подозревать зарплату." : "Строже делать не советуем: правило начнёт подозревать больше честных людей.") : null,
    h("p", { class: "small-text mute" }, `Ложные тревоги посчитали на ${number(honest)} честных переводах, которые придумали сами. В открытом файле красных операций стало бы больше на ${number(advice.in_file)}. Правку сайт не включает, оценки не меняются: решает человек.`));
}

function robotPage() {
  const score = h("dl", { class: "robot-score" }), field = h("div", { class: "robot-field", role: "img", "aria-label": "Каждый квадрат это одна схема робота" }), result = h("div", { "aria-live": "polite" });
  const values = ROBOT_SCORE.map(([name, title]) => { const value = h("dd", {}, "0"); score.append(h("div", { class: name }, h("dt", {}, title), value)); return value; });
  const count = list => ROBOT_SCORE.forEach(([name], i) => { values[i].textContent = String(list.filter(one => one === name).length); });
  const columns = Array.from({ length: 10 }, (_, i) => { const dots = h("div", {}, Array.from({ length: ROBOT_ROUND }, () => h("i", {}))); field.append(h("div", { class: "robot-round" }, dots, h("span", {}, String(i + 1)))); return dots; });
  // В раунде пропущенные схемы внизу, пойманные сверху: видно, как робот учится
  const order = { caught: 0, partial: 1, slipped: 2 };
  const paint = (round, verdicts) => verdicts.slice(round * ROBOT_ROUND, (round + 1) * ROBOT_ROUND).sort((a, b) => order[a] - order[b]).forEach((name, i) => { columns[round].children[i].className = name; });

  const launch = h("button", { type: "button", class: "btn robot-go", onclick: async () => {
    const mine = drawing;
    launch.disabled = true; launch.textContent = "Робот придумывает схемы…";
    result.replaceChildren(); count([]); columns.forEach(dots => [...dots.children].forEach(dot => { dot.className = ""; }));
    try {
      const data = await duelPost("robot", { file: state.file, seed: Math.floor(Math.random() * 1e6) });
      for (let round = 0; round < columns.length; round++) {
        if (mine !== drawing) return;
        launch.textContent = `Раунд ${round + 1} из ${columns.length}`;
        paint(round, data.verdicts); count(data.verdicts.slice(0, (round + 1) * ROBOT_ROUND));
        if (!calmMotion.matches) await new Promise(done => setTimeout(done, ROBOT_STEP));
      }
      if (mine !== drawing) return;
      result.replaceChildren(h("div", { class: "robot-result" }, robotWeak(data), robotAdvice(data)));
      if (data.weak) {
        const best = h("details", { class: "glossary more" }, h("summary", {}, "Самая удачная схема робота")), inside = h("div", { class: "stack" });
        best.append(inside);
        best.addEventListener("toggle", () => { if (best.open && !inside.firstChild) inside.append(...duelDetails(data.weak.best)); });   // граф рисуем, когда его видно
        result.append(best);
      }
      result.scrollIntoView({ behavior: calmMotion.matches ? "auto" : "smooth", block: "nearest" });
    } catch (error) { if (mine === drawing) result.replaceChildren(h("p", { class: "note-line bad", role: "alert" }, error.message)); }
    launch.disabled = false; launch.textContent = "Ещё один бой";
  } }, "Начать бой");

  return h("section", { class: "page robot" }, h("div", { class: "wrap" },
    pageHead("Робот-мошенник", h("div", {}, h("p", { class: "lead" }, "Робот сам придумывает 500 схем и пробует провести от 500\u00a0000\u00a0₸ мимо правил сайта. Удачные схемы он запоминает и улучшает. Так видно, где правила слабее всего."), launch), score),
    field, h("p", { class: "small-text mute robot-note" }, "Квадрат это одна схема, столбик это раунд. Поймали: высокий риск у половины переводов или больше. Пропустили: высокого риска нет ни у одного, а средний меньше чем у половины."), result));
}
