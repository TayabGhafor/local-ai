// The page works without this file: everything to read is in the HTML.
// Nothing here listens to scrolling. Scroll effects are CSS, or start when a part comes into view.
{
const $ = (s, el = document) => el.querySelector(s), $$ = (s, el = document) => [...el.querySelectorAll(s)];
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const wait = ms => new Promise(r => setTimeout(r, calm.matches ? 0 : ms));
const seen = (el, fn, options) => new IntersectionObserver(list => list.forEach(e => fn(e.isIntersecting, e)), options).observe(el);

// ---------- the board behind the chip ----------
const hero = $(".hero"), chip = $("#chip"), lines = $("#lines"), sparks = $("#sparks");
const flat = lines.getContext("2d"), live = sparks.getContext("2d");
let paths = [], pulses = [], glow = [], W = 0, H = 0, visible = false, looping = false, last = 0, next = 0, mouse = null;

function route() {
  const box = hero.getBoundingClientRect(), dpr = Math.min(devicePixelRatio || 1, 1.5);
  if (!box.width || (box.width === W && box.height === H)) return;
  W = box.width; H = box.height;
  for (const c of [lines, sparks]) { c.width = W * dpr; c.height = H * dpr; c.getContext("2d").setTransform(dpr, 0, 0, dpr, 0, 0); }
  paths = [];
  const at = side => $$(".pins." + side + " i").map(p => { const r = p.getBoundingClientRect(); return [r.x + r.width / 2 - box.x, r.y + r.height / 2 - box.y]; });
  // Each pin gets a line that runs straight, turns 45 degrees, then runs straight to the edge of the board.
  // Lines that would cross the words stop in front of them instead.
  const add = (pins, dir, room, stop) => pins.forEach(([x, y], i) => {
    const mid = (pins.length - 1) / 2, k = i - mid, sideways = dir[0] !== 0;
    const gap = stop === undefined ? 0 : Math.abs((sideways ? x : y) - stop) - (i % 2) * 14;
    const step = gap ? gap * .3 : 16 + (mid - Math.abs(k)) * 9, shift = gap ? Math.sign(k) * Math.min(Math.abs(k) * 6, gap * .4) : k * Math.min(26, room / pins.length);
    const a = [x + dir[0] * step, y + dir[1] * step], n = Math.abs(shift);
    const b = sideways ? [a[0] + dir[0] * n, a[1] + shift] : [a[0] + shift, a[1] + dir[1] * n];
    const c = gap ? (sideways ? [x + dir[0] * gap, b[1]] : [b[0], y + dir[1] * gap]) : sideways ? [dir[0] > 0 ? W + 20 : -20, b[1]] : [b[0], dir[1] > 0 ? H + 20 : -20];
    const points = [[x, y], a, b, c], sizes = [0];
    for (let j = 1; j < 4; j++) sizes.push(sizes[j - 1] + Math.hypot(points[j][0] - points[j - 1][0], points[j][1] - points[j - 1][1]));
    paths.push({ points, sizes, size: sizes[3], via: gap > 0 || i % 3 === 1, end: gap > 0 });
  });
  const words = $(".facts").getBoundingClientRect(), beside = innerWidth > 860;
  add(at("l"), [-1, 0], 420, beside ? words.right - box.x + 20 : undefined); add(at("r"), [1, 0], 420); add(at("t"), [0, -1], 520, beside ? undefined : words.bottom - box.y + 10); add(at("b"), [0, 1], 420);
  glow = paths.map(() => 0);
  flat.clearRect(0, 0, W, H); flat.lineWidth = 3; flat.lineJoin = "round"; flat.strokeStyle = "#2747e2";
  for (const p of paths) { trace(flat, p); flat.stroke(); }
  for (const p of paths) if (p.via) { const [x, y] = p.points[p.end ? 3 : 2]; dot(flat, x, y, 6, "#f5c78e"); dot(flat, x, y, 2.6, "#1433cf"); }
}
function trace(g, p) { g.beginPath(); p.points.forEach(([x, y], i) => i ? g.lineTo(x, y) : g.moveTo(x, y)); }
function dot(g, x, y, r, colour) { g.fillStyle = colour; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill(); }
function place(p, d) {
  let j = 1; while (j < 3 && d > p.sizes[j]) j++;
  const t = (d - p.sizes[j - 1]) / (p.sizes[j] - p.sizes[j - 1] || 1), [a, b] = [p.points[j - 1], p.points[j]];
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
}
function fire(count = 1, colour = "#ffe3bd") {
  if (calm.matches || !paths.length) return;
  for (let i = 0; i < count && pulses.length < 70; i++) {
    const p = Math.floor(Math.random() * paths.length);
    pulses.push({ p, d: -Math.random() * (count > 4 ? 90 : 0), speed: 230 + Math.random() * 190, colour });
  }
}
function frame(now) {
  if (!visible || document.hidden) { looping = false; return; }
  const dt = Math.min((now - last) / 1000, .05); last = now;
  if (now > next) { fire(); next = now + 170 + Math.random() * 260; }
  live.clearRect(0, 0, W, H);
  live.lineWidth = 3; live.lineJoin = "round"; live.strokeStyle = "#f5c78e";
  paths.forEach((p, i) => {
    let near = 0;
    if (mouse) for (let j = 1; j < 4; j++) near = Math.max(near, 1 - away(mouse, p.points[j - 1], p.points[j]) / 70);
    glow[i] += (near - glow[i]) * Math.min(dt * 9, 1);
    if (glow[i] > .02) { live.globalAlpha = glow[i] * .9; trace(live, p); live.stroke(); }
  });
  pulses = pulses.filter(q => (q.d += q.speed * dt) < paths[q.p].size);
  for (const q of pulses) for (let k = 0; k < 6; k++) {
    if (q.d - k * 6 < 0) break;
    const [x, y] = place(paths[q.p], q.d - k * 6); live.globalAlpha = 1 - k / 6; dot(live, x, y, 3.4 - k * .35, q.colour);
  }
  live.globalAlpha = 1;
  requestAnimationFrame(frame);
}
function away([x, y], a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1], t = Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy || 1)));
  return Math.hypot(x - a[0] - dx * t, y - a[1] - dy * t);
}
function go() { if (visible && !looping && !calm.matches && !document.hidden) { looping = true; last = performance.now(); requestAnimationFrame(frame); } }
new ResizeObserver(route).observe(hero);
seen(hero, on => { visible = on; go(); });
document.addEventListener("visibilitychange", go);
hero.addEventListener("pointermove", e => { if (e.pointerType === "mouse") mouse = [e.pageX - hero.offsetLeft, e.pageY - hero.offsetTop]; }, { passive: true });
hero.addEventListener("pointerleave", () => { mouse = null; });

