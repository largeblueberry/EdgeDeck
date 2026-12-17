// 보드와 연결이 언제 끊겼고 언제 돌아왔는지. 노트북에서만 세므로 보드에 부담이 없다.
import { $, duration, line } from "./parts.js";

const KEEP = 5;
const clock = time => new Date(time).toLocaleTimeString("ko-KR", { hour12: false });
let answeredAt = null;  // 마지막으로 답한 때
let failedAt = null;    // 답이 없는 것을 처음 안 때. 이어져 있으면 null
const breaks = [];      // 이 창을 연 뒤 끊겼던 때, 새것부터

export function answered(state) {
  const now = Date.now();
  if (failedAt !== null && answeredAt !== null) {
    const run = state.runs[0];
    const kept = state.running && run?.live && run.started_ts * 1000 < answeredAt;  // 같은 실행이 그대로 돌고 있다
    breaks.unshift({ from: answeredAt, to: now, kept });
    breaks.length = Math.min(breaks.length, KEEP);
  }
  answeredAt = now;
  failedAt = null;
  draw();
}

export function failed() {
  failedAt ??= Date.now();
  draw();
}

/** 확인은 몇 초마다 하므로 정확히 끊긴 순간은 모른다. 마지막으로 답한 때를 말한다. */
function draw() {
  const lost = failedAt !== null;
  $("lost").hidden = !lost;
  if (lost) {
    $("lost").textContent = answeredAt === null ? `${clock(failedAt)}부터 연결을 시도하고 있습니다.`
      : `${clock(answeredAt)}에 마지막으로 답했습니다. ${duration((Date.now() - answeredAt) / 1000)}째 답이 없습니다.`;
  }
  $("breaks-panel").hidden = !breaks.length;
  $("breaks").replaceChildren(...breaks.map(({ from, to, kept }) => {
    const li = document.createElement("li"), text = document.createElement("div");
    text.append(line(`${clock(from)} ~ ${clock(to)}, ${duration((to - from) / 1000)}`),
      line(kept ? "보드 프로그램은 그동안 계속 돌았습니다." : "보드 프로그램이 멈췄거나 다시 시작했습니다. 실행 기록에서 이유를 확인하세요.", "small dim"));
    li.append(text);
    return li;
  }));
}

setInterval(() => { if (failedAt !== null) draw(); }, 1000);
