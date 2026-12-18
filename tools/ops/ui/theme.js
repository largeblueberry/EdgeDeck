// 밝은 화면과 어두운 화면. 기본은 밝은 화면이고, 고른 것을 이 노트북에 기억한다.
// 다른 파일과 달리 index.html의 head에서 먼저 실행한다. 늦으면 어두운 화면을 고른 사람에게 흰 화면이 번쩍인다.
(() => {
  const KEY = "theme", root = document.documentElement;
  const isDark = () => root.dataset.theme === "dark";
  if (localStorage.getItem(KEY) === "dark") root.dataset.theme = "dark";

  addEventListener("DOMContentLoaded", () => {
    const button = document.getElementById("theme");
    const name = () => { button.textContent = isDark() ? "밝은 화면" : "어두운 화면"; };  // 누르면 바뀔 모습
    button.addEventListener("click", () => {
      root.dataset.theme = isDark() ? "light" : "dark";
      localStorage.setItem(KEY, root.dataset.theme);
      name();
    });
    name();
  });
})();
