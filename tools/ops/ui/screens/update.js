// 새 버전 알림: main을 쓰는 사람에게만 나온다. 누르면 받고 web.py가 다시 켜진다.
import { findUpdate, serverStarted, startUpdate } from "../api.js";
import { $, updateTitle } from "../parts.js";

const CHECK_EVERY = 10 * 60 * 1000, CHECK_GAP = 30 * 1000;
let restarting = false, checkedAt = 0, onChecked;

/** 다시 켜지는 동안 "꺼졌습니다"라고 알리지 않게 한다. */
export const isRestarting = () => restarting;
export const markRestarting = () => { restarting = true; };

export function listen(whenChecked) {
  onChecked = whenChecked;
  $("update-start").addEventListener("click", start);
  check();
  setInterval(check, CHECK_EVERY);
  addEventListener("focus", () => { if (Date.now() - checkedAt > CHECK_GAP) check(); });  // GitHub에서 합치고 돌아왔을 때
}

async function check() {
  if (restarting) return;
  checkedAt = Date.now();
  const found = await findUpdate().catch(() => null);
  if (!found || restarting) return;
  onChecked();
  show(found);
}

/** 확인한 결과로 위쪽 띠를 그린다. 설정 화면에서 확인했을 때도 쓴다. 확인하지 못했으면 있던 띠를 그대로 둔다. */
export function show(found) {
  if (!found.checked || restarting) return;
  const count = found.new.length;
  $("update").hidden = !count;
  $("update-title").textContent = updateTitle(found);
  $("update-about").textContent = found.blocked || found.new.slice(0, 3).join("\n") + (count > 3 ? `\n외 ${count - 3}개` : "");
  $("update-start").hidden = Boolean(found.blocked);
}

/** 앱이 다시 켜질 때까지 기다렸다가 화면을 새로 연다. 그동안 "꺼졌습니다"라고 알리지 않는다. 다시 켜졌으면 true. */
export async function waitForRestart(before) {
  restarting = true;
  for (let i = 0; i < 60; i++) {  // 하던 배포가 있으면 예전 프로그램이 그것을 마치고 꺼진다
    const now = await serverStarted();
    if (now && now !== before) {
      location.reload();
      return true;
    }
    await new Promise(resolve => setTimeout(resolve, 1000));
  }
  return false;
}

async function start() {
  $("update-start").disabled = true;
  restarting = true;
  $("update-title").textContent = "새 버전을 받는 중입니다";
  try {
    const before = await serverStarted();
    await startUpdate();
    $("update-title").textContent = "다시 켜는 중입니다";
    if (await waitForRestart(before)) return;
    $("update-title").textContent = "받았습니다. 이 창을 닫고 Jetson Ops를 다시 열어 주세요.";
  } catch (error) {
    restarting = false;
    $("update-title").textContent = "업데이트하지 못했습니다";
    $("update-about").textContent = error.message;
    $("update-start").disabled = false;
  }
}
