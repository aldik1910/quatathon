// Для работы в банке: своя выгрузка с любыми названиями колонок и передача решений другому сотруднику.
"use strict";

/* Какая колонка что значит. Сервер подсказывает, подтверждает человек */
const COLUMN_FIELDS = [["timestamp", "Дата", true], ["time", "Время, если оно в отдельной колонке"], ["sender_account", "Счёт, с которого отправили", true],
  ["receiver_account", "Счёт, на который пришли деньги", true], ["amount", "Сумма в тенге", true], ["transaction_id", "Номер перевода"],
  ["channel", "Как платили"], ["city", "Город"], ["sender_account_age_days", "Сколько дней счёту отправителя"]];
const columnsKey = columns => "outflow-columns-" + columns.map(one => one.name).join("|");
function rememberedColumns(columns) {
  try { return JSON.parse(localStorage.getItem(columnsKey(columns))); } catch (error) { return null; }
}
// Выбор человека едет первой строкой перед самим файлом, поэтому файл открывается так же и после обновления страницы
const withColumns = (csv, choice) => new Blob(["#outflow-columns:" + JSON.stringify(Object.fromEntries(COLUMN_FIELDS.filter(([field]) => field in choice).map(([field]) => [field, choice[field]]))) + "\n", csv]);
function askColumns(file, found) {
  const { columns } = found, before = rememberedColumns(columns), choice = { ...(before || found.guess) };
  const problem = h("p", { class: "columns-problem", role: "alert" });
  const rows = COLUMN_FIELDS.map(([field, title, needed]) => {
    const example = h("span", { class: "mute" }), id = "column-" + field;
    const pick = h("select", { class: "field", id, onchange: () => { if (pick.value === "") delete choice[field]; else choice[field] = Number(pick.value); problem.textContent = ""; look(); } },
      h("option", { value: "" }, needed ? "Выберите колонку" : "Нет в файле"), columns.map((one, i) => h("option", { value: String(i) }, one.name || `Колонка ${i + 1}`)));
    pick.value = field in choice ? String(choice[field]) : "";
    function look() { const one = columns[choice[field]]; example.textContent = one ? one.example || "пусто" : ""; row.classList.toggle("empty", !!needed && !one); }
    const row = h("div", { class: "column-row" }, h("label", { for: id }, title, needed ? null : h("small", { class: "mute" }, "можно не выбирать")), pick, example);
    look();
    return row;
  });
  const box = h("dialog", { class: "file-help columns", "aria-labelledby": "columns-title" },
    h("h2", { id: "columns-title", tabindex: "-1", autofocus: "" }, "Какая колонка что значит"),
    h("p", {}, before ? "Эти колонки вы уже выбирали. Проверьте и откройте файл." : "В вашем файле колонки названы по-своему. Мы подставили похожие, проверьте их по примерам из файла."),
    h("div", { class: "column-rows" }, rows), problem,
    h("div", { class: "row" }, h("button", { type: "button", class: "btn", onclick: () => {
      const missing = COLUMN_FIELDS.some(([field, , needed]) => needed && !(field in choice)), used = Object.values(choice);
      if (missing) { problem.textContent = tr("Выберите колонки для даты, отправителя, получателя и суммы."); box.querySelector(".empty select").focus(); return; }
      if (new Set(used).size < used.length) { problem.textContent = tr("Одна колонка выбрана дважды. Для каждой строки нужна своя."); return; }
      box.close(); upload(file, choice, columns);
    } }, "Проверить переводы"), h("button", { type: "button", class: "linkish", onclick: () => box.close() }, "Закрыть")));
  box.addEventListener("close", () => box.remove());
  document.body.append(box);
  box.showModal();
}
function rememberColumns(columns, choice) {
  try { localStorage.setItem(columnsKey(columns), JSON.stringify(choice)); } catch (error) { /* спросим ещё раз */ }
}

/* Передать смену: решения уходят файлом, сами переводы в нём не лежат */
function saveShift() {
  const day = new Date(), two = value => String(value).padStart(2, "0");
  const text = JSON.stringify({ outflow: 1, file: state.file, name: state.name, saved: day.toISOString(), work }, null, 1);
  const link = h("a", { href: URL.createObjectURL(new Blob([text], { type: "application/json" })), download: `outflow-smena-${day.getFullYear()}-${two(day.getMonth() + 1)}-${two(day.getDate())}.json` });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}
