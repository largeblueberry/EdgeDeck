// 보드 연결. 첫 화면, 보드 추가, 준비 마치기가 같이 쓴다. 비밀번호는 새로 열린 창이 받고 여기서는 진행만 따라간다.
import { loadConnect, startConnect } from "./api.js";

/** 끝날 때까지 say(문장)로 진행을 알린다. { state: "done" | "partial" | "failed", message }를 돌려준다. */
export async function connect(address, label, say) {
  await startConnect(address, label);
  return follow(say);
}

export async function follow(say) {
  for (;;) {
    const now = await loadConnect();
    if (!now.running) return now;
    say(now.message);
    await new Promise(resolve => setTimeout(resolve, 700));
  }
}

export const saved = result => result.state === "done" || result.state === "partial";
