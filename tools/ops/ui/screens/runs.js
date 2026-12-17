// 실행 기록: 왜 멈췄나, 이 앱에서 무엇을 했나.
import { logAddress } from "../api.js";
import { $, commitText, duration, line, when } from "../parts.js";

const DONE = { deploy: "배포", rollback: "되돌리기", start: "다시 시작", stop: "멈춤", mode: "전원 모드 변경" };
const opened = new Set();  // 새로 그려도 펼쳐 둔 것은 펼친 채로 둔다

export function draw(state) {
  fill($("run-list"), state.runs.map(runRow));
  fill($("history"), state.history.map(actionRow));
}

function fill(list, rows) {
  list.replaceChildren(...rows);
  if (!rows.length) list.append(line("아직 없습니다.", "dim"));
}

function row(ts, ...contents) {
  const li = document.createElement("li"), what = document.createElement("div");
  what.append(...contents.filter(Boolean));
  li.append(line(when(ts), "small dim"), what);
  return li;
}

function runRow(run) {
  const about = run.about && line(`${commitText(run.about)} · ${duration(run.seconds)} 동안 실행`, "small dim");
  if (run.live) return row(run.started_ts, line("지금 돌고 있습니다", "ok"), about, evidence(run));
  const { title, certain, level, why, todo } = run.ended;
  return row(run.started_ts, line(title + (certain ? "" : " (짐작)"), level === "bad" ? "bad" : ""), about,
    line(why), todo && line("할 일: " + todo), evidence(run));
}

function evidence(run) {
  const details = document.createElement("details"), summary = document.createElement("summary"), link = document.createElement("a");
  summary.textContent = "근거 보기";
  details.open = opened.has(run.run);
  details.addEventListener("toggle", () => opened[details.open ? "add" : "delete"](run.run));
  link.href = logAddress(run.run);
  link.download = "";
  link.textContent = "기록 전체 받기";
  link.className = "small";
  details.append(summary, ...(run.ended?.evidence ?? []).map(text => line(text, "small")),
    ...facts(run).map(text => line(text, "small dim")), link);
  return details;
}

function facts(run) {
  const texts = [`처리 ${run.frames}장, 놓침 ${run.skipped}장`, `마지막 기록 ${when(run.last_ts)} (${run.last_event})`];
  if (run.mean_ms !== null) texts.push(`마지막 ${Math.round(run.window_seconds)}초: 평균 ${run.mean_ms.toFixed(1)} ms, p99 ${run.p99_ms.toFixed(1)} ms`);
  if (run.temp_c !== null) texts.push(`온도 최고 ${run.temp_c} °C, 남은 메모리 최저 ${run.mem_free_mb} MB`);
  if (run.power_mode) texts.push(`전원 모드 ${run.power_mode}`);
  return texts;
}

function actionRow(entry) {
  const failed = entry.ok ? [] : [
    line(entry.restored ? `이전 버전 ${entry.restored.slice(0, 7)}(으)로 돌아왔습니다.` : "프로그램을 멈췄습니다."),
    line(`${entry.meaning} ${entry.todo}`), line("원문: " + entry.reason, "small dim"),
  ];
  return row(entry.ts, line(`${DONE[entry.action]} ${entry.ok ? "성공" : "실패"}`, entry.ok ? "" : "bad"),
    entry.mode && line(`${entry.mode}로 바꿈`), entry.about && line(commitText(entry.about), "small dim"), ...failed);
}
