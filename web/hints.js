// Подсказки внутри «Дел»: дела с похожим почерком, совет по вашим решениям и спор двух ИИ. На баллы ни одна из них не влияет.
"use strict";

/* Почерк: дела без общих счетов, сделанные почти одинаково (trace_lite/style.py) */
function alikeView(item) {
  if (!item.alike) return null;
  const others = item.alike.cases.map(key => state.cases.find(c => c.key === key)).filter(Boolean);
  return h("section", { class: "alike", "aria-label": "Похожий почерк" },
    h("h3", {}, "Похожий почерк"),
    h("p", {}, `Ещё ${plural(others.length, "дело сделано", "дела сделаны", "дел сделаны")} почти так же, хотя общих счетов нет. Проверьте их вместе.`),
    h("p", {}, item.alike.words),
    h("div", { class: "row" }, others.map(c => h("a", { class: "btn quiet", href: "#cases/" + encodeURIComponent(c.key) }, `${money(c.amount)}, ${day(c.start)}`))),
    h("p", { class: "small-text mute" }, "Совпадение не доказывает, что действовали одни люди. На баллы оно не влияет."));
}

/* Совет по вашим решениям: похожие дела можно опустить в конец списка. Баллы прежние, дела не закрываются */
const ENOUGH_CLOSED = 2;     // одно решение может быть случайным
const ENOUGH_SEEN = 10;      // столько таких дел должно быть в наших проверках, чтобы что-то советовать
const FEW_SCHEMES = 0.1;     // и схем среди них не больше 10%
const typeOf = item => `${item.kind}|${item.plain ? 1 : 0}`;
const isLowered = item => (work.lowered || []).includes(typeOf(item)) && !state.cases.some(c => typeOf(c) === typeOf(item) && work.outcomes[c.key] === state.outcomes[0]);
const isOpen = item => work.statuses[item.key] !== "Закрыто";
// Сначала обычный порядок, в самом низу ещё не закрытые дела, которые аналитик согласился опустить
const inOrder = cases => [...cases.filter(c => !(isLowered(c) && isOpen(c))), ...cases.filter(c => isLowered(c) && isOpen(c))];

function lessonFor(cases) {
  for (const type of new Set(cases.filter(c => work.outcomes[c.key] === state.outcomes[1]).map(typeOf))) {
    const mine = cases.filter(c => typeOf(c) === type), fine = mine.filter(c => work.outcomes[c.key] === state.outcomes[1]), rest = mine.filter(isOpen);
    if (fine.length < ENOUGH_CLOSED || !rest.length || (work.skipped || []).includes(type) || (work.lowered || []).includes(type) || mine.some(c => work.outcomes[c.key] === state.outcomes[0])) continue;
    const seen = state.habits.find(one => `${one.kind}|${one.plain ? 1 : 0}` === type) || { honest: 0, schemes: 0 }, all = seen.honest + seen.schemes;
    if (all >= ENOUGH_SEEN) return { type, item: fine[0], fine: fine.length, rest: rest.length, seen, all, safe: seen.schemes <= FEW_SCHEMES * all };
  }
  return null;
}
function lessonView(cases, changed) {
  const keep = (name, type) => { work[name] = [...new Set([...(work[name] || []), type])]; remember(); changed(); };
  const lesson = lessonFor(cases);
  if (!lesson) return null;
  const { type, item, fine, rest, seen, all, safe } = lesson;
  const same = item.plain ? "где у всех счетов есть и другие операции" : "где у одного из счетов других операций нет";
  return h("section", { class: "lesson", role: "status", "aria-label": "Совет по вашим решениям" },
    h("h3", {}, "Совет по вашим решениям"),
    h("p", {}, `Вы закрыли как «Всё в порядке» ${plural(fine, "дело", "дела", "дел")} «${item.kind}», ${same}. Осталось ещё ${rest}.`),
    safe ? h("p", {}, `Их можно опустить в конец списка. В наших проверках из ${all} таких дел схемами были ${seen.schemes}, поэтому баллы не меняем и сами дела не закрываем.`)
      : h("p", {}, `Вниз их лучше не опускать: в наших проверках из ${all} таких дел схемами были ${seen.schemes}.`),
    h("div", { class: "row" }, safe ? h("button", { type: "button", class: "btn", onclick: () => keep("lowered", type) }, "Опустить вниз") : null,
      h("button", { type: "button", class: "btn quiet", onclick: () => keep("skipped", type) }, safe ? "Оставить как есть" : "Понятно")));
}
function loweredLine(count, changed) {
  return h("div", { class: "lowered-line" }, h("span", {}, `Опущены по вашим решениям: ${count}`),
    h("button", { type: "button", class: "linkish", onclick: () => { work.skipped = [...new Set([...(work.skipped || []), ...work.lowered])]; work.lowered = []; remember(); changed(); } }, "Вернуть на место"));
}

