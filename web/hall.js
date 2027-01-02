// Дуэль с жюри. Большой экран (#duel/hall): QR-код, счёт и разбор схемы. Телефон судьи (#duel/jury): только игра.
// Общего хранилища нет: телефон показывает шестизначный код схемы, ведущий вводит его, и правила проверяют ту же схему на большом экране.
// Счёт меняет только ведущий. Оба экрана играют на файле кейса, даже если в ноутбуке открыт другой файл.
"use strict";

const HALL_SITE = "outflow-trace.vercel.app/jury";   // короткий адрес, если камера не читает код. В qr-ru.svg и qr-kk.svg записана сразу игра
const HALL_START = { plan: "chain", amount: 7, people: 4, pause: 2, fee: 2 };
const HALL_WORDS = {
  caught: { title: "Пойман", note: "Правила отметили высоким риском половину переводов или больше.", button: "Очко Outflow", side: 1 },
  partial: { title: "Ничья", note: "Правила увидели только часть схемы. Каждому по половине очка.", doubt: "Правила насторожились, но не уверены: хотя бы половина переводов получила средний риск. Каждому по половине очка.", button: "Записать ничью", side: null },
  slipped: { title: "Ушёл", note: "Ни один перевод не получил высокий риск. Жюри нашло слабое место.", button: "Очко жюри", side: 0 },
};

/* Код схемы: номер варианта, умноженный на 13. Ошибка в одной цифре или две переставленные соседние цифры дают число, которое на 13 не делится */
const HALL_SIZES = [DUEL_AMOUNTS.length, 11, DUEL_PAUSES.length, DUEL_FEES.length];
function hallCode(setup) {
  const parts = [setup.amount, setup.people - 2, setup.pause, setup.plan === "spread" ? 0 : setup.fee];
  const index = parts.reduce((sum, part, i) => sum * HALL_SIZES[i] + part, Object.keys(DUEL_PLANS).indexOf(setup.plan));
  return String((index + 1) * 13).padStart(6, "0").replace(/(...)/, "$1 ");
}
function hallSetup(text) {
  const digits = text.replace(/\D/g, ""), index = Number(digits) / 13 - 1;
  if (digits.length !== 6 || !Number.isInteger(index) || index < 0) return null;
  const parts = [];
  const plan = Object.keys(DUEL_PLANS)[HALL_SIZES.reduceRight((rest, size) => { parts.unshift(rest % size); return Math.floor(rest / size); }, index)];
  const [amount, people, pause, fee] = parts;
  return plan && people + 2 <= DUEL_PLANS[plan].people[1] ? { plan, amount, people: people + 2, pause, fee } : null;
}

const hallPack = setup => ({ plan: setup.plan, amount: DUEL_AMOUNTS[setup.amount], people: setup.people });
const hallPlay = setup => duelPost("duel", { ...hallPack(setup), pause: DUEL_PAUSES[setup.pause], fee: setup.plan === "spread" ? 0 : DUEL_FEES[setup.fee], weak: true });

// Какое правило усилить: соседние варианты, которые правила уже ловят. Их проверил сервер
function hallWeak(data, setup) {
  if (!data.weak || !data.weak.rule && data.verdict === "partial" && !data.caught) return null;
  const names = { pause: ["Пауза между переводами", pauseText, DUEL_PAUSES[setup.pause]], amount: ["Сумма", money, DUEL_AMOUNTS[setup.amount]],
    people: [DUEL_PLANS[setup.plan].who, String, setup.people], fee: ["Комиссия", value => `${value}%`, DUEL_FEES[setup.fee]] };
  const line = ({ what, value }) => { const [name, text, now] = names[what]; return h("li", {}, h("b", {}, name), h("span", {}, `в схеме ${text(now)}`), h("span", {}, `поймали бы при ${text(value)}`)); };
  return h("section", { class: "hall-weak" }, h("h3", {}, "Какое правило усилить"),
    data.weak.rule ? [h("p", { class: "hall-rule" }, data.weak.rule), h("ul", {}, data.weak.changes.slice(0, 3).map(line)),
      h("p", { class: "small-text mute" }, "Порог сразу не меняем: сначала проверяем на честных переводах, не станет ли больше ложных тревог.")]
      : h("p", {}, "Одним порогом это не исправить: здесь нужно новое правило."));
}
const hallVerdict = (data, words) => h("div", { class: `duel-result ${data.verdict}` }, h("div", { class: "duel-verdict" }, h("h2", {}, words.title),
  h("p", {}, `${duelNote(data, words)} `, h("span", { class: "nowrap" }, `Высокий риск: ${data.caught} из ${data.total}.`)),
  h("p", { class: "duel-cost" }, duelCost(data).join(" "))));

