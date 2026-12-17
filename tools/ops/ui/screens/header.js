// 위쪽 띠: 어느 보드가 지금 어떤가. 어느 화면에서나 보인다.
import { $, pair } from "../parts.js";

export function draw({ state, board, offline }) {
  const version = name => board?.versions.find(item => item.name === name)?.value;
  const facts = offline ? [] : [
    ["모델", version("모델")], ["JetPack", version("JetPack")], ["TensorRT", version("TensorRT")],
    ["전원 모드", state?.power_mode],
  ];
  $("board-name").textContent = board?.board || "Jetson Ops";
  $("facts").replaceChildren(...facts.filter(([, value]) => value).map(([name, value]) => pair(name, value)));

  const [text, color] = offline ? ["연결 안 됨", "bad"]
    : !state ? ["확인 중", "dim"]
    : [!state.running ? "멈춤" : state.level === "ok" ? "정상" : "확인 필요", state.level === "idle" ? "dim" : state.level];
  $("badge").textContent = text;
  $("badge").className = color;
}
