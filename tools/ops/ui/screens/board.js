// 보드 환경: 확인할 것, 지금 상태, 전원 모드, 카메라, 설치된 것. 할 일이 있는 것부터 보여 준다.
import { checkCamera } from "../api.js";
import { $, advice, line, meter, pair, recent, sign, when } from "../parts.js";
import { label, tidy } from "../versions.js";

const USUAL = ["25W", "MAXN_SUPER"];  // 이 둘이 있으면 이것만 보여 준다. 없는 보드에서는 있는 것을 모두 보여 준다
const modeButtons = () => [...$("modes").children];
let running = false;  // 비밀번호 창의 안내 문장에 쓴다

let prepareBoard;

export function listen({ onMode, onRecheck, onPrepare, onEditor }) {
  prepareBoard = onPrepare;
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
  $("open-editor").addEventListener("click", onEditor);
  $("camera-check").addEventListener("click", startCameraCheck);
}

// --- 카메라: 늘 꽂아 두는 것이 아니므로 없어도 문제로 세지 않는다. 점검은 누를 때만 한다 ---

let cameraCheck = 0;  // 보드를 바꾸면 올라간다. 옛 보드의 느린 답을 버린다

/** 다른 보드로 바꿨다. 옛 보드의 점검 결과와 사진을 지운다. */
export function resetCamera() {
  cameraCheck += 1;
  $("camera-check").disabled = false;
  $("camera-about").textContent = "";
  $("camera-guide").hidden = true;
  $("camera-more").hidden = true;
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
  const wrong = steps.filter(step => step.ok === false);
  $("camera-about").textContent = wrong.length ? `확인할 것이 ${wrong.length}개 있습니다.`
    : cameras.length ? "카메라가 잘 찍힙니다. 사진은 저장하지 않습니다."
    : "카메라를 꽂을 준비가 됐습니다. 지금 꽂힌 카메라는 없습니다.";
  $("camera-guide").hidden = Boolean(cameras.length);
  const row = step => {
    const li = document.createElement("li");
    li.append(sign(step.ok), line(step.name), line(step.value));
    if (step.fix) li.append(advice(step.fix));
    return li;
  };
  $("camera-steps").replaceChildren(...wrong.map(row));
  $("camera-steps").hidden = !wrong.length;
  const rest = steps.filter(step => step.ok !== false);
  $("camera-rest").replaceChildren(...rest.map(row));
  $("camera-more").hidden = !rest.length;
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
  $("open-editor").disabled = busy;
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
  $("board-body").hidden = $("board-more").hidden = true;  // 예전 값을 지금 값처럼 보여 주지 않는다
  $("board-about").textContent = "읽지 못했습니다. " + message;
}

export function drawReport(report) {
  const camera = report.infos.find(item => item.name === "카메라")?.value;
  if ($("camera-more").hidden && $("camera-steps").hidden && !$("camera-check").disabled) {
    $("camera-about").textContent = !camera || camera === "연결 안 됨" ? "꽂힌 카메라가 없습니다. 꽂을 수 있는 상태인지 점검할 수 있습니다."
      : camera.startsWith("확인 실패") ? "카메라를 확인하지 못했습니다. 점검을 눌러 이유를 보세요."
      : `${camera} 카메라가 꽂혀 있습니다. 점검을 누르면 사진을 찍어 확인합니다.`;
  }
  drawChecks(report);
  $("now").replaceChildren(...report.now.map(nowTile));
  $("now-panel").hidden = !report.now.length;
  drawChanges(report);
  const { groups, missing } = tidy(report.versions);
  $("versions").replaceChildren(...groups.map(([group, items]) => versionPanel(group, items)));
  $("missing").textContent = missing.length ? "설치되지 않은 것: " + missing.join(", ") : "";

  $("board-about").textContent = `${recent(Date.parse(report.checked_at) / 1000)}에 확인했습니다.`;
  $("board-body").hidden = $("board-more").hidden = false;
}

/** 할 일이 있는 것만 펼쳐 보여 주고, 정상인 것은 접어 둔다. */
function drawChecks(report) {
  const todo = report.checks.filter(item => !item.ok && !item.notice), notices = report.checks.filter(item => !item.ok && item.notice);
  const fine = report.checks.filter(item => item.ok);
  $("checks-title").textContent = todo.length ? `확인할 것 ${todo.length}개` : "점검한 것이 모두 정상입니다";
  $("checks").replaceChildren(...[...todo, ...notices].map(checkRow));
  $("checks-fine").replaceChildren(...fine.map(checkRow));
  $("checks-fine-title").textContent = `정상 ${fine.length}개: ${fine.map(item => item.name).join(", ")}`;
  $("checks-more").hidden = !fine.length;
  const count = todo.length + (report.changes?.length ?? 0);
  $("board-count").textContent = count || "";  // 왼쪽 메뉴의 숫자
  $("board-count").setAttribute("aria-label", count ? `확인할 것 ${count}개` : "");
}

function nowTile(item) {
  const tile = document.createElement("div");
  tile.append(line(item.name, "dim"), line(item.value, "now-value" + (item.ok ? "" : " bad")), meter(item.meter, item.ok ? "" : "bad"),
    line(item.meaning, "small dim"));
  return tile;
}

/** 어제는 됐는데 오늘 안 될 때 가장 먼저 볼 것. 바뀐 것이 없으면 아래쪽에 한 줄로만 적는다. */
function drawChanges({ good, changes }) {
  const since = good && `${when(good.ts)}에 정상으로 배포한 때(${good.commit.slice(0, 7)})`;
  $("changes-panel").hidden = !changes?.length;
  $("changes-title").textContent = `정상 배포한 뒤 바뀐 것 ${changes?.length ?? 0}개`;
  $("changes").replaceChildren(...(changes ?? []).map(item => pair(label(item.name), `${item.before ?? "없음"} → ${item.after ?? "없음"}`)));
  $("changes-about").textContent = good ? `${since}와 비교했습니다.` : "";
  $("unchanged").textContent = good && !changes.length ? `${since}와 버전이 같습니다.` : "";
}

function versionPanel(group, items) {
  const panel = document.createElement("div"), title = document.createElement("h2"), list = document.createElement("dl");
  panel.className = "panel";
  title.textContent = group;
  list.append(...items.map(item => {
    const row = pair(item.name, item.value || "없음", item.value ? "" : "dim");
    if (item.raw && item.raw !== item.value) row.title = item.raw;  // 줄이기 전의 값은 마우스를 올리면 보인다
    return row;
  }));
  panel.append(title, list);
  return panel;
}

function checkRow(item) {
  const li = document.createElement("li");
  li.append(sign(item.notice ? null : item.ok), line(item.name), line(item.value));
  if (item.ok) return li;
  const todo = advice(item.fix + (item.blocks_deploy && !item.notice ? "\n해결해야 배포할 수 있습니다." : ""));
  if (item.prepare) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "prepare";
    button.textContent = "준비 마치기";
    button.addEventListener("click", prepareBoard);
    todo.append(button);
  }
  li.append(todo);
  return li;
}
