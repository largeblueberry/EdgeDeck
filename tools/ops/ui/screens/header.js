// 위쪽 띠: 어느 보드가 지금 어떤가. 어느 화면에서나 보인다.
import { appName, backToFirstScreen } from "../api.js";
import { $, pair } from "../parts.js";
import { markRestarting } from "./update.js";

/** 예시 화면에서 첫 화면(예시로 둘러보기 / 내 보드 연결하기)으로 돌아간다. 앱이 다시 켜지며 같은 주소에 첫 화면을 연다. */
export function listen() {
  $("first-screen").addEventListener("click", async () => {
    $("first-screen").disabled = true;
    try {
      await backToFirstScreen();
      markRestarting();
      for (let i = 0; i < 60; i++) {
        if (await appName() === "jetson-ops-start") return location.replace("/");
        await new Promise(resolve => setTimeout(resolve, 500));
      }
      $("badge").textContent = "이 창을 닫고 Jetson Ops를 다시 열어 주세요";
    } catch (error) {
      $("first-screen").disabled = false;
      $("badge").textContent = error.message || "돌아가지 못했습니다";
    }
  });
}

export function draw({ state, board, offline }) {
  const version = name => board?.versions.find(item => item.name === name)?.value;
  const facts = offline ? [] : [
    ["모델", version("모델")], ["JetPack", version("JetPack")], ["TensorRT", version("TensorRT")],
    ["전원 모드", state?.power_mode],
  ];
  $("board-name").textContent = board?.board || "Jetson Ops";
  $("first-screen").hidden = !state?.first_screen;  // 실행기로 연 예시 화면만. demo.py로 직접 열면 돌아갈 첫 화면이 없다
  $("facts").replaceChildren(...facts.filter(([, value]) => value).map(([name, value]) => pair(name, value)));

  const [text, color] = offline ? ["연결 안 됨", "bad"]
    : !state ? ["확인 중", "dim"]
    : [!state.running ? "멈춤" : state.level === "ok" ? "정상" : "확인 필요", state.level === "idle" ? "dim" : state.level];
  $("badge").textContent = text;
  $("badge").className = color;
}
