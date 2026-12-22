// 보드 환경: 전원 모드, 정상 배포 뒤 바뀐 버전, 설치된 버전, 점검.
import { checkCamera } from "../api.js";
import { $, line, pair, sign, when } from "../parts.js";

const USUAL = ["25W", "MAXN_SUPER"];  // 이 둘이 있으면 이것만 보여 준다. 없는 보드에서는 있는 것을 모두 보여 준다
const modeButtons = () => [...$("modes").children];
let running = false;  // 비밀번호 창의 안내 문장에 쓴다

export function listen({ onMode, onRecheck }) {
  $("modes").addEventListener("click", event => {
    const button = event.target.closest("button");
    if (button && button.getAttribute("aria-pressed") !== "true") askPassword(button.dataset.mode);
  });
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
  $("camera-check").addEventListener("click", startCameraCheck);
}

// --- 카메라: 늘 꽂아 두는 것이 아니므로 없어도 문제로 세지 않는다. 점검은 누를 때만 한다 ---

let cameraCheck = 0;  // 보드를 바꾸면 올라간다. 옛 보드의 느린 답을 버린다

/** 다른 보드로 바꿨다. 옛 보드의 점검 결과와 사진을 지운다. */
export function resetCamera() {
  cameraCheck += 1;
  $("camera-check").disabled = false;
  $("camera-about").textContent = "";
  $("camera-steps").hidden = true;
  $("camera-steps").replaceChildren();
  $("camera-photos").replaceChildren();
}

async function startCameraCheck() {
  resetCamera();
  const mine = cameraCheck;
  $("camera-check").disabled = true;
  $("camera-about").textContent = "점검하는 중입니다. 카메라가 있으면 사진을 한 장 찍습니다.";
  try {
    const result = await checkCamera();
    if (mine === cameraCheck) drawCamera(result);
  } catch (error) {
    if (mine === cameraCheck) $("camera-about").textContent = "점검하지 못했습니다. " + (error.message || "");
  } finally {
    if (mine === cameraCheck) $("camera-check").disabled = false;
  }
}

function drawCamera({ cameras, steps }) {
  const wrong = steps.filter(step => step.ok === false).length;
  $("camera-about").textContent = wrong ? `확인할 것이 ${wrong}개 있습니다.`
    : cameras.length ? "점검을 마쳤습니다. 사진은 저장하지 않습니다."
    : "연결된 카메라가 없습니다. 카메라를 꽂은 뒤 다시 점검하세요.";
  $("camera-steps").replaceChildren(...steps.map(step => {
    const li = document.createElement("li");
    li.append(sign(step.ok), line(step.name), line(step.value));
    if (step.fix) li.append(line(step.fix, "small dim"));
    return li;
  }));
  $("camera-steps").hidden = false;
  $("camera-photos").replaceChildren(...steps.filter(step => step.photo).map(step => {
    const photo = document.createElement("img");
    photo.src = "data:image/jpeg;base64," + step.photo;
    photo.alt = "방금 보드의 카메라로 찍은 사진";
    return photo;
  }));
}

function askPassword(mode) {
  $("mode-dialog").dataset.mode = mode;
  $("mode-question").textContent = `전원 모드를 ${mode}로 바꿀까요?`;
  $("mode-effect").textContent = running ? "보드 프로그램이 몇 초 멈췄다가 새 모드로 다시 시작합니다." : "보드 프로그램은 멈춰 있는 그대로 둡니다.";
  $("mode-dialog").showModal();
}

/** 버튼을 늘 보여 주고 지금 모드를 눌린 모양으로 표시한다. */
export function drawMode(state, busy) {
  running = state.running;
  $("mode-panel").hidden = !state.power_modes.length;  // Jetson에만 있다
  const names = USUAL.every(name => state.power_modes.includes(name)) ? USUAL : state.power_modes;
  if (names.join() !== modeButtons().map(button => button.dataset.mode).join()) {
    $("modes").replaceChildren(...names.map(name => {
      const button = document.createElement("button");
      button.dataset.mode = button.textContent = name;
      return button;
    }));
  }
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
  const camera = report.infos.find(item => item.name === "카메라")?.value;
  if ($("camera-steps").hidden && !$("camera-check").disabled) $("camera-about").textContent = camera ? `카메라: ${camera}` : "";
  const groups = Map.groupBy(report.versions, item => item.group);
  const now = report.infos.filter(item => item.name !== "카메라");  // 카메라는 위의 칸에 있다
  $("versions").replaceChildren(...(now.length ? [versionPanel("확인한 순간의 상태", now)] : []),
    ...[...groups].map(([group, items]) => versionPanel(group, items)));

  const different = report.checks.filter(item => !item.ok), same = report.checks.filter(item => item.ok);
  const summary = different.length ? `점검에서 확인할 것 ${different.length}개` : "점검한 것이 모두 정상입니다";
  drawChanges(report);
  $("checks-title").textContent = summary;
  $("checks").replaceChildren(...[...different, ...same].map(checkRow));
  const count = different.length + (report.changes?.length ?? 0);
  $("board-count").textContent = count || "";  // 왼쪽 메뉴의 숫자
  $("board-count").setAttribute("aria-label", count ? `확인할 것 ${count}개` : "");

  const time = when(Date.parse(report.checked_at) / 1000);
  $("board-about").textContent = `${time}에 확인했습니다. 보드에 직접 설치된 것만 보고, 컨테이너 안은 보지 않습니다.`;
  $("board-body").hidden = false;
}

/** 어제는 됐는데 오늘 안 될 때 가장 먼저 볼 것. */
function drawChanges({ good, changes }) {
  const since = good && `${when(good.ts)}에 ${good.commit.slice(0, 7)} 버전을 정상으로 배포했을 때`;
  $("changes-title").textContent = !good ? "버전이 바뀌었는지는 다음 배포부터 알 수 있습니다"
    : changes.length ? `정상 배포한 뒤 바뀐 것 ${changes.length}개` : "정상 배포한 뒤 바뀐 버전이 없습니다";
  $("changes").replaceChildren(...(changes ?? []).map(item => pair(item.name, `${item.before ?? "없음"} → ${item.after ?? "없음"}`)));
  $("changes-about").textContent = good ? `${since}와 비교했습니다.` : "정상으로 배포될 때마다 그때 설치된 버전을 보드에 적어 두고 비교합니다.";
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
    li.append(line(`${effect} ${item.fix}`, "small dim"));
  }
  return li;
}
