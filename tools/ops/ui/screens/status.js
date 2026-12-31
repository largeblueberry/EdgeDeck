// 상태: 지금 잘 도나. 배포 대상, 멈추기, 배포, 되돌리기.
import { $, aboutSourceLabel, appLabel, commitText, commitTextWithTarget, line, meter, sign, sourceLabel, targetLabel } from "../parts.js";

const GIT_OPTION = "__git__";
const CURRENT_GIT = "__current_git__";
const INVALID_SOURCE = "__invalid__";

export function listen(onAction, onTarget, onEditGit) {
  for (const id of ["deploy", "rollback"]) $(id).addEventListener("click", () => onAction(id));
  $("power").addEventListener("click", () => onAction($("power").dataset.action));
  $("deploy-target").addEventListener("change", event => {
    const value = event.target.value;
    if (value === GIT_OPTION) onEditGit?.();
    else if (value !== CURRENT_GIT && value !== INVALID_SOURCE) onTarget?.(value);
  });
  $("deploy-target-edit").addEventListener("click", () => onEditGit?.());
}

/** board는 보드 환경 점검 결과. 아직 읽지 않았으면 null. switching은 배포 대상을 바꾸고 새 상태를 기다리는 중의 대상 id. */
export function draw(state, busy, board, session, switching = "") {
  const unfit = board?.checks.find(item => item.notice && item.blocks_deploy);  // 선택한 대상이 이 보드에서 돌지 못하거나 빠졌다
  const { latest, changes, current, rollback_to: back, running, source } = state;
  const branch = source?.branch || latest?.branch || "main";
  $("title").textContent = state.title;
  $("title").className = state.level === "idle" ? "" : state.level;
  $("detail").textContent = state.detail;
  $("action").textContent = unfit && !state.current
    ? (source?.kind === "invalid" ? "보드 환경과 카메라 점검은 그대로 쓸 수 있습니다. 배포 대상을 다시 설정하세요."
      : source?.kind === "git" ? `보드 환경과 카메라 점검은 그대로 쓸 수 있습니다. 저장소 설정과 ${branch} 브랜치를 확인한 뒤 배포하세요.`
      : `보드 환경과 카메라 점검은 그대로 쓸 수 있습니다. 이 보드에 맞는 배포 대상을 고르거나 ${branch} 브랜치에 올라온 뒤 배포하세요.`)
    : state.action && "할 일: " + state.action;
  $("health").replaceChildren(...state.health.map(healthRow));
  $("health-panel").hidden = !state.health.length;

  drawTarget(source, session, busy || state.demo, switching);
  $("deploy-heading").textContent = source?.kind === "invalid" ? "배포" : `${branch} 배포`;
  const same = changes?.same, blocked = !latest || Boolean(unfit) || source?.kind === "invalid";
  $("power-about").textContent = !current ? "배포한 버전이 없습니다."
    : commitTextWithTarget(current) + (current.trial ? `\n시험 버전입니다. ${branch} 브랜치에 없습니다.` : "");
  $("power").textContent = running ? "멈추기" : "시작";
  $("power").dataset.action = running ? "stop" : "start";
  $("power").disabled = busy || !current;
  $("deploy-about").textContent = switching ? "바뀐 대상의 상태를 확인하는 중입니다."
    : (unfit ? unfitText(unfit) : deployText(latest, changes, source))
      + (state.newer_app ? `\n이 보드는 더 새 앱(${appLabel(state.newer_app, state.app)})으로 배포된 적이 있습니다. 설정에서 업데이트하세요.` : "");
  $("deploy").disabled = busy || blocked || same;
  $("deploy").className = busy || blocked || same ? "" : "main";
  $("rollback-about").textContent = rollbackText(back, source);
  $("rollback").disabled = busy || !back;
}

