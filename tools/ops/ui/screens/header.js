// 위쪽 띠: 어느 보드가 지금 어떤가. 어느 화면에서나 보인다.
import { changeSession } from "../api.js";
import { $, pair } from "../parts.js";
import { shortModel, shortSystem } from "../versions.js";

/** 예시 화면에서 첫 화면(예시로 둘러보기 / 내 보드 연결하기)으로 돌아간다. 같은 프로그램 안에서 세션만 바꾼다. */
export function listen(onChanged) {
  $("first-screen").addEventListener("click", async () => {
    $("first-screen").disabled = true;
    try {
      onChanged(await changeSession("setup"));
    } catch (error) {
      $("badge").textContent = error.message || "돌아가지 못했습니다";
    } finally {
      $("first-screen").disabled = false;
    }
  });
}

export function draw({ session, state, board, offline }) {
  const version = name => board?.versions.find(item => item.name === name)?.value;
  const facts = offline ? [] : [
    ["모델", shortModel(version("모델"))], ["JetPack", version("JetPack")], ["TensorRT", version("TensorRT")],
    ["운영체제", version("JetPack") ? null : shortSystem(version("운영체제"))],
    ["전원 모드", state?.power_mode],
  ];
  $("board-name").textContent = session?.label || board?.board || session?.board || "EdgeDeck";
  $("first-screen").hidden = session?.mode !== "demo";
  $("facts").replaceChildren(...facts.filter(([, value]) => value).map(([name, value]) => pair(name, value)));

  const [text, color] = session?.mode === "setup" ? ["", "dim"]
    : session?.paused ? ["연결 해제됨", "dim"]
    : offline ? ["연결 안 됨", "bad"]
    : !state ? ["확인 중", "dim"]
    : !state.running && !state.current && state.level === "idle" ? ["연결됨", "ok"]  // 배포한 것이 없으면 멈춘 것도 없다
    : [!state.running ? "프로그램 멈춤" : state.level === "ok" ? "정상" : "확인 필요", state.level === "idle" ? "dim" : state.level];
  $("badge").textContent = text;
  $("badge").className = color;
}
