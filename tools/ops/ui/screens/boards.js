// 보드 현황: 등록된 보드들의 가벼운 연결·실행 상태를 카드 그리드로 보여 준다.
// 카드를 누르면 그 보드를 선택하고 기존의 상세 화면(보드 환경)을 그대로 연다.
import { changeSession, loadBoards, loadSession, removeBoard, setConnected } from "../api.js";
import { connect, saved } from "../connect.js";
import { $, commitLine, line } from "../parts.js";

let callbacks = {}, loading = false, again = false, connecting = false;

/** onNotice(문장): 보드 추가 창을 닫아 둔 사이에 끝난 연결의 결과를 알린다. */
export function listen({ onSelect, onSession, onNotice }) {
  callbacks = { onSelect, onSession, onNotice };
  $("boards-recheck").addEventListener("click", refresh);
  $("board-add-cancel").addEventListener("click", () => $("board-add-dialog").close());
  $("board-add-form").addEventListener("submit", submitAdd);
  document.addEventListener("click", event => closeMenus(event.target.closest?.(".board-menu")));  // 바깥을 누르면 메뉴를 닫는다
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape") return;
    const open = document.querySelector(".board-menu[open]");
    closeMenus();
    open?.querySelector("summary").focus();
  });
}

function closeMenus(except) {
  for (const menu of document.querySelectorAll(".board-menu[open]")) if (menu !== except) menu.open = false;
}

/** 카드에는 한 줄만 적는다. 노트북이 등록되지 않은 것처럼 할 일이 다른 이유는 그대로 둔다. 자세한 안내는 카드를 누르면 나온다. */
const shortReason = detail => !detail || detail.startsWith("보드에 연결할 수 없습니다")
  ? "보드가 응답하지 않습니다. 전원과 네트워크를 확인하세요." : detail.split("\n")[0];

function openAddDialog() {
  if (connecting) return $("board-add-dialog").showModal();  // 하던 연결의 주소와 진행을 그대로 보여 준다
  $("board-add-result").textContent = "";
  $("board-add-label").value = "";
  $("board-add-address").value = "";
  $("board-add-dialog").showModal();
}

export async function refresh() {
  if (loading) {
    again = true;  // 꺼진 보드가 있으면 몇 초 걸린다. 그사이 바뀐 목록은 끝난 뒤 한 번 더 읽는다
    return;
  }
  loading = true;
  $("boards-recheck").disabled = true;
  $("boards-about").textContent = "보드 연결 상태를 확인하는 중입니다.";
  try {
    const { mode, boards } = await loadBoards();
    draw(mode, boards);
  } catch (error) {
    $("boards-about").textContent = "확인하지 못했습니다. " + (error.message || "");
  } finally {
    loading = false;
    $("boards-recheck").disabled = false;
  }
  if (again) {
    again = false;
    await refresh();
  }
}

function draw(mode, boards) {
  const demo = mode === "demo";
  const paused = boards.filter(item => item.paused).length;
  const reachable = boards.filter(item => item.reachable).length;
  $("boards-about").textContent = !boards.length ? "등록된 보드가 없습니다. 오른쪽 카드로 보드를 추가해 주세요."
    : demo ? `예시 보드 ${boards.length}대입니다. 카드를 누르면 보드 상세 화면을 봅니다.`
    : `등록된 보드 ${boards.length}대 중 ${reachable}대 연결됨${paused ? `, ${paused}대 연결 해제` : ""}. 카드를 누르면 상세 화면으로 이동합니다.`;
  const cards = boards.map(boardCard);
  if (!demo) cards.push(addCard());
  $("board-grid").replaceChildren(...cards);
}

function addCard() {
  const card = document.createElement("button");
  card.type = "button";
  card.className = "panel board-card board-card-add";
  const plus = document.createElement("span");
  plus.className = "board-card-plus";
  plus.textContent = "+";
  const label = document.createElement("strong");
  label.textContent = "보드 추가";
  card.append(plus, label, line("새 보드 연결하기", "small dim"));
  card.addEventListener("click", openAddDialog);
  return card;
}