// Ползунки без карты и подсказок: слепые зоны видны только после хода
function hallGame(setup, done) {
  const controls = duelControls(setup, () => controls.sync()), trouble = h("p", { class: "duel-wrong", role: "alert" });
  const launch = h("button", { type: "button", class: "btn duel-go", onclick: async () => {
    const mine = drawing, sent = { ...setup };   // ползунки могут сдвинуть во время проверки, а код должен быть от проверенной схемы
    launch.disabled = true; launch.textContent = "Правила проверяют…"; trouble.textContent = "";
    try { const data = await hallPlay(sent); if (mine === drawing) done(data, sent); } catch (error) { duelTrouble(trouble, error); }
    launch.disabled = false; launch.textContent = "Проверить схему";
  } }, "Проверить схему");
  controls.sync();
  return h("div", { class: "card stack duel-setup hall-setup" }, controls.nodes, launch, trouble);
}

/* Телефон судьи */
function juryPage() {
  const stage = h("div", { class: "stack", "aria-live": "polite" }), other = siteLang === "kk" ? "ru" : "kk";
  const game = hallGame({ ...HALL_START }, async (data, setup) => {
    const place = h("div", {});
    stage.replaceChildren(hallVerdict(data, DUEL_WORDS[data.verdict]),
      h("div", { class: "card hall-code" }, h("p", {}, "Код вашей схемы. Назовите его ведущему:"), h("b", {}, hallCode(setup))),
      hallWeak(data, setup) || "", h("button", { type: "button", class: "btn", onclick: again }, "Сыграть ещё раз"), place, ...duelDetails(data));
    scrollTo(0, 0);
    try {   // ход сделан, теперь карту можно показать
      const map = await duelPost("duel/map", hallPack(setup)), row = setup.plan === "spread" ? map.across.indexOf(setup.people) : setup.fee;
      place.replaceChildren(h("h3", {}, "Карта слепых зон"), duelTerrain(() => ({ map, col: setup.pause, row }), () => {}),
        h("div", { class: "legend" }, DUEL_LEGEND.map(([name, text]) => h("span", {}, h("i", { style: `background:var(--duel-${name})` }), text))),
        h("p", { class: "small-text mute" }, "Монета стоит на вашей схеме."));
    } catch (error) { /* без карты результат всё равно понятен */ }
  });
  const again = () => { stage.replaceChildren(game); scrollTo(0, 0); };
  again();
  return h("section", { class: "page hall jury" }, h("div", { class: "wrap" },
    h("div", { class: "hall-top" }, h("b", {}, "Outflow"), h("a", { class: "linkish", lang: other, href: `?lang=${other}#duel/jury` }, other === "kk" ? "Қазақша" : "Русский")),
    h("h1", {}, "Обманите Outflow"), h("p", { class: "lead" }, "Вы мошенник: проведите деньги через подставные счета так, чтобы правила этого не заметили."), stage));
}

