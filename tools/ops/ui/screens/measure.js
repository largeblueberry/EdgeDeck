// 성능 측정: 지금은 예전 앱(Jetson Lab)을 연다.
import { $ } from "../parts.js";

export function listen(onOpen) {
  $("lab").addEventListener("click", onOpen);
}

export function draw(state, busy) {
  $("lab-about").textContent = state.demo ? "예시 화면에서는 열 수 없습니다. 실제 보드가 있어야 잴 수 있습니다."
    : !state.jetson ? "TensorRT로 재기 때문에 Jetson에서만 쓸 수 있습니다."
    : state.running
    ? "지금은 보드 프로그램이 돌고 있습니다. 함께 돌면 값이 틀어지므로 상태 화면에서 먼저 멈추세요."
    : "측정 창이 따로 열립니다.";
  $("lab").disabled = busy || state.demo || state.running || !state.jetson;
}