/* Спор двух ИИ: только в спорном деле, по кнопке. Что делать дальше, говорят правила, а не ИИ */
const debates = new Map();
const DEBATE_READY = false;   // кнопка появится, когда ответы настоящего ИИ проверим на живом сайте
const isDisputed = item => DEBATE_READY && (item.calm && isOpen(item) || work.outcomes[item.key] === state.need_papers);
function nextStep(advice) {
  const clears = advice.answers.find(one => one.score < 70);
  return h("div", { class: "verdict" }, h("h4", {}, "Что делать дальше"), h("p", {}, advice.ask),
    clears ? h("p", {}, "Если клиент это подтвердит, подозрение снимается: ", h("b", {}, clears.text), h("br"), `Документ: ${clears.paper}`)
      : h("p", {}, "Одного ответа здесь мало: даже если он правда, риск останется высоким. Попросите документы по каждому переводу."),
    h("p", {}, "Если документа нет, подозрение остаётся. Решение принимаете вы."));
}
function debateView(item, advice) {
  const box = h("div", { class: "debate-out", "aria-live": "polite" }), key = `${state.file}/${item.key}`, mine = work.outcomes[item.key] === state.need_papers;
  const side = (title, data) => h("div", {}, h("h4", {}, title), h("p", {}, data.text),
    h("p", { class: "small-text mute" }, data.by_ai ? (data.checked ? `Сверено с файлом: ${data.checked}.` : "Написал ИИ Gemini.") : data.note));
  const draw = data => box.replaceChildren(h("div", { class: "sides" }, side("ИИ за проверку", data.sides[0]), side("ИИ за клиента", data.sides[1])), nextStep(advice),
    h("p", { class: "small-text mute" }, `${data.ready ? "Ответы ИИ к этому примеру подготовлены заранее. " : ""}Это один и тот же ИИ Gemini с двумя разными заданиями. Объяснения со словом «возможно» это догадки, их нужно проверить.`));
  const button = h("button", { type: "button", class: "btn violet", onclick: async () => {
    button.disabled = true; button.textContent = tr("ИИ спорят, обычно это 5–15 секунд…");
    try {
      const data = await (await ask("/api/debate", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ file: state.file, case: item.key }) })).json();
      if (data.sides.every(one => one.by_ai)) debates.set(key, data);
      draw(data);
    } catch (error) { button.disabled = false; button.textContent = tr("Послушать обе стороны"); say(error.message, "bad"); }
  } }, "Послушать обе стороны");
  if (debates.has(key)) draw(debates.get(key)); else box.append(button, h("p", { class: "small-text mute ai-note" }, "Ответы пишет Gemini, сервис Google. Номера счетов мы заменяем кодами."));
  return h("section", { class: "debate", "aria-label": "Спор двух ИИ" }, h("h3", {}, "Спорное дело: спор двух ИИ"),
    h("p", {}, mine ? "Клиент пока не смог всё объяснить. Один ИИ скажет, что тревожит, второй попробует объяснить перевод за клиента." : "Баллы высокие, но перевод похож на обычный. Один ИИ скажет, что тревожит, второй попробует объяснить перевод за клиента."), box);
}
