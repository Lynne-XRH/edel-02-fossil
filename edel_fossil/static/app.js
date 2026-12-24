"use strict";
const $ = id => document.getElementById(id);
const all = selector => Array.from(document.querySelectorAll(selector));
const encoder = new TextEncoder();
const decoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });
const defaults = [
  "写给一百年后的你\n\n今天是个晴天。窗外的树又长高了一点，风吹过来，叶子像海浪一样响。\n\n如果你读到了这封信，请替我看看，一百年后的天空，还是不是这样蓝。",
  "地球档案  /  001\n\n我们住在一颗有海洋的行星上。\n一颗月亮陪着我们，太阳给我们光。\n\n我们用沙子造玻璃，透过玻璃看星星。\n我们也用沙子造芯片，在里面存下这段话。",
  "愿这些字越过时间。\n\nHello, future reader.\nBonjour, demain.\nこんにちは、未来。\nمرحبًا بالمستقبل\n\n山川异域，风月同天。🌏"
];
const explanations = {
  headers_lost: "三份说明头都未通过校验，已拒收。",
  headers_disagree: "有效说明头互相冲突，已拒收。",
  header_fields: "说明头字段不符合 v0.1。",
  file_size: "石碑长度不符，可能存在插入、截断或版本差异。",
  map_hash: "擦除位置表校验失败，整份拒收。",
  map_padding: "擦除位置表尾部无效，整份拒收。",
  payload_hash: "全局 SHA-256 校验失败，无法确定具体受损块，整份拒收。",
  padding: "尾部填充不符合规范，整份拒收。",
  blocks_failed: "存在无法通过纠错或校验的码字，未输出任何原文。",
  data_limit: "输入超过上限。请使用不超过 71,928 字节的原文或有效的 .fossil。",
  bad_request: "请求无效，请检查文件内容和大小。"
};
let original, current, originalText = "", imported = false, sourceName = "fossil.txt";
let recovered, revision = 0, compileTimer, active = false;
let radius = 0.06, pointer = null, lastPoint = null, painting = false, brushTimer;
const pending = new Set();
const canvas = $("canvas");
const ctx = canvas.getContext("2d", { alpha: false });

function from64(str) {
  const text = atob(str), bytes = new Uint8Array(text.length);
  for (let i = 0; i < text.length; i++) bytes[i] = text.charCodeAt(i);
  return bytes;
}

function to64(bytes) {
  let text = "";
  for (let i = 0; i < bytes.length; i += 8192)
    text += String.fromCharCode(...bytes.subarray(i, i + 8192));
  return btoa(text);
}

function asText(bytes) {
  try {
    const value = decoder.decode(bytes);
    if (/[\x00-\x08\x0b\x0c\x0e-\x1f]/.test(value)) return null;
    return value;
  } catch { return null; }
}

function readable(bytes) {
  const text = asText(bytes);
  return text === null ? "二进制文件 · " + bytes.length + " B\n" + hex(bytes.slice(0, 32))
                       : text || "（空输入 · 0 字节）";
}

function hex(bytes) {
  return Array.from(bytes, v => v.toString(16).padStart(2, "0")).join(" ").toUpperCase();
}

async function api(method, params) {
  const response = await fetch("/api/" + method, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(params)
  });
  if (response.ok && method === "svg") return response.blob();
  const data = await response.json();
  if (!response.ok) {
    const err = new Error(explanations[data.error] || "本机服务无法完成请求。");
    err.blocks = data.blocks || [];
    err.refused = response.status === 422;
    throw err;
  }
  return data;
}

function notice(msg = "") {
  $("notice").textContent = msg;
  $("notice").hidden = !msg;
}

function controls() {
  for (const btn of all("[data-live]")) btn.disabled = active || painting || !current;
  $("open").disabled = active || painting;
  $("expand").disabled = !current && !document.body.classList.contains("zoom");
}

function busy(text = "") {
  active = Boolean(text);
  $("busy").hidden = !active;
  $("busy").textContent = text;
  controls();
}

function clearVerdict() {
  recovered = null;
  $("download").hidden = $("failed").hidden = true;
  $("failed").textContent = "";
  $("verdict").textContent = "等待还原";
  $("verdict").className = "";
  $("hash2").textContent = "—";
  $("result").className = "";
  $("result").textContent = "执行还原后，在此查看完整内容。";
}

