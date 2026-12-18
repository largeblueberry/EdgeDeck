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
  if (!response.ok) throw Object.assign(new Error(body.error), { status: response.status });
  return body;
}

// X-Ops는 다른 웹사이트가 몰래 보낸 요청이 아니라는 표시다
const post = (path, body) => call(path, { method: "POST", headers: { "X-Ops": "1" }, body: body && JSON.stringify(body) });

export const loadState = () => call("/api/state");
export const loadRun = run => call("/api/run/" + run);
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
export const changeAddress = address => post("/api/address", { address });
export const backToFirstScreen = () => post("/api/first-screen");
/** 지금 이 주소에서 답하는 프로그램의 이름. 첫 화면이면 "jetson-ops-start". 꺼져 있으면 null. */
export const appName = () => call("/api/name").then(body => body.name, () => null);
export const logAddress = run => "/api/log/" + run;

/** 이 연결이 끊기면 web.py는 화면이 닫힌 것으로 알고 꺼진다. */
export const stayConnected = () => new EventSource("/api/open");