function drawTarget(source, session, disabled, switching = "") {
  const select = $("deploy-target");
  const edit = $("deploy-target-edit");
  const about = $("deploy-target-about");
  const demo = session?.mode === "demo";
  const targets = session?.targets?.length ? session.targets : ["jetson", "pi"];
  const options = targets.map(id => ({ value: id, text: targetLabel(id) }));
  if (source?.kind === "git") options.push({ value: CURRENT_GIT, text: sourceLabel(source) });
  else if (source?.kind === "invalid") options.push({ value: INVALID_SOURCE, text: "설정 오류 (다시 설정)" });
  if (!demo) options.push({ value: GIT_OPTION, text: source?.kind === "git" ? "다른 외부 Git 저장소 설정…" : "외부 Git 저장소 설정…" });

  const key = options.map(item => `${item.value}:${item.text}`).join("|");
  if (select.dataset.options !== key) {
    select.replaceChildren(...options.map(({ value, text }) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = text;
      return option;
    }));
    select.dataset.options = key;
  }
  select.value = switching ? (options.some(item => item.value === switching) ? switching : GIT_OPTION)
    : source?.kind === "git" ? CURRENT_GIT
    : source?.kind === "invalid" ? INVALID_SOURCE
    : source?.target || source?.id || session?.source?.target || "jetson";
  select.disabled = Boolean(disabled);
  edit.hidden = demo || (source?.kind !== "git" && source?.kind !== "invalid");
  edit.disabled = Boolean(disabled);

  about.className = "small " + (source?.kind === "invalid" && !switching && !demo ? "bad" : "dim");
  if (switching) about.textContent = "배포 대상을 바꾸는 중입니다.";
  else if (demo) about.textContent = "예시 화면에서는 바꿀 수 없습니다.";
  else if (source?.kind === "invalid") about.textContent = source.error || "저장된 배포 대상 설정을 읽지 못했습니다. 다시 설정하세요.";
  else if (source?.kind === "git") about.textContent = `${source.url} (${source.branch} 브랜치 · ${source.subdir || "저장소 맨 위"})`;
  else {
    const folder = source?.paths?.[0];
    about.textContent = folder ? `이 보드에 보낼 프로그램입니다 (${folder}).` : "이 보드에 보낼 프로그램을 고릅니다.";
  }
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
  return text.startsWith("Jetson용") ? `선택한 프로그램은 ${text}` : text;
}

function deployText(latest, changes, source) {
  const branch = source?.branch || latest?.branch || "main";
  if (!latest) {
    if (source?.kind === "invalid") return source.error || "저장된 배포 대상 설정을 읽지 못했습니다. 배포 대상을 다시 설정하세요.";
    if (source?.kind === "git") return "원격 저장소를 아직 받지 않았습니다. 배포 대상을 다시 확인해 주세요.";
    return "배포할 버전을 찾지 못했습니다. 저장소를 git clone으로 받아야 합니다.";
  }
  const lines = [changes?.same ? "보드로 갈 내용이 지금 버전과 같습니다." : commitText(latest)];
  if (latest.fetch_error) {
    lines.push(latest.fetch_error_kind === "network"
      ? `${latest.fetch_error} 마지막으로 받은 ${branch} 브랜치입니다.`
      : latest.fetch_error);
  } else if (latest.checked === false) {
    lines.push(source?.kind === "git"
      ? `원격 저장소에 연결하지 못해 마지막으로 받은 ${branch} 브랜치입니다.`
      : `GitHub에 연결하지 못해 마지막으로 받은 ${branch}입니다.`);
  }
  if (latest.waiting?.length) lines.push(`${latest.branch} 브랜치의 변경 ${latest.waiting.length}개는 아직 GitHub의 main에 없어 들어가지 않습니다.`);
  if (changes?.same) return lines.join("\n");
  if (changes?.target_changed) {
    const from = changes.from_label || changes.from_source;
    const to = changes.to_label || changes.to_source;
    lines.push(`배포 대상이 바뀝니다 (${from} → ${to}).`);
  }
  if (changes?.added === null) lines.push("지금 보드의 버전은 이 노트북에 없는 커밋입니다. 배포하면 다른 사람의 변경이 빠질 수 있습니다.");
  if (changes?.added?.length) lines.push("새로 들어감: " + changes.added.join(", "));
  if (changes?.removed?.length) lines.push("주의. 빠지는 변경: " + changes.removed.join(", "));
  return lines.join("\n");
}

function rollbackText(back, source) {
  if (!back) return "되돌아갈 이전 버전이 없습니다.";
  const lines = [commitTextWithTarget(back)];
  if (back.source && source?.id && back.source !== source.id) {
    const currentName = source.label || source.id;
    const backName = aboutSourceLabel(back);
    lines.push(`주의. 지금 선택한 대상(${currentName})과 다른 대상(${backName})의 버전입니다.`);
  }
  if (back.warning) lines.push(`주의. 이 버전도 전에 문제가 있었습니다: ${back.warning}`);
  return lines.join("\n");
}
