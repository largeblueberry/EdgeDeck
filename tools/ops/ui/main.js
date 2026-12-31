// 상태를 한곳에 들고, 바뀌면 화면들을 다시 그린다. 파일별 역할은 README.md에 있다.
import * as api from "./api.js";
import { connect, follow as followConnect } from "./connect.js";
import * as connection from "./connection.js";
import { $, aboutSourceLabel, appLabel, commitText, commitTextWithTarget } from "./parts.js";
import * as askScreen from "./screens/ask.js";
import * as boardScreen from "./screens/board.js";
import * as boardsScreen from "./screens/boards.js";
import * as header from "./screens/header.js";
import * as helpScreen from "./screens/help.js";
import * as measureScreen from "./screens/measure.js";
import * as runScreen from "./screens/run.js";
import * as runsScreen from "./screens/runs.js";
import * as statusScreen from "./screens/status.js";
import * as settingsScreen from "./screens/settings.js";
import * as setupScreen from "./screens/setup.js";
import * as updateBanner from "./screens/update.js";

const SCREENS = ["boards", "status", "board", "runs", "run", "measure", "help", "settings"];  // run은 "#run/실행번호"로 열고 메뉴에는 없다
const app = {
  session: null,  // 무엇을 보고 있나: { mode: "setup" | "demo" | "board" }. setup이면 첫 화면만 보인다
  state: null,    // 프로그램이 어떤가. 자주 읽는다
  board: null,    // 무엇이 깔려 있나. 약 1.5초 걸려서 필요할 때만 읽는다
  offline: null,  // 상태를 읽지 못한 이유 { title, detail }
  openedRun: null,  // 자세히 보고 있는 실행의 번호
  busy: false,    // 배포처럼 오래 걸리는 일을 하는 중
  switchingTarget: "",  // 배포 대상을 바꾸고 새 상태를 받아 오는 중
};
const EDITOR_OPENED = "VS Code에서 보드의 홈 폴더를 엽니다. 처음이면 준비에 몇 분 걸릴 수 있고, 보드 종류를 물으면 Linux를 고르세요.\n"
  + "열어 두면 보드 메모리를 약 650 MB 쓰고, 창을 닫아도 한동안 남습니다. 성능은 열기 전이나 보드를 다시 켠 뒤에 재세요.\n"
  + "배포한 코드(robot 폴더)는 여기서 고치지 마세요. 배포 기록과 달라집니다.";
let sessionVersion = 0;  // 세션이 바뀔 때마다 올라간다. 바꾸기 전에 보낸 느린 응답을 버리는 데 쓴다
const SOURCE_CHECK_EVERY = 10 * 60 * 1000, SOURCE_CHECK_GAP = 30 * 1000;
let sourceCheckedAt = 0, checkingSource = false, checkSourceAgain = false, savingGitSource = false;

// --- 그리기 ---

const choosing = () => app.session?.mode === "setup";
const paused = () => Boolean(app.session?.paused);  // 사용자가 연결을 해제했다. 보드에 아무것도 묻지 않는다

function draw() {
  const { state, offline, busy } = app;
  document.body.classList.toggle("setup", choosing());
  header.draw(app);
  if (state && !offline) {
    statusScreen.draw(state, busy || Boolean(app.switchingTarget), app.board, app.session, app.switchingTarget);
    boardScreen.drawMode(state, busy);
    runsScreen.draw(state);
    measureScreen.draw(state, busy);
  }
  if (!choosing()) {
    const trouble = paused() ? { title: "연결을 해제한 보드입니다", detail: "다시 연결을 누르기 전까지 이 보드에 접속하지 않습니다. 보드에서 돌던 프로그램은 그대로입니다." }
      : offline ?? { title: "보드를 확인하는 중입니다", detail: "" };
    $("trouble-title").textContent = trouble.title;
    $("trouble-title").className = offline && !paused() ? "bad" : "";
    $("trouble-detail").textContent = trouble.detail;
    $("trouble-connection").hidden = app.session?.mode !== "board" || !paused() && !offline?.lost;
    $("trouble-connection").textContent = paused() ? "다시 연결" : "연결 해제";
  }
  settingsScreen.draw();
  showScreen();
}

