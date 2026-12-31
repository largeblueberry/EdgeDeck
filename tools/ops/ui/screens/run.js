// 실행 하나: 도는 동안 무슨 일이 있었나. 판정과 문장은 analyze.py가 만든다.
import { logAddress } from "../api.js";
import { clock, endingChart, speedChart } from "../chart.js";
import { $, commitTextWithTarget, line, pair, when } from "../parts.js";

let shown = null;  // 저장할 보고서의 파일 이름과 삭제 가능 여부에 쓴다
let loaded = false;  // 분석이 끝난 화면인지. 실패 화면에서 삭제가 실패해도 저장 버튼을 열지 않게 한다

const cannotDeleteReason = run => !run ? ""
  : run.live ? "지금 돌고 있는 실행 기록은 지울 수 없습니다."
  : run.latest ? "가장 최근 실행 기록은 현재 멈춤 상태의 근거라 지울 수 없습니다."
  : "";

export function listen({ onAgain, onAsk, onDelete }) {
  $("run-ask").addEventListener("click", onAsk);
  $("run-again").addEventListener("click", onAgain);
  $("run-delete").addEventListener("click", onDelete);
  $("run-save").addEventListener("click", save);
}

export function drawLoading(run = null) {
  shown = run;
  loaded = false;
  $("run-delete").textContent = "기록 삭제";
  $("run-delete").title = "";
  $("run-save").disabled = $("run-ask").disabled = $("run-again").disabled = $("run-delete").disabled = true;
  $("run-report").replaceChildren(heading("기록을 받아 분석하는 중입니다"));
  $("run-raw").replaceChildren();
}

export function drawFailure(message) {
  loaded = false;
  const blocked = cannotDeleteReason(shown);
  $("run-again").hidden = $("run-again").disabled = false;
  $("run-delete").disabled = !shown || Boolean(blocked);
  $("run-delete").title = blocked;
  $("run-report").replaceChildren(heading("분석하지 못했습니다", "bad"), line(message));
}

export function drawDeleting(deleting) {
  const blocked = cannotDeleteReason(shown);
  $("run-delete").textContent = deleting ? "지우는 중…" : "기록 삭제";
  $("run-delete").disabled = deleting || !shown || Boolean(blocked);
  if (deleting) $("run-save").disabled = $("run-ask").disabled = $("run-again").disabled = true;
  else {
    $("run-again").disabled = false;
    $("run-save").disabled = $("run-ask").disabled = !loaded;
  }
}

/** run은 실행 목록의 한 줄, report는 전체를 분석한 결과. 추론 전에 끝났거나 추론이 아닌 프로그램이면 report가 없다. */
export function draw(run, report) {
  shown = run;
  loaded = true;
  const blocked = cannotDeleteReason(run);
  $("run-again").hidden = !run.live;  // 끝난 실행은 다시 분석해도 같다
  $("run-again").disabled = false;
  $("run-delete").textContent = "기록 삭제";
  $("run-delete").disabled = Boolean(blocked);
  $("run-delete").title = blocked;
  $("run-save").disabled = $("run-ask").disabled = false;
  const about = `${run.about ? commitTextWithTarget(run.about) : "버전 모름"}, ${when(run.started_ts)}에 시작`;
  const parts = report?.ending ? broken(run, report, about) : report
    ? [heading(report.title, report.level === "idle" ? "" : report.level), ...(report.detail ? [line(report.detail)] : []), line(about, "dim"),
      panel("속도", speedChart(report)), panel("눈여겨볼 때", moments(report)), panel("기록에 없는 것", missing(report))]
    : [heading(run.fps ? "추론을 시작하기 전에 끝났습니다" : "속도 기록이 없는 실행입니다"), line(about, "dim")];
  if (!report?.ending) parts.push(panel(run.live ? "지금" : "멈춘 이유", ending(run, report)));
  if (report) parts.push(panel("전체 요약", facts(report)));
  $("run-report").replaceChildren(...parts);

  const link = document.createElement("a");
  link.href = logAddress(run.run);
  link.download = "";
  link.textContent = "원본 데이터 받기";
  $("run-raw").replaceChildren(link, ` 스크립트로 직접 분석할 때만 필요합니다. 한 줄에 사건 하나씩 적힌 글자 파일을 압축한 것입니다(.jsonl.gz).`);
}

/** 비정상으로 멈춘 실행. 결론, 멈추기 전 1분, 근거, 나머지 순서로 보여 준다. */
function broken(run, report, about) {
  const { title, why, todo } = run.ended, whole = document.createElement("div");
  whole.append(line(`${report.title}. ${report.detail}`), speedChart(report));
  return [heading(title, "bad"), line(why), ...(todo ? [line("할 일: " + todo)] : []), line(about, "dim"),
    panel(`멈추기 전 ${report.ending.seconds}초`, endingChart(report.ending)), evidence(report.ending),
    panel("기록에 없는 것", missing(report)), panel("도는 동안의 속도", whole), panel("눈여겨볼 때", moments(report))];
}

