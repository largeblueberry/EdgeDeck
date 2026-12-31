// 여러 화면이 함께 쓰는 작은 조각.

export const $ = id => document.getElementById(id);

/** "0.1.2가", "0.1.0이". 숫자를 읽은 소리의 받침으로 고른다: 영 일 이 삼 사 오 육 칠 팔 구 */
export const withSubject = number => number + ("이이가이가가이이이가"[Number(String(number).slice(-1))] ?? "이");

/** 번호가 같으면 커밋을 붙인다. "더 새 앱(0.1.0), 내 앱은 0.1.0"은 틀린 말처럼 보인다. */
export const appLabel = (app, mine) => app.number === mine.number ? `${app.number} (${app.commit})` : app.number;

/** 업데이트 알림 한 줄. 번호를 올리지 않은 변경이면 번호 없이 말한다. */
export const updateTitle = found => found.number && found.number !== found.mine
  ? `새 버전 ${withSubject(found.number)} 나왔습니다. 업데이트하시겠습니까?`
  : `새 버전이 나왔습니다 (변경 ${found.new.length}개). 업데이트하시겠습니까?`;

export function line(text, className = "") {
  const p = document.createElement("p");
  p.textContent = text;
  p.className = className;
  return p;
}

/** 정상 여부 표시. null은 아직 모르는 것이다. */
export function sign(ok) {
  const [mark, color, label] = ok === null ? ["·", "dim", "아직 모름"] : ok ? ["✔", "ok", "정상"] : ["✘", "bad", "확인 필요"];
  const p = line(mark, color);
  p.setAttribute("role", "img");
  p.setAttribute("aria-label", label);
  return p;
}

/** 이름과 값 한 줄. <dl> 안에 넣는다. */
export function pair(name, value, className = "") {
  const div = document.createElement("div"), dt = document.createElement("dt"), dd = document.createElement("dd");
  dt.textContent = name;
  dd.textContent = value;
  dd.className = className;
  div.append(dt, dd);
  return div;
}

const TARGET_LABELS = { jetson: "Jetson (추론)", pi: "라즈베리파이 (기본)" };
export const targetLabel = id => TARGET_LABELS[id] || id || "";

/** 보드의 source 설정 객체를 화면 표시용 이름으로 바꾼다. 해시 id 대신 저장소 이름을 보여 준다. */
export function sourceLabel(source) {
  if (!source) return targetLabel("jetson");
  if (source.kind === "invalid") return source.label || "설정 오류";
  if (source.kind === "git") return source.label || source.url || "외부 저장소";
  return targetLabel(source.target || source.id || "jetson");
}

/** 커밋 설명(current, rollback_to, run.about 등)의 대상 표시 이름. 해시보다 source_label을 우선한다. */
export const aboutSourceLabel = about => about?.source_label || about?.source || "";

export const commitText = about => `${about.commit.slice(0, 7)} ${about.subject}`;
export const commitTextWithTarget = about => {
  const tag = aboutSourceLabel(about);
  return `${tag ? `[${tag}] ` : ""}${commitText(about)}`;
};

/** 목록에서 쓰는 한 줄. 넘치면 …로 자르고, 전체 메시지는 마우스를 올리거나 자세히 열면 보인다. */
export function commitLine(about) {
  const p = document.createElement("p"), subject = document.createElement("span"), id = document.createElement("span");
  p.className = "commit small dim";
  p.title = commitTextWithTarget(about);
  subject.textContent = about.subject.replace(/^(feat|fix|docs|chore|refactor|test|style|perf|build|ci|revert)(\([^)]*\))?!?:\s*/i, "");
  const short = about.commit.slice(0, 7);
  const tag = aboutSourceLabel(about);
  id.textContent = tag ? `${tag} · ${short}` : short;
  p.append(subject, id);
  return p;
}

export const when = ts => new Date(ts * 1000).toLocaleString("ko-KR",
  { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });

/** "오늘 11:50", "12. 21. 11:50". 방금 읽은 값에 쓴다. 저장하는 보고서에는 날짜가 있는 when을 쓴다. */
export function recent(ts) {
  const time = new Date(ts * 1000);
  return time.toDateString() === new Date().toDateString()
    ? "오늘 " + time.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false }) : when(ts);
}

/** 막대 하나. 값은 옆의 글자에 있다. */
export function meter(ratio, className = "") {
  const track = document.createElement("div"), used = document.createElement("div");
  track.className = "meter " + className;
  used.style.width = `${ratio * 100}%`;
  track.append(used);
  return track;
}

/** 할 일. "$ "로 시작하는 줄은 보드에서 실행할 명령이라 복사 버튼을 붙인다. */
export function advice(text) {
  const box = document.createElement("div");
  box.className = "advice small";
  for (const row of text.split("\n").filter(Boolean)) {
    if (!row.startsWith("$ ")) {
      box.append(line(row, "dim"));
      continue;
    }
    const command = row.slice(2), code = document.createElement("code"), copy = document.createElement("button"), both = document.createElement("div");
    both.className = "command";
    code.textContent = command;
    copy.type = "button";
    copy.textContent = "복사";
    copy.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(command);
        copy.textContent = "복사됨";
      } catch {
        copy.textContent = "복사 실패";
      }
      setTimeout(() => { copy.textContent = "복사"; }, 2000);
    });
    both.append(code, copy);
    box.append(both);
  }
  return box;
}

export function duration(seconds) {
  if (seconds < 60) return `${Math.round(seconds)}초`;
  const minutes = Math.round(seconds / 60);
  return minutes < 60 ? `${minutes}분` : `${Math.floor(minutes / 60)}시간 ${minutes % 60}분`;
}