// ---------- the terminal ----------
const out = $("#out"), state = $("#state"), box = $("#cmd");
const OK = ["i", "✓ "], bar = (name, to) => ({ bar: name, to });
const SHOW = {
  setup: [["", "Choose a model\n  1. Qwen3.5 4B  2.7 GB  everyday\n  2. Qwen3.5 2B  1.3 GB  quick\n"], 700, bar("llama.cpp", "25 MB"), [OK, "llama.cpp is ready"], bar("Qwen3.5 4B", "2.7 GB"), [OK, "Qwen3.5 4B is downloaded"], 500, [OK, "Answer   Hello there!"], 350, [OK, "Tools    working"], 350, [OK, "OpenCode connected\n"], [OK, "Everything is set up"]],
  start: [["", "Which model?\n  1. Qwen3.5 4B    (recommended)\n  2. Gemma 4 26B\n"], 600, bar("Loading", "Qwen3.5 4B"), [OK, "Ready: Qwen3.5 4B is running\n"], ["u", "Next steps\n  In OpenCode, choose the model\n  whose name ends in (local)."]],
  stop: [500, [OK, "Stopped Qwen3.5 4B\n"], [OK, "All models are stopped"]],
  run: [["u", "Chatting with Qwen3.5 4B. Type /exit to stop.\n"], 400, ["b", "you    "], ["", "Explain RAM in one sentence.\n", 1], 700, ["b", "model  "], ["", "RAM is your computer's desk: the bigger it is, the more it can work on at once.\n", 2]],
  image: [["", "a red bicycle by a lake\n"], ["u", "  Type    Photo\n  Light   Golden sunset\n  Size    Small, 512 x 512\n"], 500, bar("Drawing", "8 steps"), [OK, "Saved in Pictures/local-ai\n"], ["u", "The real thing takes about 11 minutes on a laptop without a graphics card."]],
  ide: [["", "Code editors on this computer\n  1. VS Code\n  2. Cursor\n"], 600, bar("Continue", "240 MB"), [OK, "VS Code can now use Qwen3.5 4B"], 300, [OK, "Cursor can now use Qwen3.5 4B"]],
  health: [["", "Model apps"], 250, [OK, "llama.cpp    on this computer only"], 250, ["", "Models"], [OK, "Running      Qwen3.5 4B"], 250, ["", "OpenCode"], [OK, "Connection   ready to use"], 250, [OK, "Safety       asks first\n"], [OK, "Everything looks good"]],
  "clear-memory": [["", "Memory to clear\n  Qwen3.5 4B   2.7 GB\n"], 500, [OK, "Memory cleared: 1 model unloaded\n"], ["u", "  Before  "], ["b", "██████████████"], ["u", "░░░░░░\n  Now     "], ["b", "███████"], ["u", "░░░░░░░░░░░░░"]],
  update: [bar("Checking", "latest"), [OK, "You already have the newest version\n"], ["u", "It never checks for updates by itself."]],
  help: [["", "Try one of these:\n"], ["b", "  setup    start    stop      run\n  image    ide      health    update\n  clear-memory\n"], ["u", "The real command has more. They're all listed on GitHub."]],
  sudo: [[["u", "✗ "], "Please run this without sudo.\n"], ["u", "local-ai never needs administrator rights."]],
  "rm -rf /": [["", "Nice try. This is only a demo,\nand local-ai asks before it deletes anything."]],
  hello: [["", "Hello, human. My whole world is 13 lines tall.\n"], ["u", "Type help to see what I can do."]],
};
const ALSO = { hi: "hello", chat: "run", picture: "image", editor: "ide", status: "health", "?": "help", "--help": "help", "rm -rf": "rm -rf /", upgrade: "update" };
let turn = 0;
function put(kind, text) { const el = document.createElement(kind || "span"); el.textContent = text; out.append(el); return el; }

