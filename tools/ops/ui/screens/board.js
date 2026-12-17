// 보드 환경: 전원 모드, 설치된 버전, 팀 기준과 비교.
import { $, line, pair, sign, when } from "../parts.js";

const modeButtons = () => [...$("modes").children];
let running = false;  // 비밀번호 창의 안내 문장에 쓴다

export function listen({ onMode, onRecheck }) {
  for (const button of modeButtons()) {
    button.addEventListener("click", () => {
      if (button.getAttribute("aria-pressed") !== "true") askPassword(button.dataset.mode);
    });
  }
  $("mode-dialog").addEventListener("submit", event => {
    event.preventDefault();
    const password = $("password").value;
    $("password").value = "";
    $("mode-dialog").close();
    onMode($("mode-dialog").dataset.mode, password);
  });
  $("mode-dialog").addEventListener("close", () => { $("password").value = ""; });  // Esc로 닫아도 비운다
  $("mode-cancel").addEventListener("click", () => $("mode-dialog").close());
  $("recheck").addEventListener("click", onRecheck);
}

function askPassword(mode) {
  $("mode-dialog").dataset.mode = mode;
  $("mode-question").textContent = `전원 모드를 ${mode}로 바꿀까요?`;
  $("mode-effect").textContent = running ? "보드 프로그램이 몇 초 멈췄다가 새 모드로 다시 시작합니다." : "보드 프로그램은 멈춰 있는 그대로 둡니다.";
  $("mode-dialog").showModal();
}

/** 두 버튼을 늘 보여 주고 지금 모드를 눌린 모양으로 표시한다. */
export function drawMode(state, busy) {
  running = state.running;
  for (const button of modeButtons()) {
    button.setAttribute("aria-pressed", button.dataset.mode === state.power_mode);
    button.disabled = busy;
  }
  const other = !modeButtons().some(button => button.dataset.mode === state.power_mode);
  $("mode-other").hidden = !other;
  $("mode-other").textContent = state.power_mode ? `지금은 ${state.power_mode}입니다.` : "지금 모드를 읽지 못했습니다.";
}

export function drawChecking(checking) {
  $("recheck").disabled = checking;
  if (checking) $("board-about").textContent = "확인하는 중입니다.";
}

export function drawFailure(message) {
  $("board-body").hidden = true;  // 예전 값을 지금 값처럼 보여 주지 않는다
  $("board-about").textContent = "읽지 못했습니다. " + message;
}

export function drawReport(report) {
  const groups = Map.groupBy(report.versions, item => item.group);
  $("versions").replaceChildren(...[...groups].map(([group, items]) => versionPanel(group, items)));

  const different = report.checks.filter(item => !item.ok), same = report.checks.filter(item => item.ok);
  const summary = different.length ? `팀 기준과 다른 것 ${different.length}개` : "팀 기준과 모두 같습니다";
  $("checks-title").textContent = summary;
  $("checks").replaceChildren(...[...different, ...same].map(checkRow));
  $("board-count").textContent = different.length || "";  // 왼쪽 메뉴의 숫자
  $("board-count").setAttribute("aria-label", different.length ? summary : "");

  const time = when(Date.parse(report.checked_at) / 1000);
  $("board-about").textContent = `${time}에 확인했습니다. 보드에 직접 설치된 것만 보고, 컨테이너 안은 보지 않습니다.`;
  $("board-body").hidden = false;
}

function versionPanel(group, items) {
  const panel = document.createElement("div"), title = document.createElement("h2"), list = document.createElement("dl");
  panel.className = "panel";
  title.textContent = group;
  list.append(...items.map(item => pair(item.name, item.value || "없음", item.value ? "" : "dim")));
  panel.append(title, list);
  return panel;
}

function checkRow(item) {
  const li = document.createElement("li");
  li.append(sign(item.ok), line(item.name), line(item.value));
  if (!item.ok) {
    const effect = item.blocks_deploy ? "고쳐야 배포할 수 있습니다." : "배포는 할 수 있습니다.";
    li.append(line(`${effect} 맞추려면: ${item.fix}`, "small dim"));
  }
  return li;
}
