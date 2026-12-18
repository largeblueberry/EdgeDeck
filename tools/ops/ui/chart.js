// 실행 하나의 속도 그래프. 가로는 시간, 세로는 한 장에 걸린 시간(ms)이다.
import { when } from "./parts.js";

const WIDTH = 1000, HEIGHT = 280, LEFT = 52, RIGHT = 12, TOP = 26, BOTTOM = 30;

function shape(name, attributes, text) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  if (text !== undefined) element.textContent = text;
  return element;
}

export const clock = ts => new Date(ts * 1000).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false });

/** 설명이 붙은 그래프 하나를 만든다. 보고서에 그대로 넣을 수 있게 스크립트 없이도 읽힌다. */
export function speedChart(report) {
  const { points, misses, moments, seconds, budget_ms: budget, started_ts: start, point_seconds: step } = report;
  const top = Math.max(budget * 1.15, ...points.map(point => point.slow));
  const x = t => LEFT + Math.min(t / seconds, 1) * (WIDTH - LEFT - RIGHT);
  const y = ms => HEIGHT - BOTTOM - ms / top * (HEIGHT - TOP - BOTTOM);
  const middle = point => x(Math.min(point.t + step / 2, seconds));
  const path = (list, key) => list.map(point => `${middle(point).toFixed(1)},${y(point[key]).toFixed(1)}`);

  const svg = shape("svg", { viewBox: `0 0 ${WIDTH} ${HEIGHT}`, class: "chart", role: "img", "aria-label": `시간에 따른 추론 속도. ${report.title}` });
  for (const moment of moments.filter(item => item.missed)) {
    svg.append(shape("rect", { class: "span", x: x(moment.t), y: TOP, width: Math.max(3, x(moment.end) - x(moment.t)), height: HEIGHT - TOP - BOTTOM }));
  }
  for (const ms of [0, 10, 20, 30, 50, 100, 200].filter(value => value < top && Math.abs(value - budget) > top * 0.1)) {
    svg.append(shape("line", { class: "grid", x1: LEFT, x2: WIDTH - RIGHT, y1: y(ms), y2: y(ms) }),
      shape("text", { x: LEFT - 8, y: y(ms) + 4, "text-anchor": "end" }, ms ? ms : "0 ms"));
  }
  svg.append(shape("line", { class: "limit", x1: LEFT, x2: WIDTH - RIGHT, y1: y(budget), y2: y(budget) }),
    shape("text", { x: LEFT - 8, y: y(budget) + 4, "text-anchor": "end" }, Math.round(budget)));
  for (let i = 0; i <= 4; i++) {
    svg.append(shape("text", { x: x(seconds * i / 4), y: HEIGHT - 8, "text-anchor": i === 0 ? "start" : i === 4 ? "end" : "middle" },
      seconds < 240 ? `${Math.round(seconds * i / 4)}초` : clock(start + seconds * i / 4)));
  }
  svg.append(shape("polygon", { class: "band", points: [...path(points, "slow"), ...path(points, "usual").reverse()].join(" ") }),
    shape("polyline", { class: "usual", points: path(points, "usual").join(" ") }));
  for (const miss of misses) svg.append(shape("line", { class: "miss", x1: x(miss.t), x2: x(miss.t), y1: TOP - 14, y2: TOP - 2 }));

  const figure = document.createElement("figure"), caption = document.createElement("figcaption");
  for (const [kind, text] of [["usual", "보통 걸린 시간"], ["band", "느릴 때(p99)까지"], ["limit", `제한 시간 ${Math.round(budget)} ms`], ["miss", "장면을 놓친 때"]]) {
    const item = document.createElement("span");
    item.className = "key " + kind;
    item.textContent = text;
    caption.append(item);
  }
  figure.append(caption, svg, values(`그래프의 값 보기 (${step}초마다)`, ["시각", "보통 (ms)", "느릴 때 (ms)"],
    points.map(point => [when(start + point.t), point.usual.toFixed(1), point.slow.toFixed(1)])));
  addPointer(figure, svg, points, middle, [TOP, HEIGHT - BOTTOM], point => {
    const missed = misses.filter(miss => miss.t >= point.t && miss.t < point.t + step).reduce((sum, miss) => sum + miss.count, 0);
    return `${when(start + point.t)}부터 ${step}초\n보통 ${point.usual.toFixed(1)} ms, 느릴 때 ${point.slow.toFixed(1)} ms` + (missed ? `\n${missed}장 놓침` : "");
  });
  return figure;
}

// 위에서부터 그리는 순서. 메모리는 선 아래가, 나머지는 선 위가 위험하다
const STRIPS = [
  { key: "mem_free_mb", name: "남은 메모리", unit: "GB", show: mb => (mb / 1024).toFixed(1), warn: limit => `${limit} MB 아래면 강제로 꺼질 수 있음`, low: true },
  { key: "temp_c", name: "온도", unit: "°C", show: value => value.toFixed(0), warn: limit => `${limit} °C부터 주의`, top: 100 },
  { key: "slow", name: "가장 느린 한 장", unit: "ms", show: value => value.toFixed(0), warn: limit => `${limit.toFixed(0)} ms를 넘으면 장면을 놓침` },
];
const STRIP = 112, STRIP_TOP = 26, STRIP_GAP = 14;