async function play(typed) {
  const me = ++turn, same = () => me === turn;
  let name = typed.trim().toLowerCase().replace(/^local-ai\s*/, "").replace(/\s+/g, " ") || "help";
  if (name.startsWith("sudo")) name = "sudo"; else name = ALSO[name] || name;
  const script = SHOW[name] || SHOW[name.split(" ")[0]] || [["", `There's no command called '${name.slice(0, 40)}' in this demo.\n`], ["u", "Type help to see what works here."]];
  chip.className = "chip busy"; state.textContent = "Working"; out.textContent = "";
  put("b", "$ "); const line = put("", "");
  for (const c of (name === "sudo" || name[0] === "r" && name[1] === "m" ? "" : "local-ai ") + typed.trim().replace(/^local-ai\s*/i, "").slice(0, 60)) { line.textContent += c; await wait(16); if (!same()) return; }
  put("", "\n\n"); fire(16);
  for (const part of script) {
    if (typeof part === "number") { await wait(part); if (!same()) return; continue; }
    if (part.bar) {
      const row = put("u", "");
      for (let i = 0; i <= 10; i++) { row.textContent = `  ${part.bar}  ${"█".repeat(i)}${"░".repeat(10 - i)}  ${part.to}`; if (i % 4 === 0) fire(3); await wait(100); if (!same()) return; }
      row.remove(); continue;
    }
    const [kind, text, slow] = part;
    if (Array.isArray(kind)) { put(kind[0], kind[1]); put("", text + "\n"); fire(5, "#8af5c4"); }
    else if (slow) { const el = put(kind, ""); for (const w of text.match(/\S+\s*/g)) { el.textContent += w; if (slow > 1) fire(1); await wait(slow > 1 ? 75 : 45); if (!same()) return; } }
    else put(kind, / $|[█░]$/.test(text) ? text : text + "\n");
    await wait(110); if (!same()) return;
  }
  chip.className = "chip ready"; state.textContent = "Demo. Nothing gets installed"; fire(22, "#8af5c4");
}
$("#ask").addEventListener("submit", e => { e.preventDefault(); play(box.value); box.value = ""; });
let back = null;
$("#back").addEventListener("click", () => { back.scrollIntoView({ block: "center", behavior: calm.matches ? "auto" : "smooth" }); back.focus({ preventScroll: true }); $("#back").hidden = true; });
document.addEventListener("click", e => {
  const b = e.target.closest("[data-run]"); if (!b) return;
  const listed = !!b.closest("#cmds"); $("#back").hidden = !listed; back = listed ? b : null;
  if (listed) chip.scrollIntoView({ block: "center", behavior: calm.matches ? "auto" : "smooth" });
  setTimeout(() => play(b.dataset.run), b.closest("#cmds") && !calm.matches ? 650 : 0);
});
if (!calm.matches) setTimeout(() => { if (!turn && visible) play("setup"); }, 1100);

