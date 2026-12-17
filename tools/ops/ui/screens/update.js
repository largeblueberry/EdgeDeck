// 새 버전 알림: main을 쓰는 사람에게만 나온다. 누르면 받고 web.py가 다시 켜진다.
import { findUpdate, serverStarted, startUpdate } from "../api.js";
import { $ } from "../parts.js";

const CHECK_EVERY = 10 * 60 * 1000, CHECK_GAP = 30 * 1000;
let restarting = false, checkedAt = 0, onChecked;

/** 다시 켜지는 동안 "꺼졌습니다"라고 알리지 않게 한다. */
export const isRestarting = () => restarting;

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
  const count = found.new.length;
  $("update").hidden = !count;
  $("update-title").textContent = `새 버전이 있습니다 (변경 ${count}개)`;
  $("update-about").textContent = found.blocked || found.new.slice(0, 3).join("\n") + (count > 3 ? `\n외 ${count - 3}개` : "");
  $("update-start").hidden = Boolean(found.blocked);
}

async function start() {
  $("update-start").disabled = true;
  restarting = true;
  $("update-title").textContent = "새 버전을 받는 중입니다";
  try {
    const before = await serverStarted();
    await startUpdate();
    $("update-title").textContent = "다시 켜는 중입니다";
    for (let i = 0; i < 60; i++) {  // 하던 배포가 있으면 예전 프로그램이 그것을 마치고 꺼진다
      const now = await serverStarted();
      if (now && now !== before) return location.reload();
      await new Promise(resolve => setTimeout(resolve, 1000));
    }
    $("update-title").textContent = "받았습니다. 이 창을 닫고 Jetson Ops를 다시 열어 주세요.";
  } catch (error) {
    restarting = false;
    $("update-title").textContent = "업데이트하지 못했습니다";
    $("update-about").textContent = error.message;
    $("update-start").disabled = false;
  }
}
