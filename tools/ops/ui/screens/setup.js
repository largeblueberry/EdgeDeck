// 첫 화면: 예시로 둘러보기, 또는 내 보드 연결하기. 저장한 주소가 없을 때와 예시에서 "첫 화면으로"를 눌렀을 때 나온다.
import { changeSession } from "../api.js";
import { $ } from "../parts.js";

/** onChanged(session): 고른 뒤 새 세션으로 화면을 다시 읽는다. */
export function listen(onChanged) {
  $("setup-demo").addEventListener("click", () => choose(() => changeSession("demo"), onChanged));
  $("setup-form").addEventListener("submit", event => {
    event.preventDefault();
    choose(() => changeSession("board", $("setup-address").value.trim()), onChanged);
  });
}

async function choose(request, onChanged) {
  for (const id of ["setup-demo", "setup-connect"]) $(id).disabled = true;
  $("setup-result").textContent = "";
  try {
    onChanged(await request());
  } catch (error) {
    $("setup-result").textContent = error.message || "열지 못했습니다.";
  } finally {
    for (const id of ["setup-demo", "setup-connect"]) $(id).disabled = false;
  }
}