// ---------- the board that builds itself ----------
const pcb = $("#pcb"), steps = $$("#steps li");
steps.forEach((li, i) => seen(li, (on, e) => {
  if (on) pcb.className = "pcb s" + (i + 1);
  else if (i === 0 && e.boundingClientRect.top > innerHeight / 2) pcb.className = "pcb s0";
}, { rootMargin: "-58% 0px -41% 0px" }));

// ---------- model finder: the same sums as the real command ----------
const GB = 1e9, GIB = 2 ** 30, RAMS = [4, 6, 8, 16, 24, 32, 48, 64, 96], CARDS = [6, 8, 12, 16, 24];
const MODELS = [["Qwen3.5 2B", 1.280835840, 1, "Small and quick, for simple questions"], ["Qwen3.5 4B", 2.740937888, 1, "Light, for everyday questions"], ["Qwen3.5 9B", 5.680522464, 1, "Smarter, best with a graphics card"], ["Gemma 4 26B", 13.613037280, 4 / 26, "Much smarter, and quick for its size"], ["Qwen3.6 35B", 22.134528992, 3 / 35, "The strongest here, and quick for its size"]];
function suggest(ram, card, mac) {
  const own = card ? Math.max(card * GIB - 2 * GB, 0) / GB : 0, limit = Math.max(own, ram * GIB / GB * (mac ? .65 : .5));
  const rows = MODELS.map(([name, size, share, about]) => {
    const fast = mac || (own > 0 && size <= own), work = size * share;
    return { name, size, about, fits: size * 1.05 + 1 <= limit, points: 2 * Math.log2(size + 1) - work * (fast ? .05 : .4) - (work > 4 && !fast ? 2 : 0) };
  });
  return { rows, best: rows.filter(r => r.fits).sort((a, b) => b.points - a.points)[0] };
}
const ram = $("#ram"), vram = $("#vram"), fit = $("#fit"), sticks = $$("#sticks i");
fit.replaceChildren(...MODELS.map(([name, size]) => {
  const li = document.createElement("li"), n = document.createElement("span"), d = document.createElement("div"), b = document.createElement("i"), t = document.createElement("span");
  n.textContent = name; t.textContent = size.toFixed(1) + " GB"; b.style.setProperty("--w", size / 22.134528992 * 100 + "%"); d.append(b); li.append(n, d, t); return li;
}));
function find() {
  const kind = $("[name=gpu]:checked").value, r = RAMS[ram.value], v = CARDS[vram.value], { rows, best } = suggest(r, kind === "card" ? v : 0, kind === "mac");
  $("#vbox").hidden = kind !== "card";
  ram.setAttribute("aria-valuetext", $("#ramout").textContent = r + " GB"); vram.setAttribute("aria-valuetext", $("#vout").textContent = v + " GB");
  sticks.forEach((s, i) => s.classList.toggle("on", i < +ram.value));
  $("#pickhint").textContent = best ? "local-ai setup would suggest" : "local-ai setup would say";
  $("#pick").textContent = best ? best.name : "Not enough memory";
  $("#about").textContent = best ? `${best.about}. A ${best.size.toFixed(1)} GB download.` : "The smallest model needs a computer with about 6 GB.";
  rows.forEach((x, i) => { fit.children[i].className = x === best ? "best" : x.fits ? "" : "no"; });
}
for (const el of [ram, vram, ...$$("[name=gpu]")]) el.addEventListener("input", find);
find();

// ---------- what you can do ----------
const tabs = $$("#tabs button"), views = [...$("#stage").children], chat = $("#chat span"), answer = chat.textContent;
let shown = 0, talk = 0;
tabs.forEach((t, i) => t.addEventListener("click", () => {
  shown = i;
  tabs.forEach((x, j) => x.setAttribute("aria-pressed", j === i)); views.forEach((x, j) => x.classList.toggle("on", j === i));
  if (i === 2) tell(); if (i === 3) draw();
}));
async function tell() { const me = ++talk; chat.textContent = ""; for (const w of answer.match(/\S+\s*/g)) { await wait(65); if (me !== talk) return; chat.textContent += w; } }