/* Большой экран */
function hallScores(next) {   // помним все шаги, поэтому отменить можно и очко, и сброс
  let steps = [[0, 0]];
  try { const saved = JSON.parse(localStorage.getItem("outflow-hall")); if (Array.isArray(saved) && saved.length) steps = saved; } catch (error) { /* счёт начинаем заново */ }
  if (next) { steps = next(steps); try { localStorage.setItem("outflow-hall", JSON.stringify(steps.slice(-50))); } catch (error) { /* запоминать негде */ } }
  return steps;
}
const half = value => String(value).replace(".", ",");   // ничья даёт по половине очка
function hallPage() {
  const page = h("section", { class: "page hall big-screen" }), stage = h("div", { class: "hall-stage" }), score = h("div", { class: "hall-score", role: "status" });
  const undo = h("button", { type: "button", class: "linkish", onclick: () => write(steps => steps.slice(0, -1)) }, "Отменить");
  let steps = hallScores(), reopen = () => {};   // reopen: снова включить кнопку очка, если это очко отменили
  function draw() {
    const [jury, ours] = steps.at(-1);
    score.replaceChildren(h("div", {}, h("span", {}, "Жюри"), h("b", {}, half(jury))), h("i", { "aria-hidden": "true" }, ":"), h("div", {}, h("span", {}, "Outflow"), h("b", {}, half(ours))));
    undo.disabled = steps.length < 2;
  }
  // Без памяти браузера счёт живёт, пока открыта страница
  function write(next) { steps = next(steps); hallScores(() => steps); draw(); reopen(); }
  const point = side => write(steps => [...steps, steps.at(-1).map((value, i) => value + (side === null ? 0.5 : i === side ? 1 : 0))]);
  const turn = (name, ...nodes) => { reopen = () => {}; page.dataset.stage = name; stage.replaceChildren(...nodes); scrollTo(0, 0); };

  function result(setup, data) {
    const words = HALL_WORDS[data.verdict];
    const next = h("button", { type: "button", class: "btn quiet", onclick: invite }, "Следующий судья");
    const award = words.button && h("button", { type: "button", class: "btn duel-go", onclick: () => {
      point(words.side); award.disabled = true; award.textContent = "Записано"; next.focus();
      const written = steps.length;
      reopen = () => { if (steps.length < written) { award.disabled = false; award.textContent = words.button; reopen = () => {}; } };
    } }, words.button);
    turn("result", h("div", { class: "hall-main" }, hallVerdict(data, words), h("div", { class: "row" }, award, next), hallWeak(data, setup)), h("div", { class: "hall-path" }, ...duelDetails(data)));
  }
  function invite() {
    const wrong = h("p", { class: "hall-wrong", role: "alert" });
    const code = h("input", { class: "field", inputmode: "numeric", autocomplete: "off", maxlength: 9, placeholder: "000 000", "aria-label": "Код схемы" });
    const showCode = h("button", { type: "submit", class: "btn" }, "Показать схему");
    const form = h("form", { class: "row", onsubmit: async event => {
      event.preventDefault();
      const setup = hallSetup(code.value), mine = drawing;
      wrong.textContent = setup ? "" : "Такого кода нет. Проверьте шесть цифр на телефоне судьи.";
      if (!setup) { code.select(); return; }
      showCode.disabled = true;
      try { const data = await hallPlay(setup); if (mine === drawing) result(setup, data); } catch (error) { wrong.textContent = error.message; }
      showCode.disabled = false;
    } }, code, showCode);
    turn("invite", h("div", { class: "hall-qr" }, h("img", { src: `qr-${siteLang}.svg`, alt: "QR-код: игра на телефоне", width: 330, height: 330 }), h("p", {}, HALL_SITE)),
      h("div", { class: "hall-main" },
        h("ol", {}, ["Откройте игру на телефоне.", "Соберите схему и проверьте её.", "Назовите ведущему код."].map(text => h("li", {}, text))),
        h("div", { class: "hall-host" }, h("h2", {}, "Для ведущего"), form, wrong,
          h("div", { class: "row" }, h("button", { type: "button", class: "btn quiet", onclick: () => point(0) }, "Очко жюри"), h("button", { type: "button", class: "btn quiet", onclick: () => point(1) }, "Очко Outflow"),
            h("button", { type: "button", class: "btn quiet", onclick: () => point(null) }, "Ничья"),
            h("button", { type: "button", class: "btn quiet", onclick: laptop }, "Играть на этом ноутбуке")))));
  }
  function laptop() {
    turn("laptop", hallGame({ ...HALL_START }, (data, sent) => result(sent, data)), h("button", { type: "button", class: "linkish", onclick: invite }, "Вернуться к QR-коду"));
  }
  draw(); invite();
  page.append(h("div", { class: "wrap" },
    h("div", { class: "hall-top" }, h("h1", {}, "Обманите Outflow"), h("div", { class: "row" }, undo,
      h("button", { type: "button", class: "linkish", onclick: () => write(steps => [...steps, [0, 0]]) }, "Начать заново"), h("a", { class: "linkish", href: "#duel" }, "Выйти"))),
    score, stage));
  return page;
}
