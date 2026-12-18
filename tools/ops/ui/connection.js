// 보드와 연결이 언제 끊겼고 언제 돌아왔는지. 노트북에서만 세므로 보드에 부담이 없다.
import { $, duration, line } from "./parts.js";

const KEEP = 5;
const clock = time => new Date(time).toLocaleTimeString("ko-KR", { hour12: false });
let lastRun = null;      // 마지막으로 답했을 때 돌고 있던 실행의 번호. 멈춰 있었으면 null
let answeredAt = null;  // 마지막으로 답한 때
let failedAt = null;    // 답이 없는 것을 처음 안 때. 이어져 있으면 null
const breaks = [];      // 이 창을 연 뒤 끊겼던 때, 새것부터

/** 다른 보드로 바꿨다. 옛 보드의 끊김 기록은 새 보드와 상관없다. */
export function reset() {
  lastRun = answeredAt = failedAt = null;
  breaks.length = 0;
  draw();
}

export function answered(state) {
  const now = Date.now(), run = state.runs[0]?.live ? state.runs[0].run : null;
  if (failedAt !== null && answeredAt !== null) {
    breaks.unshift({ from: answeredAt, to: now, meanwhile: compare(lastRun, run) });
    breaks.length = Math.min(breaks.length, KEEP);
  }
  lastRun = run;
  answeredAt = now;
  failedAt = null;
  draw();
}

/** 시각이 아니라 실행 번호로 본다. 보드와 노트북의 시계는 다르다. */
function compare(before, after) {
  if (before && before === after) return "보드 프로그램은 그동안 계속 돌았습니다.";
  if (before) return "보드 프로그램이 멈췄거나 다시 시작했습니다. 실행 기록에서 이유를 확인하세요.";
  return after ? "멈춰 있던 보드 프로그램이 그사이에 시작했습니다." : "보드 프로그램은 끊기기 전부터 멈춰 있었습니다.";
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
  $("breaks").replaceChildren(...breaks.map(({ from, to, meanwhile }) => {
    const li = document.createElement("li"), text = document.createElement("div");
    text.append(line(`${clock(from)} ~ ${clock(to)}, ${duration((to - from) / 1000)}`),
      line(meanwhile, "small dim"));
    li.append(text);
    return li;
  }));
}

setInterval(() => { if (failedAt !== null) draw(); }, 1000);
