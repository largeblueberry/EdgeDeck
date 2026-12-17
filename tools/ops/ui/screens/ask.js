// AI에게 물어보기: 사실 묶음을 보여 주고, 복사하거나 터미널의 AI에게 넘긴다. 글은 handoff.py가 만든다.
import { askInTerminal, prepareQuestion } from "../api.js";
import { $ } from "../parts.js";

const NAMES = { claude: "Claude로 열기", agy: "Antigravity로 열기" };
let run = null;

const fullText = () => `${$("ask-question").value.trim()}\n\n${$("ask-text").value}`;

export function listen() {
  $("ask-copy").addEventListener("click", copy);
  $("ask-close").addEventListener("click", () => $("ask-dialog").close());
}

export async function open(id) {
  run = id;
  $("ask-question").value = $("ask-text").value = "";
  $("ask-copy").disabled = true;
  $("ask-terminal").hidden = true;
  say("사실을 모으는 중입니다.");
  $("ask-dialog").showModal();
  try {
    const { question, text, tools } = await prepareQuestion(id);
    if (run !== id) return;
    $("ask-question").value = question;
    $("ask-text").value = text;
    $("ask-copy").disabled = false;
    $("ask-tools").replaceChildren(...tools.map(toolButton));
    $("ask-terminal").hidden = !tools.length;
    say("");
  } catch (error) {
    say("모으지 못했습니다. " + error.message, "bad");
  }
}

function say(text, className = "") {
  $("ask-result").textContent = text;
  $("ask-result").className = className;
}

async function copy() {
  try {
    await navigator.clipboard.writeText(fullText());
    say("복사했습니다. AI 대화창에 붙여 넣으세요.", "ok");
  } catch {
    $("ask-text").select();
    say("복사하지 못했습니다. 질문과 선택된 글을 직접 복사해 주세요.", "bad");
  }
}

function toolButton(tool) {
  const button = document.createElement("button");
  button.textContent = NAMES[tool];
  button.addEventListener("click", async () => {
    say("터미널을 여는 중입니다.");
    try {
      await askInTerminal(tool, run, fullText());
      say("터미널을 열었습니다. 그 창에서 이어서 물어보세요.", "ok");
    } catch (error) {
      say("열지 못했습니다. " + error.message, "bad");
    }
  });
  return button;
}
