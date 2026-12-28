// 첫 화면: 예시로 둘러보기, 또는 내 보드 연결하기. 저장한 주소가 없을 때와 예시에서 "첫 화면으로"를 눌렀을 때 나온다.
import { changeSession, loadSession } from "../api.js";
import { connect, saved } from "../connect.js";
import { $ } from "../parts.js";

/** onChanged(session, notice): 고른 뒤 새 세션으로 화면을 다시 읽는다. notice는 연결은 됐지만 남은 일이 있을 때의 안내. */
export function listen(onChanged) {
  $("setup-demo").addEventListener("click", () => choose(() => { notice = ""; return changeSession("demo"); }, onChanged));
  $("setup-form").addEventListener("submit", event => {
    event.preventDefault();
    choose(connectBoard, onChanged);
  });
}

let notice = "";

async function connectBoard() {
  notice = "";
  const result = await connect($("setup-address").value.trim(), "", text => say(text));
  if (!saved(result)) throw new Error(result.message);
  if (result.state === "partial") notice = result.message;
  return loadSession();
}

function say(text, bad = false) {
  $("setup-result").textContent = text;
  $("setup-result").className = "small " + (bad ? "bad" : "dim");
}

async function choose(request, onChanged) {
  for (const id of ["setup-demo", "setup-connect"]) $(id).disabled = true;
  say("");
  try {
    const session = await request();
    onChanged(session, notice);
  } catch (error) {
    say(error.message || "열지 못했습니다.", true);
  } finally {
    for (const id of ["setup-demo", "setup-connect"]) $(id).disabled = false;
  }
}
