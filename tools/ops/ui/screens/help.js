// 도움말과 의견. 보드에 연결되지 않아도 열린다. 의견은 어디로도 자동으로 보내지 않는다.
import { loadHelp } from "../api.js";
import { $, line } from "../parts.js";

const MAX_ADDRESS = 6000;  // 주소가 너무 길면 GitHub가 열지 못한다
let help = { version: "모름", home: "" }, readApp;

export function listen(getApp) {
  readApp = getApp;
  $("opinion-copy").addEventListener("click", copy);
  $("opinion-github").addEventListener("click", openGithub);
  addEventListener("hashchange", drawFacts);
  load();
}

async function load() {
  try {
    help = await loadHelp();
    $("faq").replaceChildren(...help.faq.map(({ question, answer }) => {
      const details = document.createElement("details"), summary = document.createElement("summary");
      summary.textContent = question;
      details.append(summary, line(answer));
      return details;
    }));
  } catch {
    $("faq").replaceChildren(line("도움말을 읽지 못했습니다.", "bad"));
  }
  drawFacts();
}

/** 보드 이름, 주소, 계정은 넣지 않는다. */
function drawFacts() {
  const { board, state, offline } = readApp();
  const found = (board?.versions ?? []).filter(item => ["모델", "운영체제", "JetPack", "TensorRT"].includes(item.name));
  $("opinion-facts").textContent = [
    `앱 버전: ${help.version}`,
    ...found.map(item => `${item.name}: ${item.value ?? "설치되지 않음"}`),
    `보드: ${offline ? offline.title : state?.title ?? "확인 중"}`,
  ].join("\n");
}

function write() {
  const text = $("opinion-text").value.trim();
  if (!text) {
    say("하고 싶은 말을 먼저 적어 주세요.", "bad");
    $("opinion-text").focus();
    return null;
  }
  drawFacts();
  return `${text}\n\n---\n${$("opinion-facts").textContent}`;
}

function say(text, className) {
  $("opinion-result").textContent = text;
  $("opinion-result").className = className;
}

async function copy() {
  const text = write();
  if (!text) return false;
  try {
    await navigator.clipboard.writeText(text);
    say("복사했습니다. 메신저에 붙여 넣으세요.", "ok");
    return true;
  } catch {
    $("opinion-text").select();
    say("복사하지 못했습니다. 선택된 글을 직접 복사해 주세요.", "bad");
    return false;
  }
}

async function openGithub() {
  const text = write();
  if (!text) return;
  const full = `${help.home}/issues/new?body=${encodeURIComponent(text)}`, fits = full.length <= MAX_ADDRESS;
  if (!fits && !await copy()) return;
  open(fits ? full : `${help.home}/issues/new`, "_blank", "noopener");
  say(fits ? "브라우저에서 제목을 적고 올리면 됩니다." : "글이 길어 복사해 두었습니다. 열린 화면에 붙여 넣으세요.", "ok");
}
