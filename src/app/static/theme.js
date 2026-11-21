(() => {
  const root = document.documentElement;
  const button = document.querySelector("#theme-toggle");
  const system = matchMedia("(prefers-color-scheme: dark)");
  const key = "easyauth-theme";
  let choice;
  try { choice = localStorage.getItem(key); } catch {}

  function apply() {
    const dark = choice === "dark" || (choice !== "light" && system.matches);
    root.dataset.theme = dark ? "dark" : "light";
    button.setAttribute("aria-pressed", String(dark));
    button.title = dark ? "라이트 모드로 전환" : "다크 모드로 전환";
  }

  button.addEventListener("click", () => {
    choice = root.dataset.theme === "dark" ? "light" : "dark";
    try { localStorage.setItem(key, choice); } catch {}
    apply();
  });
  system.addEventListener("change", apply);
  apply();
  button.hidden = false;
})();