// A little picture that appears out of noise in 8 steps, like the real picture model works.
const art = $("#art"), g = art.getContext("2d"), scene = document.createElement("canvas"); scene.width = 96; scene.height = 72;
{ const s = scene.getContext("2d"), box = (c, ...r) => { s.fillStyle = c; s.fillRect(...r); }, ring = (x, y, r) => { s.beginPath(); s.arc(x, y, r, 0, 7); s.stroke(); };
  ["#ff9d7a", "#ffb184", "#ffc692", "#ffd9a6"].forEach((c, i) => box(c, 0, i * 8, 96, 8)); s.fillStyle = "#fff3d6"; s.beginPath(); s.arc(70, 20, 7, 0, 7); s.fill();
  s.fillStyle = "#6f6fb8"; s.beginPath(); s.moveTo(0, 32); s.lineTo(18, 16); s.lineTo(34, 28); s.lineTo(50, 19); s.lineTo(76, 32); s.fill();
  box("#4d86c9", 0, 32, 96, 20); for (let i = 0; i < 9; i++) box(i % 2 ? "#ffd9a6" : "#79a9de", 62 + (i * 5) % 10 - i / 2, 33 + i * 2, 10 - i / 2, 1);
  box("#3f7d5d", 0, 52, 96, 20); box("#58996f", 0, 52, 96, 2); for (let i = 0; i < 24; i++) box("#58996f", (i * 37) % 96, 56 + (i * 11) % 15, 1, 2);
  s.lineWidth = 2; s.strokeStyle = "#252a4a"; ring(28, 55, 9); ring(55, 55, 9);
  s.strokeStyle = "#e0342b"; s.lineWidth = 2.6; s.beginPath(); s.moveTo(28, 55); s.lineTo(35, 41); s.lineTo(50, 41); s.lineTo(41, 55); s.lineTo(28, 55); s.moveTo(35, 41); s.lineTo(41, 55); s.moveTo(55, 55); s.lineTo(49, 36); s.stroke();
  box("#252a4a", 31, 38, 8, 2); box("#252a4a", 47, 34, 8, 2); }
const clean = scene.getContext("2d").getImageData(0, 0, 96, 72).data;
let drawing = 0;
async function draw() {
  const me = ++drawing, noise = Array.from({ length: 96 * 72 * 3 }, () => Math.random() * 255);
  for (let step = calm.matches ? 8 : 0; step <= 8; step++) {
    const px = g.createImageData(96, 72), keep = (step / 8) ** 1.5;
    for (let i = 0; i < 96 * 72; i++) { for (let c = 0; c < 3; c++) px.data[i * 4 + c] = clean[i * 4 + c] * keep + noise[i * 3 + c] * (1 - keep); px.data[i * 4 + 3] = 255; }
    g.putImageData(px, 0, 0); $("#artstep").textContent = step < 8 ? `Drawing, step ${step + 1} of 8` : "\"a red bicycle by a lake\" (an illustration)";
    await wait(230); if (me !== drawing) return;
  }
}
$("#again").addEventListener("click", draw);

// ---------- copy buttons ----------
for (const b of $$(".copy button")) b.addEventListener("click", async () => {
  const show = (icon, text) => { $("use", b).setAttribute("href", "#i-" + icon); $("span", b).textContent = text; b.classList.toggle("ok", icon === "done"); };
  try { await navigator.clipboard.writeText($("code", b.parentElement).textContent); show("done", "Copied"); }
  catch { getSelection().selectAllChildren($("code", b.parentElement)); show("copy", "Selected"); }
  setTimeout(() => show("copy", "Copy"), 1800);
});

// ---------- menu ----------
const menu = $("#menu"), mark = $(".mark"), links = $$("a", menu);
function point() {
  const a = $("[aria-current]", menu);
  mark.style.opacity = a ? 1 : 0;
  if (a) { mark.style.width = a.offsetWidth + "px"; mark.style.transform = `translateX(${a.offsetLeft}px)`; }
}
for (const part of $$("main > section")) seen(part, on => {
  if (!on) return;
  for (const a of links) a.hash === "#" + part.id ? a.setAttribute("aria-current", "true") : a.removeAttribute("aria-current");
  point();
}, { rootMargin: "-45% 0px -54% 0px" });
new ResizeObserver(point).observe(menu);
menu.addEventListener("click", e => { if (e.target.closest("a") && menu.matches(":popover-open")) menu.hidePopover(); });
}