function statistics(stats) {
  const unknown = stats.errors === null;
  const times = stats.damaged * 100 / stats.total;
  $("rate").classList.toggle("compact", stats.total > 9999 || (unknown && times >= 99.95));
  $("rate").textContent = (unknown ? "≥" : "") + times.toFixed(1);
  $("amount").textContent = stats.damaged + " / " + stats.total + " B";
  $("state").textContent = stats.margin < 0 ? "已超限" : unknown ? "待核验" :
    stats.margin === 0 ? "位于上限" : stats.damaged ? "纠错范围内" : "完好";
  const left = Math.max(0, stats.margin);
  $("margin").textContent = (unknown ? "≤ " : "") + left + " / " + stats.budget;
  $("fill").style.width = (100 * left / stats.budget) + "%";
  $("fill").parentElement.setAttribute("aria-valuenow", left);
  $("telemetry").textContent = "擦除 " + stats.erased + " B  ·  翻转 " +
    (unknown ? "待核验" : stats.errors + " B") +
    (stats.margin < 0 ? "  ·  超出 " + -stats.margin : "  ·  " + stats.total / 255 + " 码字");
  $("telemetry").title = "最紧张的码字 #" + stats.block + "，已用预算 " + stats.worst;
}

function draw() {
  const s = current.s, B = 2 * s * s, bytes = current.bytes;
  canvas.width = 60 * s;
  canvas.height = 68 * s;
  const image = ctx.createImageData(canvas.width, canvas.height);
  const rgb = new Uint32Array(image.data.buffer);
  for (let i = 0; i < bytes.length; i++) {
    const j = Math.floor(i / B), b = i % B;
    const x = 4 * (j % 15 * s + b % s);
    const y = 2 * (Math.floor(j / 15) * 2 * s + Math.floor(b / s));
    for (let k = 0; k < 8; k++) {
      const p = (y + (k >> 2)) * canvas.width + x + (k & 3);
      rgb[p] = bytes[i] & (128 >> k) ? 0xff000000 : 0xffffffff;
    }
  }
  ctx.putImageData(image, 0, 0);
}

function showBytes() {
  const data = current.bytes, previous = original.bytes;
  let first = data.findIndex((v, i) => v !== previous[i]);
  const start = Math.max(0, Math.min(Math.floor(first / 8) * 8, data.length - 32));
  const after = $("after");
  after.replaceChildren();
  for (let i = start; i < start + 32; i++) {
    const el = document.createElement(data[i] !== previous[i] ? "b" : "span");
    el.textContent = hex([data[i]]) + (i % 8 === 7 ? "\n" : " ");
    after.appendChild(el);
  }
  after.title = "交织数据区 D，起始字节 " + start + "。蓝色为相对初始值有变化的字节。";
}

function show(snapshot, initial = false) {
  current = snapshot;
  current.bytes = from64(current.body);
  if (initial) original = current;
  notice();
  clearVerdict();
  statistics(current.stats);
  draw();
  $("dims").textContent = canvas.width + " × " + canvas.height + " 位";
  $("byteCount").textContent = (imported || $("source").readOnly ? "" : "UTF-8 · ") + current.size + " B";
  const lines = current.header.split("\n");
  $("preview").textContent = [lines[0], lines[1] + "  " + lines[2],
    lines[3].slice(0, 25) + "…", lines[5].split(" / all")[0]].join("\n");
  $("copies").textContent = "说明头 " + current.intact.length + " / 3 份有效";
  $("save").title = "保存当前石碑，含已有损毁。重置可回到初始状态。";
  $("wireSize").textContent = (from64(current.capsule).length / 1024).toFixed(1) + " KiB";
  $("hash1").textContent = current.sha256;
  $("before").textContent = originalText;
  showBytes();
  controls();
}

function invalidate() {
  revision++;
  clearTimeout(compileTimer);
  clearTimeout(brushTimer);
  brushTimer = null;
  pending.clear();
  painting = false;
  pointer = null;
  original = current = null;
  clearVerdict();
  $("after").textContent = $("preview").textContent = $("hash1").textContent = "";
  $("copies").textContent = $("dims").textContent = $("wireSize").textContent = "";
  $("rate").textContent = "—";
  $("amount").textContent = $("margin").textContent = $("telemetry").textContent = "";
  $("state").textContent = "待编译";
  $("fill").style.width = "0";
  $("fill").parentElement.setAttribute("aria-valuenow", 0);
  ctx.fillStyle = "white";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  notice();
  controls();
  return revision;
}

function textInput(example = -1) {
  const id = invalidate();
  sourceName = "fossil.txt";
  imported = false;
  $("source").readOnly = false;
  if (example !== -1) $("source").value = defaults[example];
  for (const btn of all("[data-example]"))
    btn.setAttribute("aria-pressed", Number(btn.dataset.example) === example);
  const bytes = encoder.encode($("source").value);
  originalText = readable(bytes);
  $("before").textContent = originalText;
  $("byteCount").textContent = "UTF-8 · " + bytes.length + " B";
  if (bytes.length > 71928) {
    busy();
    notice(explanations.data_limit);
    return;
  }
  busy("正在编译…");
  compileTimer = setTimeout(async () => {
    try {
      const data = await api("compile", { data: to64(bytes) });
      if (id === revision) show(data, true);
    } catch (e) {
      if (id === revision) notice(e.message);
    } finally {
      if (id === revision) busy();
    }
  }, example === -1 ? 170 : 0);
}