// Берём только то, что понимаем: чужой или испорченный файл не должен сломать работу
function readShift(text) {
  let data = null;
  try { data = JSON.parse(text); } catch (error) { /* ниже скажем, что не так */ }
  if (!data || data.outflow !== 1 || typeof data.work !== "object" || !data.work) throw new Error("Это не файл с решениями Outflow.");
  if (data.file !== state.file) throw new Error(data.name ? `Эти решения к другому файлу: ${data.name}. Сначала откройте его.` : "Эти решения к примеру, а у вас открыт свой файл. Сначала верните пример.");
  const own = (part, good) => Object.fromEntries(state.cases.map(c => [c.key, Object.hasOwn(Object(data.work[part]), c.key) ? data.work[part][c.key] : null]).filter(([, value]) => typeof value === "string" && value && good(value)));
  return { statuses: own("statuses", value => state.statuses.includes(value)), outcomes: own("outcomes", value => state.outcomes.includes(value)),
    notes: own("notes", value => value.length <= 2000), history: ownHistory(data.work.history), marked: Array.isArray(data.work.marked) ? data.work.marked.filter(id => state.byId.has(id)) : [] };
}
// Записи «когда поставили вывод»: непонятные пропускаем, как и сервер в known_history
function ownHistory(sent) {
  const known = name => name === "" || state.outcomes.includes(name);
  const good = one => one && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(one.at) && !Number.isNaN(Date.parse(one.at)) && known(one.before) && known(one.after) && one.before !== one.after;
  return Object.fromEntries(state.cases.map(c => [c.key, Object.hasOwn(Object(sent), c.key) && Array.isArray(sent[c.key]) ? sent[c.key].filter(good).slice(-50).map(({ at, before, after, who }) => ({ at, before, after, who: typeof who === "string" ? who.slice(0, 60) : "" })) : []]));
}
function takeShift(theirs, keys) {
  for (const key of keys) {   // своё решение заменили чужим: это тоже изменение вывода, и оно видно в истории
    const before = work.outcomes[key] || "", after = theirs.outcomes[key] || "", mine = work.history[key] || [];
    work.history[key] = mine.length ? (before === after ? mine : [...mine, { at: clockNow(), before, after, who: analyst() }]) : theirs.history[key];
  }
  for (const key of keys) for (const part of ["statuses", "outcomes", "notes"]) {
    if (theirs[part][key]) work[part][key] = theirs[part][key]; else if (part !== "notes") delete work[part][key];
  }
}
async function openShift(file) {
  if (!file) return;
  messages.querySelectorAll(".note-line").forEach(line => line.remove());
  try {
    const theirs = readShift(await file.text()), first = state.statuses[0];
    const filled = (from, key) => !!(from.outcomes[key] || from.notes[key]?.trim() || (from.statuses[key] || first) !== first);
    const same = key => (work.outcomes[key] || "") === (theirs.outcomes[key] || "") && (work.notes[key] || "").trim() === (theirs.notes[key] || "").trim() && (work.statuses[key] || first) === (theirs.statuses[key] || first);
    const keys = state.cases.map(c => c.key).filter(key => filled(theirs, key)), argued = keys.filter(key => filled(work, key) && !same(key)), fresh = keys.filter(key => !filled(work, key));
    takeShift(theirs, fresh);
    work.marked = [...new Set([...work.marked, ...theirs.marked])];
    remember(); show();
    say(fresh.length ? `Решения из файла добавлены, дел: ${fresh.length}.` : "Новых решений в файле нет.", "good");
    // Чужое решение не заменяет ваше молча
    if (argued.length) say(`У вас уже есть другое решение, дел: ${argued.length}. Оставили ваше.`, "", h("button", { type: "button", onclick: event => {
      takeShift(theirs, argued); remember(); show(); event.target.closest(".note-line").remove(); say(`Взяли решения из файла, дел: ${argued.length}.`, "good");
    } }, "Взять из файла"));
  } catch (error) { say(error.message, "bad"); }
  scrollTo(0, 0);
}
function askShift() {
  const close = () => box.close();
  const input = h("input", { type: "file", accept: ".json,application/json", hidden: true, onchange: () => { close(); openShift(input.files[0]); } });
  const box = h("dialog", { class: "file-help shift", "aria-labelledby": "shift-title" },
    h("h2", { id: "shift-title", tabindex: "-1", autofocus: "" }, "Передать смену"),
    h("p", {}, "Сохраните выводы и заметки в файл и отдайте коллеге. Коллега откроет тот же CSV, загрузит ваш файл и продолжит с этого места."),
    h("p", { class: "small-text mute" }, "Самих переводов в файле нет, но есть ваши заметки и номера дел."), input,
    h("div", { class: "row" }, h("button", { type: "button", class: "btn", onclick: () => { saveShift(); close(); } }, "Сохранить решения"),
      h("button", { type: "button", class: "btn quiet", onclick: () => input.click() }, "Загрузить решения"), h("button", { type: "button", class: "linkish", onclick: close }, "Закрыть")));
  box.addEventListener("close", () => box.remove());
  document.body.append(box);
  box.showModal();
}
const shiftButton = () => h("button", { type: "button", class: "linkish shift-open", onclick: askShift }, "Передать смену");
