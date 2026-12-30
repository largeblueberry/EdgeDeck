// 상태: 지금 잘 도나. 배포 대상, 멈추기, 배포, 되돌리기.
import { $, appLabel, commitText, commitTextWithTarget, line, meter, sign, targetLabel } from "../parts.js";

export function listen(onAction, onTarget) {
  for (const id of ["deploy", "rollback"]) $(id).addEventListener("click", () => onAction(id));
  $("power").addEventListener("click", () => onAction($("power").dataset.action));
  $("deploy-target").addEventListener("change", event => onTarget?.(event.target.value));
}

/** board는 보드 환경 점검 결과. 아직 읽지 않았으면 null. switching은 배포 대상을 바꾸고 새 상태를 기다리는 중의 대상 id. */
export function draw(state, busy, board, session, switching = "") {
  const unfit = board?.checks.find(item => item.notice && item.blocks_deploy);  // 선택한 대상이 이 보드에서 돌지 못하거나 main에 없다
  $("title").textContent = state.title;
  $("title").className = state.level === "idle" ? "" : state.level;
  $("detail").textContent = state.detail;
  $("action").textContent = unfit && !state.current ? "보드 환경과 카메라 점검은 그대로 쓸 수 있습니다. 이 보드에 맞는 배포 대상을 고르거나 main에 올라온 뒤 배포하세요."
    : state.action && "할 일: " + state.action;
  $("health").replaceChildren(...state.health.map(healthRow));
  $("health-panel").hidden = !state.health.length;

  const { latest, changes, current, rollback_to: back, running, source } = state;
  drawTarget(source, session, busy || state.demo, switching);
  const same = changes?.same, blocked = !latest || Boolean(unfit);
  $("power-about").textContent = !current ? "배포한 버전이 없습니다."
    : commitTextWithTarget(current) + (current.trial ? "\n시험 버전입니다. main에 없습니다." : "");
  $("power").textContent = running ? "멈추기" : "시작";
  $("power").dataset.action = running ? "stop" : "start";
  $("power").disabled = busy || !current;
  $("deploy-about").textContent = switching ? "바뀐 대상의 상태를 확인하는 중입니다."
    : (unfit ? unfitText(unfit) : deployText(latest, changes))
      + (state.newer_app ? `\n이 보드는 더 새 앱(${appLabel(state.newer_app, state.app)})으로 배포된 적이 있습니다. 설정에서 업데이트하세요.` : "");
  $("deploy").disabled = busy || blocked || same;
  $("deploy").className = busy || blocked || same ? "" : "main";
  $("rollback-about").textContent = rollbackText(back, source?.id);
  $("rollback").disabled = busy || !back;
}

function drawTarget(source, session, disabled, switching = "") {
  const select = $("deploy-target");
  const targets = session?.targets?.length ? session.targets : ["jetson", "pi"];
  const current = switching || source?.id || session?.source?.target || "jetson";
  const wanted = targets.includes(current) ? targets : [...targets, current];
  const existing = Array.from(select.options, option => option.value);
  if (existing.join(",") !== wanted.join(",")) {
    select.replaceChildren(...wanted.map(id => {
      const option = document.createElement("option");
      option.value = id;
      option.textContent = targetLabel(id);
      return option;
    }));
  }
  select.value = current;
  select.disabled = Boolean(disabled);
  const folder = source?.paths?.[0];
  $("deploy-target-about").textContent = switching ? "배포 대상을 바꾸는 중입니다."
    : session?.mode === "demo" ? "예시 화면에서는 바꿀 수 없습니다."
    : folder ? `이 보드에 보낼 프로그램입니다 (${folder}).` : "이 보드에 보낼 프로그램을 고릅니다.";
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

function unfitText(unfit) {
  const text = unfit.value.endsWith(".") ? unfit.value : unfit.value + ".";
  return text.startsWith("main") ? text : `선택한 프로그램은 ${text}`;
}

function deployText(latest, changes) {
  if (!latest) return "배포할 버전을 찾지 못했습니다. 저장소를 git clone으로 받아야 합니다.";
  const lines = [changes?.same ? "보드로 갈 내용이 지금 버전과 같습니다." : commitText(latest)];
  if (latest.checked === false) lines.push("GitHub에 연결하지 못해 마지막으로 받은 main입니다.");
  if (latest.waiting.length) lines.push(`${latest.branch} 브랜치의 변경 ${latest.waiting.length}개는 아직 GitHub의 main에 없어 들어가지 않습니다.`);
  if (changes?.same) return lines.join("\n");
  if (changes?.target_changed) lines.push(`배포 대상이 바뀝니다 (${changes.from_source} → ${changes.to_source}).`);
  if (changes?.added === null) lines.push("지금 보드의 버전은 이 노트북에 없는 커밋입니다. 배포하면 다른 사람의 변경이 빠질 수 있습니다.");
  if (changes?.added?.length) lines.push("새로 들어감: " + changes.added.join(", "));
  if (changes?.removed?.length) lines.push("주의. 빠지는 변경: " + changes.removed.join(", "));
  return lines.join("\n");
}

function rollbackText(back, sourceId) {
  if (!back) return "되돌아갈 이전 버전이 없습니다.";
  const lines = [commitTextWithTarget(back)];
  if (back.source && sourceId && back.source !== sourceId) {
    lines.push(`주의. 지금 선택한 대상(${sourceId})과 다른 대상(${back.source})의 버전입니다.`);
  }
  if (back.warning) lines.push(`주의. 이 버전도 전에 문제가 있었습니다: ${back.warning}`);
  return lines.join("\n");
}
