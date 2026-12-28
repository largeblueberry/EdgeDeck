// 상태: 지금 잘 도나. 멈추기, 배포, 되돌리기.
import { $, appLabel, commitText, line, meter, sign } from "../parts.js";

export function listen(onAction) {
  for (const id of ["deploy", "rollback"]) $(id).addEventListener("click", () => onAction(id));
  $("power").addEventListener("click", () => onAction($("power").dataset.action));
}

/** board는 보드 환경 점검 결과. 아직 읽지 않았으면 null. */
export function draw(state, busy, board) {
  const unfit = board?.checks.find(item => item.notice && item.blocks_deploy);  // main의 프로그램이 이 보드용이 아니다
  $("title").textContent = state.title;
  $("title").className = state.level === "idle" ? "" : state.level;
  $("detail").textContent = state.detail;
  $("action").textContent = unfit && !state.current ? "이 보드에서 돌 프로그램이 아직 없습니다. 보드 환경과 카메라 점검은 쓸 수 있습니다."
    : state.action && "할 일: " + state.action;
  $("health").replaceChildren(...state.health.map(healthRow));
  $("health-panel").hidden = !state.health.length;

  const { latest, changes, current, rollback_to: back, running } = state;
  const same = changes?.same, blocked = !latest || Boolean(unfit);
  $("power-about").textContent = !current ? "배포한 버전이 없습니다."
    : commitText(current) + (current.trial ? "\n시험 버전입니다. main에 없습니다." : "");
  $("power").textContent = running ? "멈추기" : "시작";
  $("power").dataset.action = running ? "stop" : "start";
  $("power").disabled = busy || !current;
  $("deploy-about").textContent = (unfit ? `지금 main의 프로그램은 ${unfit.value}.` : deployText(latest, changes))
    + (state.newer_app ? `\n이 보드는 더 새 앱(${appLabel(state.newer_app, state.app)})으로 배포된 적이 있습니다. 설정에서 업데이트하세요.` : "");
  $("deploy").disabled = busy || blocked || same;
  $("deploy").className = blocked || same ? "" : "main";
  $("rollback-about").textContent = rollbackText(back);
  $("rollback").disabled = busy || !back;
}

function healthRow(check) {
  const li = document.createElement("li");
  const long = check.name.length > 6;  // "이전 버전(57b5c7e)과 비교"는 이름 칸에 들어가지 않는다
  li.append(sign(check.ok), line(check.name, long ? "wide" : ""),
    line(check.value, (check.ok === false ? "bad " : "") + (long ? "wide" : "")));
  if (check.meter !== null) li.append(meter(check.meter, "rest"));
  if (check.meaning) li.append(line(check.meaning, "small dim " + (long ? "wide" : "rest")));
  return li;
}

function deployText(latest, changes) {
  if (!latest) return "배포할 버전을 찾지 못했습니다. 저장소를 git clone으로 받아야 합니다.";
  const lines = [changes?.same ? "보드로 갈 내용이 지금 버전과 같습니다." : commitText(latest)];
  if (latest.checked === false) lines.push("GitHub에 연결하지 못해 마지막으로 받은 main입니다.");
  if (latest.waiting.length) lines.push(`${latest.branch} 브랜치의 변경 ${latest.waiting.length}개는 아직 GitHub의 main에 없어 들어가지 않습니다.`);
  if (changes?.same) return lines.join("\n");
  if (changes?.added === null) lines.push("지금 보드의 버전은 이 노트북에 없는 커밋입니다. 배포하면 다른 사람의 변경이 빠질 수 있습니다.");
  if (changes?.added?.length) lines.push("새로 들어감: " + changes.added.join(", "));
  if (changes?.removed?.length) lines.push("주의. 빠지는 변경: " + changes.removed.join(", "));
  return lines.join("\n");
}

function rollbackText(back) {
  if (!back) return "되돌아갈 이전 버전이 없습니다.";
  return commitText(back) + (back.warning ? `\n주의. 이 버전도 전에 문제가 있었습니다: ${back.warning}` : "");
}
