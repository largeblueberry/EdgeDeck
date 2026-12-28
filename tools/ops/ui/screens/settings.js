// 설정: 이 앱의 버전과 새 버전, 보드 주소와 터미널. 보드에 연결되지 않아도 열린다.
import { changeSession, findUpdate, loadSettings, openTerminal } from "../api.js";
import { $, pair, updateTitle } from "../parts.js";
import { show as showUpdate } from "./update.js";

let readApp, onSessionChanged, settings = null;

/** onChanged(session): 주소를 바꾸면 새 보드로 화면을 다시 읽는다. */
export function listen(getApp, onChanged) {
  readApp = getApp;
  onSessionChanged = onChanged;
  $("update-check").addEventListener("click", checkUpdate);
  $("terminal").addEventListener("click", startTerminal);
  $("address-form").addEventListener("submit", saveAddress);
  addEventListener("hashchange", draw);
  load();
}

/** 세션이 바뀌면 주소 칸과 보드 정보를 새로 읽는다. */
export async function load() {
  $("address-result").textContent = "";
  try {
    settings = await loadSettings();
  } catch {
    settings = null;
  }
  draw();
}

function draw() {
  if (location.hash !== "#settings") return;
  const app = settings?.app;
  $("app-facts").replaceChildren(
    pair("버전", app ? `${app.number} (${app.commit})` : "모름"),
    pair("받는 곳", !app ? "모름" : app.branch === "main" ? "main (나눠 주는 버전)" : `${app.branch} 브랜치 (개발용, 자동 업데이트 안 함)`),
  );
  const demo = settings?.mode === "demo" || readApp().session?.mode === "demo";
  $("board-facts").replaceChildren(pair("주소", demo ? "예시 보드 (연결 안 함)" : settings?.address || "모름"));
  if (document.activeElement !== $("address")) $("address").value = demo ? "" : settings?.address || "";
  const paused = Boolean(settings?.paused);
  $("terminal").disabled = !settings || demo || paused;
  $("terminal-about").textContent = demo ? "예시 화면에서는 열 수 없습니다."
    : paused ? "연결을 해제한 보드입니다. 보드 현황에서 '다시 연결'을 누르면 열 수 있습니다."
    : `${settings?.terminal ?? "터미널"} 창에서 보드에 접속합니다. 창을 닫아도 보드 프로그램에는 영향이 없습니다.`;
}

async function saveAddress(event) {
  event.preventDefault();
  const address = $("address").value.trim();
  $("address-save").disabled = true;
  $("address-result").className = "small";
  $("address-result").textContent = "저장하는 중입니다.";
  try {
    onSessionChanged(await changeSession("board", address));
    $("address-result").textContent = `${address}(으)로 바꿨습니다.`;
  } catch (error) {
    $("address-result").className = "small bad";
    $("address-result").textContent = error.message || "바꾸지 못했습니다.";
  } finally {
    $("address-save").disabled = false;
  }
}

async function checkUpdate() {
  $("update-check").disabled = true;
  $("update-check-about").textContent = "GitHub에서 확인하는 중입니다.";
  try {
    const found = await findUpdate();
    const count = found.new.length;
    showUpdate(found);  // 업데이트 버튼은 위쪽 띠에 있다
    $("update-check-about").textContent = !found.checked ? "GitHub에 연결하지 못해 확인하지 못했습니다. 인터넷 연결을 확인하세요."
      : settings?.app.branch !== "main" ? "개발용 브랜치라 자동으로 받지 않습니다."
      : found.blocked || (count ? `${updateTitle(found)} 화면 위의 '업데이트'를 누르세요.` : "최신 버전입니다.");
  } catch {
    $("update-check-about").textContent = "확인하지 못했습니다. 인터넷 연결을 확인하세요.";
  } finally {
    $("update-check").disabled = false;
  }
}

async function startTerminal() {
  try {
    await openTerminal();
    $("terminal-about").textContent = "새 창을 열었습니다. 처음 접속하는 보드면 yes를 입력하고, 비밀번호를 물으면 보드 비밀번호를 넣으세요.";
  } catch (error) {
    $("terminal-about").textContent = error.message || "터미널을 열지 못했습니다.";
  }
}
