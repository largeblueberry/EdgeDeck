// 실행 기록: 지난 실행 목록과 이 앱에서 한 일. 하나를 누르면 run.js가 자세히 보여 준다.
import { $, commitLine, duration, line, when } from "../parts.js";

const DONE = { deploy: "배포", rollback: "되돌리기", start: "다시 시작", stop: "멈춤", mode: "전원 모드 변경" };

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
  const missed = run.skipped_after_warmup;
  const about = run.about && commitLine(run.about);
  const facts = line(`${duration(run.seconds)} 동안 실행`, "small");
  if (missed > 0) {
    const misses = document.createElement("span");
    misses.className = "bad";
    misses.textContent = ` · ${missed}장 놓침`;
    facts.append(misses);
  }
  const link = document.createElement("a");
  link.href = "#run/" + run.run;
  link.textContent = "무슨 일이 있었나 보기";
  if (run.live) return row(run.started_ts, line("지금 돌고 있습니다", "title ok"), facts, about, link);
  const { title, level, why, todo } = run.ended;
  return row(run.started_ts, line(title, "title" + (level === "bad" ? " bad" : "")), facts,
    level === "bad" && line(why, "small"), level === "bad" && todo && line("할 일: " + todo, "small"), about, link);
}

function actionRow(entry) {
  const failed = entry.ok ? [] : [
    line(entry.restored ? `${entry.action === "rollback" ? "원래" : "이전"} 버전 ${entry.restored.slice(0, 7)}(으)로 돌아왔습니다.` : "프로그램을 멈췄습니다."),
    line(`${entry.meaning} ${entry.todo}`), line("원문: " + entry.reason, "small dim"),
  ];
  return row(entry.ts, line(`${DONE[entry.action]} ${entry.ok ? "성공" : "실패"}`, "title" + (entry.ok ? "" : " bad")),
    entry.mode && line(`${entry.mode}로 바꿈`), ...failed, entry.about && commitLine(entry.about));
}
