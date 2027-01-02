// Тему ставим до отрисовки страницы, чтобы она не мигала
(function () {
  let saved = null;
  try { saved = localStorage.getItem("trace-theme"); } catch (error) { /* память браузера закрыта */ }
  const dark = saved === "dark";   // сначала светлая: её лучше видно на проекторе, тёмную включают кнопкой
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  document.documentElement.dataset.page = /^#(cases|groups|risks|graph|live|crypto|ai|duel|robot|check)\b/.test(location.hash) ? "work" : "home";   // на главной свои цвета и отступы
})();
