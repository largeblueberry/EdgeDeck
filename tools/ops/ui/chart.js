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
  figure.append(caption, svg, values(report));
  addPointer(figure, svg, report, middle);
  return figure;
}

/** 가리킨 때의 값을 보여 준다. */
function addPointer(figure, svg, { points, misses, point_seconds: step, started_ts: start }, middle) {
  const cursor = shape("line", { class: "cursor", y1: TOP, y2: HEIGHT - BOTTOM, visibility: "hidden" });
  const tip = document.createElement("div");
  tip.className = "tip small";
  tip.hidden = true;
  svg.append(cursor);
  figure.append(tip);
  svg.addEventListener("pointermove", event => {
    const box = svg.getBoundingClientRect(), at = (event.clientX - box.left) / box.width * WIDTH;
    const point = points.reduce((best, item) => Math.abs(middle(item) - at) < Math.abs(middle(best) - at) ? item : best);
    const missed = misses.filter(miss => miss.t >= point.t && miss.t < point.t + step).reduce((sum, miss) => sum + miss.count, 0);
    cursor.setAttribute("x1", middle(point));
    cursor.setAttribute("x2", middle(point));
    cursor.setAttribute("visibility", "visible");
    tip.textContent = `${when(start + point.t)}부터 ${step}초\n보통 ${point.usual.toFixed(1)} ms, 느릴 때 ${point.slow.toFixed(1)} ms` + (missed ? `\n${missed}장 놓침` : "");
    tip.hidden = false;
    const left = middle(point) / WIDTH * box.width;
    tip.style.left = `${Math.min(left + 12, box.width - tip.offsetWidth)}px`;
    tip.style.top = `${box.top - figure.getBoundingClientRect().top + 30}px`;
  });
  svg.addEventListener("pointerleave", () => { tip.hidden = true; cursor.setAttribute("visibility", "hidden"); });
}

/** 그래프를 볼 수 없을 때 쓰는 표. 접어 둔다. */
function values({ points, started_ts: start, point_seconds: step }) {
  const details = document.createElement("details"), summary = document.createElement("summary"), table = document.createElement("table");
  summary.textContent = `그래프의 값 보기 (${step}초마다)`;
  for (const cells of [["시각", "보통 (ms)", "느릴 때 (ms)"], ...points.map(point => [when(start + point.t), point.usual.toFixed(1), point.slow.toFixed(1)])]) {
    const row = table.insertRow();
    for (const text of cells) row.insertCell().textContent = text;
  }
  details.append(summary, table);
  return details;
}