function boardCard(board) {
  const card = document.createElement("article");
  card.className = "panel board-card" + (board.active ? " active" : "");

  const body = document.createElement("button");
  body.type = "button";
  body.className = "board-card-body";
  const top = document.createElement("div");
  top.className = "board-card-top";
  const name = document.createElement("strong");
  name.textContent = board.label || board.address;
  const badge = document.createElement("span");
  const [badgeText, badgeClass] = board.paused ? ["연결 해제됨", "dim"]
    : !board.reachable ? ["연결 안 됨", "bad"]
    : board.level === "ok" ? ["정상", "ok"]
    : board.level === "bad" ? ["확인 필요", "bad"]
    : board.current ? ["프로그램 멈춤", "dim"] : ["연결됨", "ok"];
  badge.className = "small " + badgeClass;
  badge.textContent = badgeText;
  top.append(name, badge);
  body.append(top);
  if (board.label && !board.demo) body.append(line(board.address, "small dim"));
  const info = board.paused ? "다시 연결을 누르기 전까지 접속하지 않습니다."
    : !board.reachable ? shortReason(board.detail)
    : board.summary;
  const healthy = !board.paused && board.reachable && board.level !== "bad";
  body.append(healthy && board.current ? commitLine(board.current) : line(info, "small " + (!board.paused && (!board.reachable || board.level === "bad") ? "bad" : "dim")));
  body.addEventListener("click", () => select(board, body));
  card.append(body);

  const foot = document.createElement("div");
  foot.className = "board-card-foot";
  const tag = document.createElement("span");
  tag.className = "small dim";
  tag.textContent = board.active ? "현재 선택됨" : "눌러서 상세 보기";
  foot.append(tag);
  if (!board.demo) {
    const menu = document.createElement("details"), more = document.createElement("summary"), del = document.createElement("button");
    menu.className = "board-menu";
    more.textContent = "⋯";
    more.title = "더 보기";
    more.setAttribute("aria-label", `${board.label || board.address} 더 보기`);
    del.type = "button";
    del.className = "small bad";
    del.textContent = "목록에서 삭제";
    del.addEventListener("click", () => remove(board, del));
    menu.append(more, del);
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "small board-card-remove";
    toggle.textContent = board.paused ? "다시 연결" : "연결 해제";
    toggle.addEventListener("click", () => toggleConnection(board, toggle));
    const buttons = document.createElement("div");
    buttons.className = "board-card-buttons";
    buttons.append(toggle, menu);
    foot.append(buttons);
  }
  card.append(foot);
  return card;
}

async function select(board, button) {
  button.disabled = true;
  try {
    const session = await changeSession(board.demo ? "demo" : "board", board.address);
    callbacks.onSelect(session);
  } catch (error) {
    $("boards-about").textContent = error.message || "보드를 열지 못했습니다.";
  } finally {
    button.disabled = false;
  }
}

/** 해제해도 목록에 남고 보드에서 도는 프로그램은 계속 돈다. 되돌리기 쉬우므로 묻지 않는다. */
async function toggleConnection(board, button) {
  button.disabled = true;
  try {
    const session = await setConnected(board.address, board.paused);
    if (board.active) callbacks.onSession(session);
    await refresh();
  } catch (error) {
    $("boards-about").textContent = error.message || "바꾸지 못했습니다.";
    button.disabled = false;
  }
}

async function remove(board, button) {
  const name = board.label ? `${board.label} (${board.address})` : board.address;
  if (!confirm(`${name}\n\n이 보드를 목록에서 삭제할까요?\n이 앱의 목록에서만 지웁니다. 보드의 프로그램과 기록은 그대로입니다.\n잠시 접속만 멈추려면 취소하고 연결 해제를 누르세요.`)) return;
  button.disabled = true;
  try {
    const session = await removeBoard(board.address);
    if (board.active) callbacks.onSession(session);
    await refresh();
  } catch (error) {
    $("boards-about").textContent = error.message || "목록에서 삭제하지 못했습니다.";
    button.disabled = false;
  }
}

async function submitAdd(event) {
  event.preventDefault();
  const label = $("board-add-label").value.trim();
  const address = $("board-add-address").value.trim();
  const say = (text, bad = false) => {
    $("board-add-result").textContent = text;
    $("board-add-result").className = "small " + (bad ? "bad" : "dim");
  };
  const fail = text => $("board-add-dialog").open ? say(text, true) : callbacks.onNotice(text);
  $("board-add-save").disabled = connecting = true;
  say("");
  try {
    const result = await connect(address, label, say);
    if (saved(result)) {
      callbacks.onSession(await loadSession());
      refresh();
    }
    if (result.state === "done") $("board-add-dialog").close();
    else fail(result.message);
  } catch (error) {
    fail(error.message || "연결하지 못했습니다.");
  } finally {
    $("board-add-save").disabled = connecting = false;
  }
}