async function loadFile(file) {
  if (!file) return;
  const id = revision;
  busy("正在读取…");
  try {
    if (file.size > 195111) throw new Error(explanations.data_limit);
    const data = new Uint8Array(await file.arrayBuffer());
    const fossil = /\.fossil$/i.test(file.name) || hex(data.slice(0, 14)) === hex(encoder.encode("EDEL-02-FOSSIL"));
    const snapshot = fossil ? await api("inspect", { capsule: to64(data) }) :
      await api("compile", { data: to64(data) });
    if (id !== revision) return;
    const text = asText(data);
    imported = fossil;
    sourceName = fossil ? "recovered.bin" : file.name;
    originalText = fossil ? "已导入石碑。无独立原文，请执行还原。" : readable(data);
    $("source").readOnly = fossil || text === null;
    $("source").value = fossil ? file.name + "\n\n" + originalText :
      text === null ? file.name + "\n\n" + originalText : text;
    for (const btn of all("[data-example]")) btn.setAttribute("aria-pressed", false);
    show(snapshot, true);
  } catch (e) {
    if (id === revision) notice("导入失败，未替换当前内容。" + e.message);
  } finally {
    if (id === revision) busy();
  }
}

function failure(e) {
  clearVerdict();
  $("verdict").textContent = e.refused ? "拒收 · 未输出原文" : "请求失败";
  $("verdict").className = "bad";
  $("result").textContent = e.message;
  $("hash2").textContent = e.refused ? "未通过完整校验" : "未完成";
  if (e.blocks?.length) {
    $("failed").hidden = false;
    const why = { erasure_budget: "擦除超限", block_tag: "分块哈希不符",
      word_check: "重编码不符", error_budget: "错误超限", locator_roots: "无法定位错误" };
    $("failed").textContent = "无法恢复的区域（原文从第 0 字节计，右端不含）\n" +
      e.blocks.map(b => "码字 #" + b.block + "  ·  " +
        (b.start === b.end ? "填充区" : "原文字节 [" + b.start + ", " + b.end + ")") +
        "  ·  擦除 " + b.erasures + " / 255  ·  " + (why[b.reason] || "校验失败")).join("\n");
  }
}

async function restore(id) {
  busy("正在纠错并校验…");
  clearVerdict();
  $("verdict").textContent = "正在还原";
  try {
    const result = await api("restore", { capsule: current.capsule });
    if (id !== revision) return;
    const raw = from64(result.data);
    if (result.sha256 !== current.sha256 || raw.length !== current.size)
      throw new Error("长度或摘要不匹配，已拒收。");
    recovered = raw;
    $("result").textContent = readable(raw);
    $("result").className = "verified";
    $("hash2").textContent = result.sha256;
    $("verdict").textContent = "完整还原 · SHA-256 一致";
    $("verdict").className = "good";
    $("download").hidden = false;
    statistics(result.stats);
  } catch (e) {
    if (id === revision) failure(e);
  }
  if (id === revision) $("compare").scrollIntoView({ block: "nearest" });
}

function damageParams(kind, cells) {
  const params = { capsule: current.capsule, kind, cells };
  if (!imported) params.baseline = original.body;
  return params;
}

async function run(kind) {
  if (!current || active || painting) return;
  const id = revision;
  notice();
  try {
    if (kind === "reset") { show(original); return; }
    if (kind === "svg") {
      busy("校验并生成打印版…");
      const file = await api("svg", { capsule: current.capsule });
      if (id === revision) download(file, "edel-02-fossil.svg");
      return;
    }
    if (kind !== "restore") {
      busy("正在写入损毁…");
      const next = await api("damage", damageParams(kind));
      if (id !== revision) return;
      show(next);
    }
    if (kind === "excess" || kind === "restore") await restore(id);
  } catch (e) {
    if (id === revision) {
      notice((kind === "svg" ? "未生成打印版。" : "") + e.message);
      if (e.refused) failure(e);
    }
  } finally {
    if (id === revision) busy();
  }
}