function title(y, name, note) {
  const text = shape("text", { x: LEFT, y });
  text.append(shape("tspan", { class: "name" }, name), shape("tspan", { dx: 12 }, note));
  return text;
}

/** 멈추기 전 1분. 단위가 다른 값을 한 그래프에 겹치지 않고, 시간축만 같이 쓴다. */
export function endingChart({ seconds, points, limits }) {
  const strips = STRIPS.map(strip => ({ ...strip, limit: limits[strip.key], list: points.filter(point => point[strip.key] != null) })).filter(strip => strip.list.length);
  const height = strips.length * (STRIP + STRIP_GAP) + BOTTOM, right = WIDTH - 70;  // 오른쪽에 마지막 값을 적는다
  const x = t => LEFT + (t + seconds) / seconds * (right - LEFT);
  const svg = shape("svg", { viewBox: `0 0 ${WIDTH} ${height}`, class: "chart", role: "img",
    "aria-label": "멈추기 전 " + strips.map(({ name, list, key, show, unit }) => `${name} ${show(list[0][key])}에서 ${show(list.at(-1)[key])} ${unit}`).join(", ") });
  strips.forEach(({ key, name, unit, show, warn, low, limit, top, list }, i) => {
    const from = i * (STRIP + STRIP_GAP) + STRIP_TOP, floor = from + STRIP - STRIP_TOP;
    const highest = top ?? Math.max(limit * 1.2, ...list.map(point => point[key])) * 1.05, last = list.at(-1);
    const y = value => floor - Math.min(value / highest, 1) * (floor - from), bad = low ? last[key] < limit : last[key] > limit;
    svg.append(title(from - 10, name, `점선: ${warn(limit)}`),
      shape("text", { x: LEFT - 8, y: y(list[0][key]) + 4, "text-anchor": "end" }, show(list[0][key])),
      shape("line", { class: "grid", x1: LEFT, x2: right, y1: floor, y2: floor }),
      shape("line", { class: "limit", x1: LEFT, x2: right, y1: y(limit), y2: y(limit) }),
      shape("polyline", { class: "usual", points: list.map(point => `${x(point.t).toFixed(1)},${y(point[key]).toFixed(1)}`).join(" ") }),
      shape("circle", { class: bad ? "dot over" : "dot", cx: x(last.t), cy: y(last[key]), r: 4.5 }),
      shape("text", { class: "name", x: right + 10, y: y(last[key]) + 4 }, `${show(last[key])} ${unit}`));
  });
  const bottom = height - BOTTOM - STRIP_GAP;
  svg.append(shape("line", { class: "miss", x1: right, x2: right, y1: STRIP_TOP, y2: bottom }));
  for (let t = 0; t <= seconds; t += 15) {
    svg.append(shape("text", { x: x(-t), y: height - 12, "text-anchor": "middle" }, t ? `${t}초 전` : "멈춤"));
  }
  const figure = document.createElement("figure"), say = point => strips.map(({ key, name, unit, show }) => [name, point[key] == null ? "없음" : `${show(point[key])} ${unit}`]);
  const before = point => `${Math.max(0, -point.t).toFixed(0)}초 전`;
  figure.append(svg, values("그래프의 값 보기 (1초마다)", ["멈추기", ...strips.map(strip => strip.name)], points.map(point => [before(point), ...say(point).map(([, value]) => value)])));
  addPointer(figure, svg, points, point => x(point.t), [STRIP_TOP, bottom], point => [`멈추기 ${before(point)}`, ...say(point).map(pair => pair.join(" "))].join("\n"));
  return figure;
}

/** 가리킨 때의 값을 보여 준다. at은 점의 가로 위치, describe는 점을 설명하는 글. */
function addPointer(figure, svg, points, at, [top, bottom], describe) {
  if (!points.length) return;
  const cursor = shape("line", { class: "cursor", y1: top, y2: bottom, visibility: "hidden" });
  const tip = document.createElement("div");
  tip.className = "tip small";
  tip.hidden = true;
  svg.append(cursor);
  figure.append(tip);
  svg.addEventListener("pointermove", event => {
    const box = svg.getBoundingClientRect(), pointed = (event.clientX - box.left) / box.width * WIDTH;
    const point = points.reduce((best, item) => Math.abs(at(item) - pointed) < Math.abs(at(best) - pointed) ? item : best);
    cursor.setAttribute("x1", at(point));
    cursor.setAttribute("x2", at(point));
    cursor.setAttribute("visibility", "visible");
    tip.textContent = describe(point);
    tip.hidden = false;
    const left = at(point) / WIDTH * box.width;
    tip.style.left = `${Math.min(left + 12, box.width - tip.offsetWidth)}px`;
    tip.style.top = `${box.top - figure.getBoundingClientRect().top + 30}px`;
  });
  svg.addEventListener("pointerleave", () => { tip.hidden = true; cursor.setAttribute("visibility", "hidden"); });
}

/** 그래프를 볼 수 없을 때 쓰는 표. 접어 둔다. */
function values(title, header, rows) {
  const details = document.createElement("details"), summary = document.createElement("summary"), table = document.createElement("table");
  summary.textContent = title;
  for (const cells of [header, ...rows]) {
    const row = table.insertRow();
    for (const text of cells) row.insertCell().textContent = text;
  }
  details.append(summary, table);
  return details;
}
