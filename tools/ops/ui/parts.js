// 여러 화면이 함께 쓰는 작은 조각.

export const $ = id => document.getElementById(id);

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

export const commitText = about => `${about.commit.slice(0, 7)} ${about.subject}`;

export const when = ts => new Date(ts * 1000).toLocaleString("ko-KR",
  { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });

export function duration(seconds) {
  if (seconds < 60) return `${Math.round(seconds)}초`;
  const minutes = Math.round(seconds / 60);
  return minutes < 60 ? `${minutes}분` : `${Math.floor(minutes / 60)}시간 ${minutes % 60}분`;
}