// Queue real byte cells while the pointer moves. Only server responses update
// the displayed matrix, counters, erasure map and downloadable capsule.
async function flushBrush() {
  if (painting || !pending.size || !current || active) return;
  const id = revision, cells = Array.from(pending);
  pending.clear();
  painting = true;
  controls();
  try {
    const updated = await api("damage", damageParams("brush", cells));
    if (id === revision) show(updated);
  } catch (e) {
    if (id === revision) notice(e.message);
  } finally {
    if (id === revision) {
      painting = false;
      controls();
      if (pending.size) flushBrush();
    }
  }
}

function mark(x, y) {
  const r = canvas.width * radius, w = canvas.width / 4, h = canvas.height / 2;
  const xmin = Math.max(0, Math.floor((x - r) / 4)), xmax = Math.min(w - 1, Math.floor((x + r) / 4));
  for (let j = Math.max(0, Math.floor((y - r) / 2)); j <= Math.min(h - 1, Math.floor((y + r) / 2)); j++)
    for (let i = xmin; i <= xmax; i++)
      if ((4 * i + 2 - x) ** 2 + (2 * j + 1 - y) ** 2 <= r ** 2) pending.add(j * w + i);
}

function move(event) {
  if (!current || active) return;
  const bounds = canvas.getBoundingClientRect();
  const x = (event.clientX - bounds.left) / bounds.width;
  const y = (event.clientY - bounds.top) / bounds.height;
  const cursor = $("cursor");
  cursor.hidden = x < 0 || x > 1 || y < 0 || y > 1;
  cursor.style.left = 100 * x + "%";
  cursor.style.top = 100 * y + "%";
  cursor.style.width = cursor.style.height = (2 * radius * bounds.width) + "px";
  if (pointer !== event.pointerId) return;
  const nx = x * canvas.width, ny = y * canvas.height;
  const [px, py] = lastPoint || [nx, ny];
  const steps = Math.max(1, Math.ceil(Math.hypot(nx - px, ny - py) / (canvas.width * radius)));
  for (let k = 1; k <= steps; k++) mark(px + (nx - px) * k / steps, py + (ny - py) * k / steps);
  lastPoint = [nx, ny];
  if (!brushTimer) brushTimer = setTimeout(() => { brushTimer = null; flushBrush(); }, 42);
}

canvas.onpointerdown = e => {
  if (!current || active || pointer !== null || e.button !== 0) return;
  pointer = e.pointerId;
  lastPoint = null;
  canvas.setPointerCapture(pointer);
  move(e);
};
canvas.onpointermove = move;
canvas.onpointerleave = () => { $("cursor").hidden = true; };
canvas.onpointerup = canvas.onpointercancel = canvas.onlostpointercapture = e => {
  if (e.pointerId !== pointer) return;
  pointer = null;
  clearTimeout(brushTimer);
  brushTimer = null;
  flushBrush();
  if (e.pointerType !== "mouse") $("cursor").hidden = true;
};

function download(blob, name) {
  const url = URL.createObjectURL(blob), a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

function modal(manual) {
  $("dialogTitle").textContent = manual ? "ASCII 自举说明 · 单份 3,072 字节" : "使用说明";
  $("docs").hidden = manual;
  $("full").hidden = !manual;
  if (manual) $("full").textContent = current.header;
  $("dialog").showModal();
  $("dialog").scrollTop = 0;
}

$("source").oninput = () => textInput();
all("[data-example]").forEach(btn => btn.onclick = () => textInput(+btn.dataset.example));
all("[data-radius]").forEach(btn => btn.onclick = () => {
  radius = +btn.dataset.radius;
  all("[data-radius]").forEach(other => other.setAttribute("aria-pressed", other === btn));
});
for (const id of ["corner", "rot", "excess", "restore", "reset", "svg"]) $(id).onclick = () => run(id);
$("save").onclick = () => download(new Blob([from64(current.capsule)]),
  current.stats.damaged ? "edel-02-damaged.fossil" : "edel-02.fossil");
$("download").onclick = () => download(new Blob([recovered]),
  imported && asText(recovered) !== null ? "recovered.txt" : sourceName);
$("open").onclick = () => $("pick").click();
$("pick").onchange = () => { loadFile($("pick").files[0]); $("pick").value = ""; };
$("manual").onclick = () => modal(true);
$("help").onclick = () => modal(false);
$("close").onclick = () => $("dialog").close();
$("dialog").onclick = e => { if (e.target === $("dialog")) $("dialog").close(); };
$("expand").onclick = () => {
  const zoom = document.body.classList.toggle("zoom");
  $("expand").querySelector("use").setAttribute("href", zoom ? "#ico-cross" : "#ico-expand");
  $("expand").title = zoom ? "退出放大" : "放大矩阵";
  $("expand").setAttribute("aria-label", $("expand").title);
};
document.addEventListener("keydown", e => {
  if (e.key === "Escape" && document.body.classList.contains("zoom")) $("expand").click();
});
textInput(0);