const exact = ts => new Date(ts * 1000).toTimeString().slice(0, 8);  // 20:15:08

/** 수만 줄에서 고른 근거. 저장한 보고서에서도 펼 수 있게 원문은 스크립트 없이 열린다. */
function evidence({ lines, total }) {
  const box = document.createElement("div"), head = document.createElement("div"), title = document.createElement("h2"), copy = document.createElement("button");
  const list = document.createElement("ol"), raw = document.createElement("details"), summary = document.createElement("summary"), original = document.createElement("pre");
  const decisive = lines.some(item => item.level === "key");
  box.className = "panel evidence";
  title.textContent = "근거";
  copy.textContent = "복사";
  head.className = "head";
  head.append(title, copy);
  for (const { ts, who, text, level, hidden } of lines) {
    if (hidden) list.append(row("gap", "", "", `⋯ 기록 ${hidden.toLocaleString()}줄 줄임`));
    list.append(row(level === "key" ? "decisive" : level, exact(ts), who, text));
  }
  original.textContent = lines.map(item => `${exact(item.ts)}  ${item.who}  ${item.raw || item.text + " (기록의 간격으로 셈함)"}`).join("\n");
  summary.textContent = "원문 보기";
  raw.append(summary, original);
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(`${title.textContent}\n${lines.map(item => `${exact(item.ts)}  ${item.who}  ${item.text}`).join("\n")}\n\n원문\n${original.textContent}`);
      copy.textContent = "복사했습니다";
    } catch {
      raw.open = true;  // 직접 골라 복사할 수 있게 펴 준다
      copy.textContent = "복사하지 못함";
    }
  });
  box.append(head, list, line(`${decisive ? "빨간 줄이 이렇게 판단한 근거입니다." : "멈춘 이유를 직접 알려 주는 기록은 없습니다."} 전체 ${total.toLocaleString()}줄에서 ${lines.length}줄을 골랐습니다.`, "small dim"), raw);
  return box;
}

function row(level, ...cells) {
  const li = document.createElement("li");
  li.className = level;
  li.append(...cells.map(text => { const span = document.createElement("span"); span.textContent = text; return span; }));
  return li;
}

function heading(text, className = "") {
  const h1 = document.createElement("h1");
  h1.textContent = text;
  h1.className = className;
  return h1;
}

function panel(title, content) {
  const section = document.createElement("div"), h2 = document.createElement("h2");
  section.className = "panel";
  h2.textContent = title;
  section.append(h2, content);
  return section;
}

function moments(report) {
  const list = document.createElement("ul");
  list.className = "log";
  for (const moment of report.moments) {
    const li = document.createElement("li"), what = document.createElement("div");
    what.append(line(moment.title, moment.level === "bad" ? "bad" : ""), line(moment.detail, "small"), ...(moment.why ? [line(moment.why, "small dim")] : []));
    const from = clock(moment.ts), to = moment.end_ts && clock(moment.end_ts);
    li.append(line(to && to !== from ? `${from}~${to}` : from, "small dim"), what);
    list.append(li);
  }
  if (!report.moments.length) list.append(line("속도가 눈에 띄게 변한 때가 없습니다.", "dim"));
  return list;
}

function missing(report) {
  const box = document.createElement("div");
  box.append(line(report.missing.join(", ")), line("원인이 여기에 있으면 이 화면만으로는 알 수 없습니다.", "small dim"));
  return box;
}

function ending(run, report) {
  const box = document.createElement("div");
  if (run.live) {
    box.append(line("아직 돌고 있습니다.", "ok"));
    if (report) box.append(line(`${clock(report.ended_ts)}까지의 기록을 분석했습니다.`, "small dim"));
    return box;
  }
  const { title, level, why, todo, evidence } = run.ended;
  box.append(line(title, level === "bad" ? "bad" : ""), line(why));
  if (todo) box.append(line("할 일: " + todo));
  for (const text of evidence) box.append(line("근거: " + text, "small dim"));
  return box;
}

function facts(report) {
  const list = document.createElement("dl");
  list.className = "facts";
  list.append(...report.facts.map(([name, value]) => pair(name, value)));
  return list;
}

/** 화면의 내용을 파일 하나로 저장한다. 인터넷이나 이 앱 없이도 열린다. */
async function save() {
  const style = await (await fetch("/style.css")).text();
  const report = $("run-report").cloneNode(true);
  for (const element of report.querySelectorAll(".tip, .cursor, button")) element.remove();
  const html = `<!DOCTYPE html>\n<html lang="ko">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n`
    + `<title>실행 보고서 ${shown.run}</title>\n<style>\n${style}</style>\n</head>\n<body class="report">\n<main>${report.innerHTML}</main>\n</body>\n</html>\n`;
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([html], { type: "text/html" }));
  link.download = `실행보고서_${shown.run}_${(shown.release || "").slice(0, 7)}.html`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}
