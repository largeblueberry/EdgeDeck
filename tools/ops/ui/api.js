// 노트북에서 도는 web.py와 주고받는다. 보드와 직접 통신하지 않는다.

/** web.py가 꺼져서 답이 없을 때. 보드에 연결하지 못한 것과 구분한다. */
export class AppClosed extends Error {}

async function call(path, options) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new AppClosed();
  }
  const body = await response.json();
  // paused: 사용자가 연결을 해제한 보드다.
  // setup: 아직 보드를 고르지 않았다(첫 화면). 보드에 연결하지 못한 것과 다르다
  if (!response.ok) throw Object.assign(new Error(body.error), { status: response.status, setup: Boolean(body.setup), paused: Boolean(body.paused) });
  return body;
}

// X-Ops는 다른 웹사이트가 몰래 보낸 요청이 아니라는 표시다
const post = (path, body) => call(path, { method: "POST", headers: { "X-Ops": "1" }, body: body && JSON.stringify(body) });

export const loadState = () => call("/api/state");
export const loadRun = run => call("/api/run/" + run);
export const deleteRun = run => post("/api/delete-run", { run });
export const loadBoard = () => call("/api/board");
export const loadHelp = () => call("/api/help");
export const findUpdate = () => call("/api/update");
export const startUpdate = () => post("/api/update");
/** 켤 때마다 달라지는 값. 꺼져 있으면 null. */
export const serverStarted = () => call("/api/name").then(body => body.started, () => null);
export const loadJob = () => call("/api/job");
export const startAction = (action, commit) => post("/api/do/" + action, { commit });
export const startModeChange = (mode, password) => post("/api/mode", { mode, password });
export const prepareQuestion = run => call("/api/ask/" + run);
export const askInTerminal = (tool, run, text) => post("/api/ask", { tool, run, text });
export const openLab = () => post("/api/open-lab");
export const loadSettings = () => call("/api/settings");
export const openTerminal = () => post("/api/terminal");
export const openEditor = () => post("/api/editor");
/** 지금 무엇을 보고 있나: { mode: "setup" | "demo" | "board", board, address } */
export const loadSession = () => call("/api/session");
/** 등록된 보드 전체의 가벼운 연결 상태 목록. */
export const loadBoards = () => call("/api/boards");
/** 연결을 시작한다. 보드는 성공한 뒤에 목록에 들어간다. 진행은 loadConnect로 본다: { running, state, address, message } */
export const startConnect = (address, label = "") => post("/api/connect", { address, label });
export const loadConnect = () => call("/api/connect");
export const removeBoard = address => post("/api/boards/remove", { address });
/** 보드를 목록에 둔 채 연결을 해제하거나 다시 연결한다. 해제한 보드에는 앱이 접속하지 않는다. */
export const setConnected = (address, connected) => post("/api/boards/connection", { address, connected: connected ? "true" : "" });
export const checkCamera = () => post("/api/camera");
/** 첫 화면, 예시, 내 보드 사이를 옮긴다. 프로그램은 다시 켜지지 않는다. address는 mode가 "board"일 때만. */
export const changeSession = (mode, address = "") => post("/api/session", { mode, address });
export const logAddress = run => "/api/log/" + run;

/** 이 연결이 끊기면 web.py는 화면이 닫힌 것으로 알고 꺼진다. */
export const stayConnected = () => new EventSource("/api/open");
