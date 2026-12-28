// 보드가 알려 준 이름과 버전을 사람이 읽기 쉽게 줄인다. 원래 값은 바꾸지 않는다. 배포할 때 버전을 비교하는 데 쓴다.

const LABELS = { "USB 직렬 장치(MCU)": "USB로 꽂은 보드" };
const PACKAGES = { onnxruntime: "ONNX Runtime", onnxruntime_gpu: "ONNX Runtime", torch: "PyTorch", tflite_runtime: "TensorFlow Lite", ai_edge_litert: "LiteRT", ultralytics: "Ultralytics", ncnn: "ncnn" };
const IN_VENV = "가상환경의 추론 패키지";
const PLUGGED = "보드";  // 이 묶음은 꽂거나 켜는 것이라 "없음"도 알려 줄 가치가 있다

export const label = name => LABELS[name] ?? name;

/** "Debian GNU/Linux 13 (trixie)" → "Linux (Debian 13)", "Ubuntu 22.04.5 LTS" → "Linux (Ubuntu 22.04)". 모르는 모양이면 그대로. */
export function shortSystem(text) {
  const found = /^(Debian|Ubuntu)\D*(\d+(?:\.\d+)?)/.exec(text ?? "");
  return found ? `Linux (${found[1]} ${found[2]})` : text;
}

/** "Raspberry Pi 4 Model B Rev 1.5" → "Raspberry Pi 4" */
export const shortModel = text => text?.replace(/ Model \w+/, "").replace(/ Rev [\d.]+$/, "");

function shortValue(name, value) {
  if (name === "운영체제") return shortSystem(value);
  if (name === "모델") return value.replace(/ Rev [\d.]+$/, "");
  if (name === "커널") return /^[\d.]+/.exec(value)?.[0] ?? value;
  return value;
}

/** { groups: [[묶음, [{ name, value, raw }]]], missing: [이름] }. 가상환경의 패키지는 같은 이름의 줄에 합친다. */
export function tidy(versions) {
  const items = versions.filter(item => item.name !== IN_VENV).map(item => ({ ...item, raw: item.value }));
  const inside = versions.find(item => item.name === IN_VENV)?.value ?? "";
  for (const [, name, version, place] of inside.matchAll(/(\S+) (\S+) \((.+?)\)/g)) {
    const known = PACKAGES[name.toLowerCase()] ?? name, text = `${version} (${place} 가상환경)`;
    const same = items.find(item => item.name === known);
    if (same) same.value = same.raw = same.value ? `${same.value}, ${text}` : text;
    else items.push({ group: "Python", name: known, value: text, raw: text });
  }
  const shown = items.filter(item => item.value || item.group === PLUGGED);
  return {
    groups: [...Map.groupBy(shown, item => item.group)].map(([group, list]) =>
      [group, list.map(({ name, value, raw }) => ({ name: label(name), value: value && shortValue(name, value), raw }))]),
    missing: items.filter(item => !item.value && item.group !== PLUGGED).map(item => label(item.name)),
  };
}