/** 주소의 # 뒤가 지금 화면이다. 창 제목은 바꾸지 않는다. web.py가 제목으로 열린 창을 찾는다. */
function showScreen() {
  $("setup").hidden = !choosing();
  if (choosing()) {
    $("trouble").hidden = true;
    for (const id of SCREENS) $(id).hidden = true;
    return;
  }
  const wanted = location.hash.slice(1).split("/")[0], current = SCREENS.includes(wanted) ? wanted : "boards";
  const blocked = (Boolean(app.offline) || !app.state) && !["boards", "help", "settings"].includes(current);  // 보드가 안 될 때도 전체 보드, 도움말, 설정은 열 수 있어야 한다
  $("trouble").hidden = !blocked;
  for (const id of SCREENS) $(id).hidden = blocked || id !== current;
  for (const link of document.querySelectorAll("nav a")) {
    if (link.hash === "#" + (current === "run" ? "runs" : current)) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
}

function drawJob(job) {
  $("job").hidden = !job.running && job.ok === null;
  $("job").className = job.running ? "" : job.ok ? "ok" : "bad";
  $("job").textContent = job.running ? job.steps.join("\n") + " …" : job.message;
}

// --- 읽기 ---

async function refresh() {
  const version = sessionVersion;
  if (choosing()) {
    try {
      const current = await api.loadSession();
      if (version === sessionVersion && current.mode !== "setup") sessionChanged(current);  // 다른 창에서 골랐다
    } catch {
      // 첫 화면 폴링 실패는 다음 차례에 다시 본다
    }
    return;
  }
  if (paused()) {
    try {
      const current = await api.loadSession();  // 노트북 안에서만 묻는다. 다른 창에서 다시 연결했는지 본다
      if (version === sessionVersion && (!current.paused || current.address !== app.session.address)) sessionChanged(current, "");
    } catch {
      // 다음 차례에 다시 본다
    }
    return;
  }
  const wasOffline = app.offline;
  try {
    const state = await api.loadState();
    if (version !== sessionVersion) return;  // 옛 보드의 느린 응답은 버린다
    app.state = state;
    if (app.session && state.source) app.session.source = state.source;
    app.offline = null;
    connection.answered(app.state);
  } catch (error) {
    if (version !== sessionVersion) return;
    if (error.setup) {  // 다른 창에서 첫 화면으로 돌아갔다
      app.session = { mode: "setup" };
      app.state = null;
      app.offline = null;
      return draw();
    }
    if (error.paused) return sessionChanged({ ...app.session, paused: true }, "");  // 다른 창에서 해제했다
    if (error.moved) return followOtherWindow("다른 창에서 보드를 바꿔서 이 창도 바뀌었습니다.");
    if (error.status === 503) connection.failed();  // 보드가 답하지 않을 때만. 다른 오류는 끊긴 것이 아니다
    // 예전 상태를 지금 상태처럼 보여 주지 않는다
    app.offline = error instanceof api.AppClosed
      ? { title: "이 화면의 프로그램이 꺼졌습니다", detail: "이 창을 닫고 EdgeDeck을 다시 열어 주세요." }
      : { title: "보드 상태를 알 수 없습니다", detail: error.message, lost: true };
  }
  draw();
  if (wasOffline && !app.offline) refreshBoard();
  if (location.hash.startsWith("#run/") && !app.openedRun) openRun();  // 이 화면에서 새로 고쳤을 때
}

/** 다른 창에서 고른 보드로 이 창도 옮긴다. 보드 하나를 보면서 다른 보드를 조작하지 않게 한다. */
async function followOtherWindow(message) {
  const version = sessionVersion;
  try {
    const current = await api.loadSession();
    if (version !== sessionVersion) return;  // 그사이 이 창에서 골랐다
    sessionChanged(current, "");
    drawJob({ running: false, ok: false, message });
  } catch {
    // web.py가 꺼졌다. 다음 refresh가 알린다
  }
}

/** 이 창에서 누른 일이 실패했다. 다른 창에서 보드를 바꾼 탓이면 그 보드로 옮긴다. */
function showFailure(error, fallback) {
  if (error.moved) return followOtherWindow(error.message);
  drawJob({ running: false, ok: false, message: error.message || fallback });
}

let checking = false, checkAgain = false;
async function refreshBoard() {
  if (choosing() || paused()) return;
  if (checking) {
    checkAgain = true;  // 지금 읽는 값은 이미 옛것일 수 있다. 끝나면 한 번 더 읽는다
    return;
  }
  checking = true;
  boardScreen.drawChecking(true);
  do {
    checkAgain = false;
    if (choosing() || paused()) break;
    const version = sessionVersion;
    try {
      const report = await api.loadBoard();
      if (version !== sessionVersion) continue;  // 옛 보드의 응답은 버린다
      app.board = report;
      boardScreen.drawReport(app.board);
    } catch (error) {
      if (version !== sessionVersion) continue;
      app.board = null;
      if (error.moved) followOtherWindow("다른 창에서 보드를 바꿔서 이 창도 바뀌었습니다.");
      else if (!error.setup) boardScreen.drawFailure(error.message);
    }
  } while (checkAgain);
  checking = false;
  boardScreen.drawChecking(false);
  draw();
}

/** 주소가 가리키는 실행을 노트북으로 받아 분석한 결과를 보여 준다. */
async function openRun() {
  const version = sessionVersion;
  const [screen, id] = location.hash.slice(1).split("/");
  const run = screen === "run" && app.state?.runs.find(item => item.run === id);
  if (!run) {
    app.openedRun = null;
    if (screen === "run" && app.state) location.hash = "#runs";  // 오래돼서 지워진 실행이다
    return;
  }
  app.openedRun = id;
  runScreen.drawLoading(run);
  try {
    const { report } = await api.loadRun(id);
    if (app.openedRun === id && version === sessionVersion) runScreen.draw(run, report);  // 그사이 다른 실행이나 보드를 열었으면 버린다
  } catch (error) {
    if (app.openedRun === id && version === sessionVersion) runScreen.drawFailure(error.message);
  }
}

async function deleteOpenedRun() {
  const id = app.openedRun;
  const run = id && app.state?.runs.find(item => item.run === id);
  if (!run || run.live || run.latest) return;
  const label = run.about ? commitText(run.about) : run.run;
  if (!confirm(`${label}\n\n이 실행 기록을 보드에서 지울까요? 지운 기록은 되돌릴 수 없습니다.\n지운 사람 이름(Git 이름 또는 PC 이름)이 보드에 남습니다.`)) return;
  const version = sessionVersion;
  runScreen.drawDeleting(true);
  try {
    await api.deleteRun(id);
    if (version !== sessionVersion) return;
    app.openedRun = null;
    location.hash = "#runs";
    await refresh();
  } catch (error) {
    if (version !== sessionVersion) return;
    runScreen.drawDeleting(false);
    showFailure(error, "기록을 지우지 못했습니다.");
  }
}

// --- 하기 ---

/** 진행 중인 일이 끝날 때까지 따라가며 보여 준다. */
async function follow() {
  app.busy = true;
  draw();
  try {
    let job;
    while (drawJob(job = await api.loadJob()), job.running) await new Promise(resolve => setTimeout(resolve, 500));
  } catch {
    // web.py가 꺼졌다. 아래 refresh가 알린다
  }
  app.busy = false;
  await refresh();
}

async function start(request) {
  app.busy = true;
  draw();
  try {
    await request();
  } catch (error) {
    if (error.status !== 409) {  // 409는 다른 일이 이미 진행 중이라는 뜻이다. 그 일을 따라간다
      app.busy = false;
      if (error.moved) return followOtherWindow(error.message);
      if (error.message) drawJob({ running: false, ok: false, message: error.message });
      return refresh();
    }
  }
  await follow();
}

function olderAppQuestion({ app: mine, newer_app: newer }) {
  return `이 보드는 더 새 앱(${appLabel(newer, mine)})으로 배포된 적이 있습니다. 내 앱은 ${appLabel(mine, newer)}입니다.\n`
    + "오래된 앱으로 배포하면 새 앱에서 고친 배포 과정이 빠질 수 있습니다. 먼저 설정에서 업데이트하는 것이 좋습니다.\n\n그래도 배포할까요?";
}

const boardName = () => app.session?.label || app.session?.board || "";

function act(action) {
  const back = app.state.rollback_to;
  const diffTarget = back?.source && app.state.source?.id && back.source !== app.state.source.id
    ? `\n주의: 지금 선택한 대상(${app.state.source.label || app.state.source.id})과 다른 대상(${aboutSourceLabel(back)})의 버전입니다.` : "";
  const question = {
    rollback: () => `${boardName()}\n${commitTextWithTarget(back)}${diffTarget}\n\n이 버전으로 되돌릴까요?`,
    stop: () => `${boardName()}\n\n이 보드에서 도는 프로그램을 멈출까요?`,
    deploy: app.state.newer_app && (() => olderAppQuestion(app.state)),  // 묻기만 한다. 막는 것은 program.json의 min_app뿐이다
  }[action];
  const seen = app.state.latest?.commit;  // 지금 화면에 보이는 커밋과 대상만 배포한다
  const seenSource = app.state.source?.id;
  if (!question || confirm(question())) start(() => api.startAction(action, seen, seenSource)).then(() => { if (action === "deploy") refreshBoard(); });  // 비교할 기준이 바뀐다
}

async function changeTarget(target) {
  if (app.busy || app.switchingTarget || !app.session?.address) return;
  const version = sessionVersion;
  app.switchingTarget = target;
  draw();
  try {
    const next = await api.setBoardSource(app.session.address, target);
    if (version !== sessionVersion) return;
    app.session = next;
    settingsScreen.load();
    await Promise.all([refresh(), refreshBoard()]);
  } catch (error) {
    if (version !== sessionVersion) return;
    showFailure(error, "배포 대상을 바꾸지 못했습니다.");
  } finally {
    if (version === sessionVersion) {
      app.switchingTarget = "";
      draw();
    }
  }
}

function setGitDialogBusy(busy) {
  savingGitSource = busy;
  for (const id of ["git-source-url", "git-source-branch", "git-source-subdir", "git-source-save", "git-source-cancel"]) {
    $(id).disabled = busy;
  }
}

function openGitSourceDialog() {
  if (app.busy || app.switchingTarget || !app.session?.address || app.session.mode !== "board") {
    draw();
    return;
  }
  const source = app.state?.source || app.session?.source;
  $("git-source-url").value = source?.kind === "git" ? source.url || "" : "";
  $("git-source-branch").value = source?.kind === "git" ? source.branch || "main" : "main";
  $("git-source-subdir").value = source?.kind === "git" ? source.subdir || "" : "";
  $("git-source-result").textContent = "";
  $("git-source-result").className = "small dim";
  setGitDialogBusy(false);
  $("git-source-dialog").showModal();
  $("git-source-url").focus();
}

async function submitGitSource(event) {
  event.preventDefault();
  if (savingGitSource || app.busy || app.switchingTarget || !app.session?.address) return;
  const url = $("git-source-url").value.trim();
  const branch = $("git-source-branch").value.trim() || "main";
  const subdir = $("git-source-subdir").value.trim();
  const version = sessionVersion;
  app.switchingTarget = "__git__";
  setGitDialogBusy(true);
  $("git-source-result").textContent = "원격 저장소를 확인하고 받는 중입니다. 처음에는 최대 45초 걸릴 수 있습니다.";
  $("git-source-result").className = "small dim";
  draw();
  try {
    const next = await api.setBoardSource(app.session.address, { kind: "git", url, branch, subdir });
    if (version !== sessionVersion) {
      if ($("git-source-dialog").open) $("git-source-dialog").close();
      return;
    }
    app.session = next;
    sourceCheckedAt = Date.now();
    if ($("git-source-dialog").open) $("git-source-dialog").close();
    settingsScreen.load();
    await Promise.all([refresh(), refreshBoard()]);
  } catch (error) {
    if (version !== sessionVersion) {
      if ($("git-source-dialog").open) $("git-source-dialog").close();
      return;
    }
    if (error.moved) {
      if ($("git-source-dialog").open) $("git-source-dialog").close();
      followOtherWindow(error.message);
      return;
    }
    const message = error.message || "외부 저장소를 설정하지 못했습니다.";
    if ($("git-source-dialog").open) {
      $("git-source-result").textContent = message;
      $("git-source-result").className = "small bad";
    } else {
      // 저장 중에 Esc를 두 번 눌러 창이 닫혔으면 화면 상단에 이유를 보여 준다
      drawJob({ running: false, ok: false, message });
    }
  } finally {
    setGitDialogBusy(false);
    if (version === sessionVersion) {
      app.switchingTarget = "";
      draw();
    }
  }
}

/** 지금 보드가 외부 Git 저장소를 쓰고 있으면 원격 브랜치를 새로 받아 새 커밋을 감지한다. */
async function checkExternalSource(force = false) {
  if (choosing() || paused() || app.session?.mode !== "board") return;
  const activeSource = app.state?.source || app.session?.source;
  if (activeSource?.kind !== "git") return;
  if (app.busy || app.switchingTarget || updateBanner.isRestarting()) return;
  if (!force && Date.now() - sourceCheckedAt < SOURCE_CHECK_GAP) return;
  if (checkingSource) {
    checkSourceAgain = true;  // A 보드를 확인하는 사이에 B 보드로 바뀌었으면 끝난 뒤 B를 한 번 더 확인한다
    return;
  }
  checkingSource = true;
  try {
    do {
      checkSourceAgain = false;
      if (choosing() || paused() || app.session?.mode !== "board") break;
      const currentSource = app.state?.source || app.session?.source;
      if (currentSource?.kind !== "git") break;
      if (app.busy || app.switchingTarget || updateBanner.isRestarting()) break;
      sourceCheckedAt = Date.now();
      const version = sessionVersion;
      const prevCommit = app.state?.latest?.commit;
      try {
        const result = await api.fetchBoardSource();
        if (version !== sessionVersion) continue;
        if (result?.external) {
          await refresh();
          if (version === sessionVersion && (result.latest?.commit !== prevCommit || !result.fetched)) {
            refreshBoard();
          }
        }
      } catch (error) {
        if (version === sessionVersion && error.moved) followOtherWindow("다른 창에서 보드를 바꿔서 이 창도 바뀌었습니다.");
      }
    } while (checkSourceAgain);
  } finally {
    checkingSource = false;
  }
}

async function changeMode(mode, password) {
  await start(() => api.startModeChange(mode, password));
  refreshBoard();  // 점검 결과도 새 모드로
}

/** 준비 마치기. 새 창에서 보드 비밀번호를 넣는 동안 보드에 묻지 않고 기다린다. */
async function prepareBoard() {
  if (app.busy) return;
  const say = text => drawJob({ running: true, steps: [text] });
  app.busy = true;
  draw();
  try {
    const result = await connect(app.session.address, "", say);
    drawJob({ running: false, ok: result.state === "done", message: result.state === "done" ? "준비를 마쳤습니다." : result.message });
  } catch (error) {
    drawJob({ running: false, ok: false, message: error.message || "준비하지 못했습니다." });
  }
  app.busy = false;
  await refresh();
  refreshBoard();
}

/** 보드의 홈 폴더를 노트북의 VS Code로 연다. */
async function openEditor() {
  if (app.busy) return;
  const version = sessionVersion;
  app.busy = true;
  draw();
  drawJob({ running: true, steps: ["VS Code를 여는 중입니다"] });
  try {
    await api.openEditor();
    if (version === sessionVersion) drawJob({ running: false, ok: true, message: EDITOR_OPENED });
  } catch (error) {
    if (version === sessionVersion) showFailure(error, "VS Code를 열지 못했습니다.");
  }
  app.busy = false;
  draw();
}

/** 연결하는 중에 화면을 새로 고쳤으면 끝날 때까지 이어서 보여 준다. */
async function resumeConnect() {
  const now = await api.loadConnect();
  if (!now.running) return;
  app.busy = true;
  draw();
  try {
    const result = await followConnect(text => drawJob({ running: true, steps: [text] }));
    drawJob({ running: false, ok: result.state === "done", message: result.message });
  } finally {
    app.busy = false;
  }
  await refresh();  // 첫 화면이었으면 새 보드로 넘어간다
  refreshBoard();
  if (location.hash === "#boards") boardsScreen.refresh();
}

/** 첫 화면, 예시, 내 보드 사이를 옮겼다. 옛 보드의 값은 버리고 새 보드로 다시 읽는다. */
function sessionChanged(session, targetHash = "#status") {
  sessionVersion += 1;
  sourceCheckedAt = 0;
  if ($("git-source-dialog").open) $("git-source-dialog").close();
  Object.assign(app, { session, state: null, board: null, offline: null, openedRun: null, switchingTarget: "" });
  $("job").hidden = true;
  if (session.mode !== "setup" && targetHash) location.hash = targetHash;
  connection.reset();
  boardScreen.resetCamera();
  draw();
  settingsScreen.load();
  refresh();
  refreshBoard();
  checkExternalSource(true);
}

// --- 시작 ---

let keepNotice = false;  // 앱이 스스로 화면을 옮기면서 띄운 안내는 그 한 번만 남긴다

// 개발용으로 켠 창을 구분한다. 정식 앱(8091)의 제목은 그대로 둔다. web.py가 그 제목으로 열린 창을 찾는다
if (location.port !== "8091") document.title += " (Dev)";

statusScreen.listen(act, changeTarget, openGitSourceDialog);
$("git-source-form").addEventListener("submit", submitGitSource);
$("git-source-cancel").addEventListener("click", () => { if (!savingGitSource) $("git-source-dialog").close(); });
$("git-source-dialog").addEventListener("cancel", event => { if (savingGitSource) event.preventDefault(); });
$("git-source-dialog").addEventListener("close", () => draw());
boardsScreen.listen({
  onSelect: session => sessionChanged(session, "#board"),  // 카드를 누르면 기존 보드 환경 상세 화면을 재활용한다
  onSession: session => {
    const changed = session.mode !== app.session?.mode || session.address !== app.session?.address || session.paused !== app.session?.paused;
    if (changed) sessionChanged(session, session.mode === "setup" ? "" : "#boards");
    else {
      app.session = session;
      if (!app.busy) $("job").hidden = true;  // 이 창에서 삭제하는 사이에 refresh가 먼저 알아채고 "다른 창에서"라고 알렸을 수 있다
      header.draw(app);
      settingsScreen.load();
    }
  },
  onNotice: message => drawJob({ running: false, ok: false, message }),
});
$("trouble-connection").addEventListener("click", async () => {
  $("trouble-connection").disabled = true;
  try {
    sessionChanged(await api.setConnected(app.session.address, paused()), "");
  } catch (error) {
    drawJob({ running: false, ok: false, message: error.message || "바꾸지 못했습니다." });
  } finally {
    $("trouble-connection").disabled = false;
  }
});
boardScreen.listen({ onMode: changeMode, onRecheck: refreshBoard, onPrepare: prepareBoard, onEditor: openEditor });
runScreen.listen({ onAgain: openRun, onAsk: () => askScreen.open(app.openedRun), onDelete: deleteOpenedRun });
askScreen.listen();
measureScreen.listen(() => api.openLab().catch(error => showFailure(error, "실험실을 열지 못했습니다.")));
header.listen(sessionChanged);
setupScreen.listen((session, notice) => {
  if (!notice) return sessionChanged(session);
  keepNotice = location.hash !== "#board";
  sessionChanged(session, "#board");  // 남은 일과 '준비 마치기'가 있는 화면
  drawJob({ running: false, ok: false, message: notice });
});
helpScreen.listen(() => app);
settingsScreen.listen(() => app, openGitSourceDialog);
updateBanner.listen(() => { if (!app.busy) refresh(); });  // 배포할 버전도 새로 받은 main으로
setInterval(() => checkExternalSource(true), SOURCE_CHECK_EVERY);
addEventListener("focus", () => checkExternalSource(false));  // 팀 저장소에 머지하고 돌아왔을 때
addEventListener("hashchange", () => {
  if (!app.busy && !keepNotice) $("job").hidden = true;  // 끝난 일의 결과를 다른 화면까지 끌고 가지 않는다
  keepNotice = false;
  showScreen();
  if (location.hash === "#boards") boardsScreen.refresh();
  openRun();
  scrollTo(0, 0);
});
addEventListener("beforeunload", event => { if (app.busy && app.state) event.preventDefault(); });  // 작업 중에 닫으면 한 번 묻는다
document.addEventListener("visibilitychange", () => {
  if (!app.busy && !document.hidden) {
    refresh();
    refreshBoard();
  }
});

api.watch(() => app.session?.mode === "setup" ? "" : app.session?.address);
app.connection = api.stayConnected();  // 들고 있지 않으면 브라우저가 치울 수 있고, 그러면 web.py가 꺼진다
api.loadSession().then(session => {
  app.session = session;
  if (!location.hash && session.mode !== "setup") location.hash = "#boards";
  follow().then(resumeConnect).then(() => checkExternalSource(true)).catch(() => {});  // 새로 고쳐도 진행 중인 작업을 이어서 보여 준다
  refreshBoard();
  if (location.hash === "#boards") boardsScreen.refresh();
}, () => follow());
(async function poll() {
  for (;;) {
    // 물어볼 때마다 보드의 CPU를 쓴다. 정상일 때는 덜 자주 묻는다
    await new Promise(resolve => setTimeout(resolve, app.state?.level === "ok" && !app.offline ? 15000 : 5000));
    if (!app.busy && !document.hidden && !updateBanner.isRestarting()) await refresh();
  }
})();
