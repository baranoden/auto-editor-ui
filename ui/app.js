"use strict";
const $ = (s) => document.querySelector(s);
const DEFAULTS = {
  method: "audio", words: "", expr: "", stream: "all", threshold: 4, motion: 2, black: 98,
  before: 0.2, after: 0.2, mincut: 0.2, minclip: 0.1,
  silent: "cut", silentSpeed: 8, active: "nil", activeSpeed: 1.25, tape: false,
  fxActive: [], fxSilent: [], rules: [],
  transition: "", transDur: 0.3, transMin: 1,
  whModel: "ggml-small.bin", whLang: "auto", whPrompt: "", whSplit: false, whTranslate: false, updates: true,
  export: "video", tlname: "", quality: "auto", crf: 20, codec: "auto", normalize: "", lufs: -16, peak: -3,
  preset: "", scale: 1, resolution: "", fps: "", bg: "#000000", audioBitrate: "", mix: false,
  outdir: "", license: "", extra: "",
};
// Eylemler: ad -> [görünen ad, [[alan, varsayılan, ipucu], ...]]. Kaynak: auto-editor src/action.nim
const RAMP = "1..1.3 = changes gradually";
const FX = {
  "Video": {
    zoom: ["Zoom", [["Factor", "1..1.2", RAMP]]],
    text: ["Text", [["Text", "Hello", ""], ["Size", "size=8", ""], ["Position", "align=bottom", "top, center, bottom-left…"], ["Color", "color=white", ""]]],
    burn: ["Burn in subtitles", [["File", "", "empty = its own subtitles"], ["Size", "size=6", ""], ["Position", "align=bottom", ""], ["Color", "color=white", ""]]],
    opacity: ["Opacity", [["Value", "0..1", "0–1"]]],
    brightness: ["Brightness", [["Value", "0.1", "-1 to 1"]]],
    contrast: ["Contrast", [["Value", "1.2", "1 = unchanged"]]],
    saturation: ["Saturation", [["Value", "1.3", "0 = grayscale"]]],
    brighthue: ["Luma", [["Value", "0.1", "-1 to 1"]]],
    blur: ["Blur", [["Amount", "10", "0..20"]]],
    pixelate: ["Pixelate", [["Block", "24", "px"]]],
    confine: ["Limit following effects to an area", [["X", "400", "px"], ["Y", "300", "px"], ["Width", "200", "px"], ["Height", "80", "px"]]],
    mask: ["Mask", [["X", "0", "px"], ["Y", "0", "px"], ["Width", "600", "px"], ["Height", "600", "px"], ["Corner radius", "0", "-1 = ellipse"], ["Softness", "0", "px"]]],
    drawbox: ["Draw box", [["X", "0", "px"], ["Y", "0", "px"], ["Width", "400", "px"], ["Height", "200", "px"], ["Color", "black", ""]]],
    rotate: ["Rotate (grows the frame)", [["Degrees", "90", ""]]],
    turn: ["Tilt (keeps the frame)", [["Degrees", "5", ""]]],
    spin: ["Spin", [["Start/rate", "0/120", "degrees/s"]]],
    scale: ["Scale", [["Width", "0.8", ""], ["Height", "", "empty = same"]]],
    hflip: ["Flip horizontally", []], vflip: ["Flip vertically", []], invert: ["Invert colors", []], erosion: ["Erode", []],
    lens: ["Fisheye", [["k1", "-0.5", "-1 to 1"], ["k2", "0", ""]]],
    aberration: ["Chromatic aberration", [["Horizontal", "5", "px"], ["Vertical", "0", "px"]]],
    chromakey: ["Green screen", [["Color", "green", ""], ["Similarity", "0.25", "0–1"], ["Softness", "0", "0–1"]]],
    colorkey: ["Remove a flat color", [["Color", "green", ""], ["Similarity", "0.25", "0–1"], ["Softness", "0", "0–1"]]],
    confetti: ["Confetti", [["Count", "200", "1–400"]]],
  },
  "Audio": {
    volume: ["Volume", [["Factor", "0.5", "1 = unchanged, 0..1 = fade in"]]],
    pitch: ["Pitch", [["Semitones", "3", "-24 to 24"]]],
    deesser: ["De-ess", [["Amount", "0.5", "0–1"], ["Maximum", "0.5", "0–1"], ["Frequency", "0.5", "0–1"]]],
    highpass: ["Cut rumble (high-pass)", [["Hz", "80", ""]]],
    lowpass: ["Cut hiss (low-pass)", [["Hz", "10000", ""]]],
    dehum: ["Remove mains hum", [["Hz", "50", "Europe 50, US 60"], ["Harmonics", "4", "1–16"]]],
    convolve: ["Impulse response (reverb)", [["File", "", ""]]],
  },
  "Other": {
    ease: ["Ease the following effects", [["Curve", "inout", "linear, in, out, inout"], ["Duration", "", "2sec"]]],
    speed: ["Speed", [["Factor", "1..2", ""]]],
    varispeed: ["Tape speed (changes pitch)", [["Factor", "1.25", "0.2–100"]]],
    add: ["Overlay a file (needs a license)", [["File", "", "logo.png"], ["X", "", "px"], ["Y", "", "px"], ["Scale", "", "0.25"]]],
    raw: ["Write my own", [["Action", "", "aberration:rh=8:bh=-8"]]],
  },
};
const FXALL = Object.assign({}, ...Object.values(FX));
const CUT = 99999;
const form = $("#form"), video = $("#video"), canvas = $("#canvas"), ctx = canvas.getContext("2d");

let settings = { ...structuredClone(DEFAULTS), ...BOOT.settings };
settings.whModel ||= DEFAULTS.whModel;
let files = [];        // {id,name,...,fps,manual,history,levels:{},chunks,error}
let cur = null;
let jobs = [];
let view = { start: 0, span: 1 };   // saniye
let sel = null;                     // {a,b} saniye
let drag = null;

async function api(route, data = {}) {
  let r;
  try {
    r = await fetch("/api/" + route, {
      method: "POST", headers: { "X-Token": BOOT.token, "Content-Type": "application/json" }, body: JSON.stringify(data),
    });
  } catch {
    throw new Error("The background program has stopped. Close this window and open the app again.");
  }
  const j = await r.json();
  if (!r.ok) throw new Error(j.error);
  return j;
}
let toastTimer;
function toast(msg) {
  $("#toast").textContent = msg;
  $("#toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("#toast").hidden = true), 7000);
}
const guard = (fn) => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message); } };
function debounce(fn, ms) { let t; return () => { clearTimeout(t); t = setTimeout(fn, ms); }; }
function clock(s) {
  s = Math.max(0, Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, ss = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}
const fmt = (v) => String(+(+v).toFixed(2));

// ---- Dosyalar ----
const pickFiles = guard(async () => {
  const { paths } = await api("pick");
  if (paths.length) await openPaths(paths);
});
async function openPaths(paths) {
  const r = await api("open", { paths });
  const restored = r.files.filter((f) => f.manual.length && !files.some((x) => x.id === f.id)).map((f) => f.name);
  addFiles(r.files);
  if (r.errors.length) toast(r.errors.join("\n"));
  else if (restored.length) toast(`Your earlier edits are back: ${restored.join(", ")}`);
}
function addFiles(list) {
  let first = null;
  for (const f of list) {
    let have = files.find((x) => x.id === f.id);
    if (!have) {
      const [n, d] = f.tb.split("/").map(Number);
      have = { ...f, fps: n / (d || 1), manual: f.manual || [], history: [], levels: {}, chunks: null, seq: 0 };
      files.push(have);
    }
    first ??= have;
  }
  if (first) select(first);
}
function select(f) {
  cur = f;
  hearing = heard = null;
  sel = null;
  video.pause();
  $("#empty").hidden = !!f;
  $("#timeline").hidden = !f;
  $("#stagemsg").hidden = true;
  if (f) {
    video.src = `/media?id=${f.id}&t=${BOOT.token}`;
    if (f.kind === "timeline") {
      video.removeAttribute("src"); video.load(); $("#timeline").hidden = true;
      stageMsg("This is a timeline file. It is already edited, so it isn’t cut here. Export it from the Output tab.");
    } else if (!f.video) stageMsg("Audio file");
    view = { start: 0, span: f.duration };
    resize();
    refresh();
  } else {
    video.removeAttribute("src");
    video.load();
  }
  renderFiles();
  fillForm();
  renderFx();
  loadCues();
  updateCommand();
}
function stageMsg(t) { $("#stagemsg").textContent = t; $("#stagemsg").hidden = false; }
video.addEventListener("error", () => {
  if (cur && video.getAttribute("src"))
    stageMsg("The browser can’t play this format. The waveform, cuts and export still work.");
});
function renderFiles() {
  $("#filelist").replaceChildren(...files.map((f) => {
    const li = document.createElement("li");
    li.classList.toggle("on", f === cur);
    const b = document.createElement("button");
    b.className = "open"; b.title = f.path;
    const name = document.createElement("b"), small = document.createElement("small");
    name.textContent = f.name;
    small.textContent = f.kind === "timeline" ? "timeline file" : f.chunks ? `${clock(f.duration)} → ${clock(outLength(f))}` : clock(f.duration);
    b.append(name, small);
    b.onclick = () => f !== cur && select(f);
    const x = document.createElement("button");
    x.className = "x"; x.textContent = "✕"; x.setAttribute("aria-label", `Remove ${f.name} from the list`);
    x.onclick = () => {
      const i = files.indexOf(f);
      files.splice(i, 1);
      if (f === cur) select(files[Math.min(i, files.length - 1)] || null); else renderFiles();
    };
    li.append(b, x);
    return li;
  }));
  $("#export").disabled = !cur;
  $("#exportall").hidden = files.length < 2;
  $("#exportall").textContent = `Export all ${files.length} files`;
}

// ---- Analiz ----
async function refresh() {
  const f = cur;
  if (!f || f.kind === "timeline") return;
  const seq = ++f.seq, kind = settings.method === "motion" ? "motion" : "audio";
  if (!f.chunks || !f.levels[kind]) waveMsg(f.levels[kind] ? "Working out the cuts…" : kind === "motion" ? "Analyzing motion…" : "Analyzing audio…");
  try {
    if (!f.levels[kind]) {
      const { levels } = kind === "audio" && !f.audio ? { levels: [] } : await api("levels", { id: f.id, method: kind });
      f.levels[kind] = levels;
      renderQuiet();
      draw();
    }
    if (seq !== f.seq) return;
    const { chunks } = await api("analyze", { id: f.id, settings, manual: f.manual });
    if (seq !== f.seq) return;
    f.chunks = chunks;
    if (f === cur) waveMsg("");
  } catch (e) {
    if (seq !== f.seq) return;
    f.chunks = null;
    if (f === cur) waveMsg(e.message);
  }
  if (f === cur) { renderStats(); draw(); }
  renderFiles();
}
const refreshSoon = debounce(refresh, 120);
// Same rule as speech_threshold in wordfit.py
function quietThreshold(f) {
  const l = f?.levels.audio;
  if (!l?.length) return null;
  const v = 20 * Float32Array.from(l).sort()[Math.floor(l.length * 0.95)];
  return v < 3 ? Math.max(0.5, Math.round(v * 2) / 2) : null;
}
function renderQuiet() {
  const q = quietThreshold(cur);
  $("#quiet").hidden = !q || settings.threshold <= q || !["audio", "both", "wordcut"].includes(settings.method);
  $("#usequiet").textContent = `Use ${q}%`;
}
$("#usequiet").onclick = () => { settings.threshold = quietThreshold(cur); fillForm(); changed(); draw(); };
function waveMsg(t) { $("#wavemsg").textContent = t; $("#wavemsg").hidden = !t; }
const isCut = (speed) => speed >= CUT;
const outLength = (f) => f.chunks.reduce((t, [a, b, s]) => t + (isCut(s) ? 0 : (b - a) / s), 0) / f.fps;
function renderStats() {
  const el = $("#stats");
  if (!cur?.chunks) { el.textContent = ""; return; }
  const out = outLength(cur), pct = Math.round((1 - out / cur.duration) * 100);
  const cuts = cur.chunks.filter((c, i, all) => isCut(c[2]) && !(i && isCut(all[i - 1][2]))).length;
  const b = document.createElement("b");
  b.textContent = clock(out);
  el.replaceChildren(`${clock(cur.duration)} → `, b,
    (pct > 0 ? `, ${pct}% shorter` : pct < 0 ? `, ${-pct}% longer` : "") + (cuts ? `, ${cuts} ${cuts === 1 ? "cut" : "cuts"}` : ""));
}
function chunkAt(t) {
  const c = cur?.chunks, fr = t * (cur?.fps || 1);
  if (!c) return null;
  let lo = 0, hi = c.length - 1;
  while (lo <= hi) {
    const m = (lo + hi) >> 1;
    if (fr < c[m][0]) hi = m - 1; else if (fr >= c[m][1]) lo = m + 1; else return c[m];
  }
  return null;
}

// ---- Elle düzeltme ----
function applyManual(kind, a, b, fx) {
  const last = Math.round(cur.duration * cur.fps);
  const s = Math.max(0, Math.round(a * cur.fps)), e = Math.min(last, Math.round(b * cur.fps));
  if (e <= s) return;
  cur.history.push(cur.manual);
  const next = [];
  for (const m of cur.manual) {           // yeni aralık eskilerin üstüne yazar
    if (m.start < s) next.push({ ...m, end: Math.min(m.end, s) });
    if (m.end > e) next.push({ ...m, start: Math.max(m.start, e) });
  }
  if (kind !== "clear") next.push(fx ? { kind, start: s, end: e, fx } : { kind, start: s, end: e });
  cur.manual = next.sort((x, y) => x.start - y.start);
  sel = null;
  manualChanged();
}
function undo() { if (cur?.history.length) { cur.manual = cur.history.pop(); manualChanged(); } }
// One after another, so an older state never overwrites a newer one
let saving = Promise.resolve();
function saveEdits() {
  const { id, manual } = cur, data = { id, manual: structuredClone(manual) };
  saving = saving.then(() => api("edits", data)).catch((e) => toast("Your edits couldn’t be saved. " + e.message));
}
function manualChanged() { saveEdits(); renderFx(); draw(); refresh(); updateCommand(); }

// ---- Çizim ----
const RULER = 22;
let W = 0, H = 0;
function resize() {
  const r = canvas.getBoundingClientRect(), d = devicePixelRatio || 1;
  if (!r.width) return;
  W = r.width; H = r.height;
  canvas.width = W * d; canvas.height = H * d;
  ctx.setTransform(d, 0, 0, d, 0, 0);
  draw();
}
new ResizeObserver(resize).observe(canvas);
const xOf = (t) => ((t - view.start) / view.span) * W;
const tOf = (x) => view.start + (x / W) * view.span;
// Karekök ölçek: konuşma ile sessizlik arasındaki fark küçük değerlerde de görünür
const yOf = (v) => H - Math.sqrt(Math.min(1, v)) * (H - RULER - 6);
const hasLine = () => ["audio", "motion", "both", "wordcut"].includes(settings.method);
const threshKey = () => (settings.method === "motion" ? "motion" : "threshold");

function draw() {
  if (!cur || !W) return;
  const f = cur, css = getComputedStyle(document.documentElement);
  const col = (n) => css.getPropertyValue(n).trim();
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = "#151412";
  ctx.fillRect(0, RULER, W, H - RULER);

  // cetvel
  const steps = [0.1, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600];
  const step = steps.find((s) => (s / view.span) * W > 64) || 7200;
  ctx.font = '11px "Segoe UI", sans-serif';
  for (let t = Math.floor(view.start / step) * step; t < view.start + view.span; t += step) {
    const x = xOf(t);
    ctx.fillStyle = col("--line"); ctx.fillRect(x, 14, 1, 8);
    ctx.fillStyle = col("--muted");
    ctx.fillText(step < 1 ? `${clock(Math.floor(t + 1e-6))},${Math.round((t + 1e-6) * 10) % 10}` : clock(t), x + 4, 13);
  }

  // korunan / hızlanan alan zemini
  const visible = (f.chunks || []).filter(([a, b]) => b / f.fps > view.start && a / f.fps < view.start + view.span);
  for (const [a, b, s] of visible) {
    if (isCut(s)) continue;
    const x = xOf(a / f.fps), w = xOf(b / f.fps) - x;
    ctx.fillStyle = "#f0b93a1c";
    ctx.fillRect(x, RULER, w, H - RULER);
    if (s !== 1 && w > 34) { ctx.fillStyle = col("--text"); ctx.fillText(`${fmt(s)}×`, x + 5, RULER + 15); }
  }

  // dalga
  const lv = f.levels[settings.method === "motion" ? "motion" : "audio"];
  if (lv) {
    let ci = 0;
    for (let x = 0; x < W; x += 2) {
      const i0 = Math.floor(tOf(x) * f.fps), i1 = Math.max(i0 + 1, Math.floor(tOf(x + 2) * f.fps));
      let peak = 0;
      for (let i = Math.max(0, i0); i < i1 && i < lv.length; i++) if (lv[i] > peak) peak = lv[i];
      while (ci < visible.length && visible[ci][1] <= i0) ci++;
      const c = visible[ci];
      ctx.fillStyle = c && i0 >= c[0] && !isCut(c[2]) ? col("--keep") : col("--cut");
      const y = yOf(peak);
      ctx.fillRect(x, y, 1.5, H - y);
    }
  }

  // elle düzeltmeler
  for (const m of f.manual) {
    const x = xOf(m.start / f.fps), w = Math.max(2, xOf(m.end / f.fps) - x);
    ctx.fillStyle = { cut: col("--bad"), keep: col("--good"), fx: "#7fb4e8" }[m.kind];
    ctx.fillRect(x, RULER, w, 3);
  }

  // eşik çizgisi (yalnızca eşik kullanan yöntemlerde)
  if (hasLine()) {
  const y = yOf(settings[threshKey()] / 100);
  ctx.strokeStyle = col("--text"); ctx.setLineDash([5, 4]); ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); ctx.setLineDash([]);
  const label = `Threshold ${fmt(settings[threshKey()])}%`, lw = ctx.measureText(label).width;
  ctx.fillStyle = "#151412e0"; ctx.fillRect(W - lw - 14, y - 18, lw + 10, 15);
  ctx.fillStyle = col("--text"); ctx.fillText(label, W - lw - 9, y - 6);
  }

  // seçim
  if (sel) {
    const x = xOf(sel.a), w = xOf(sel.b) - x;
    ctx.fillStyle = "#ffffff26"; ctx.fillRect(x, RULER, w, H - RULER);
    ctx.strokeStyle = "#fff"; ctx.strokeRect(x + 0.5, RULER + 0.5, w - 1, H - RULER - 1);
  }
  // oynatma başlığı
  const px = xOf(video.currentTime || 0);
  ctx.fillStyle = "#fff"; ctx.fillRect(px - 0.75, 8, 1.5, H - 8);
  ctx.beginPath(); ctx.moveTo(px - 5, 4); ctx.lineTo(px + 5, 4); ctx.lineTo(px, 13); ctx.fill();

  const menu = $("#selmenu");
  menu.hidden = !sel || !!drag;
  if (!menu.hidden) menu.style.left = Math.max(4, Math.min(W - menu.offsetWidth - 4, xOf((sel.a + sel.b) / 2) - menu.offsetWidth / 2)) + "px";
  $("#undo").hidden = !f.history.length;
  $("#clearmanual").hidden = !f.manual.length;
  const sc = $("#scroll");
  sc.disabled = view.span >= f.duration * 0.999;
  sc.value = sc.disabled ? 0 : view.start / (f.duration - view.span);
}
function setView(start, span) {
  span = Math.min(cur.duration, Math.max(Math.min(1, cur.duration), span));
  view = { span, start: Math.max(0, Math.min(cur.duration - span, start)) };
  draw();
}
function zoom(k, at = video.currentTime) {
  if (!cur) return;
  if (at < view.start || at > view.start + view.span) at = view.start + view.span / 2;
  const span = Math.min(cur.duration, Math.max(Math.min(1, cur.duration), view.span * k));
  setView(at - ((at - view.start) / view.span) * span, span);
}

// ---- Fare ----
const pos = (e) => { const r = canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
const nearLine = (y) => hasLine() && Math.abs(y - yOf(settings[threshKey()] / 100)) < 6;
const clampT = (t) => Math.max(0, Math.min(cur.duration, t));
canvas.addEventListener("pointerdown", (e) => {
  if (!cur || e.button) return;
  const [x, y] = pos(e);
  canvas.setPointerCapture(e.pointerId);
  sel = null;
  drag = y < RULER ? { type: "seek" } : nearLine(y) ? { type: "thresh" } : { type: "sel", x, t: clampT(tOf(x)) };
  if (drag.type === "seek") seek(tOf(x));
  draw();
});
canvas.addEventListener("pointermove", (e) => {
  if (!cur) return;
  const [x, y] = pos(e);
  if (!drag) { canvas.style.cursor = y >= RULER && nearLine(y) ? "ns-resize" : "text"; return; }
  if (drag.type === "seek") seek(tOf(x));
  else if (drag.type === "thresh") {
    const v = ((H - y) / (H - RULER - 6)) ** 2 * 100;
    settings[threshKey()] = Math.max(0.5, Math.min(30, Math.round(v * 2) / 2));
    fillForm(); changed();
  } else if (Math.abs(x - drag.x) > 4 || sel) {
    const t = clampT(tOf(x));
    sel = { a: Math.min(drag.t, t), b: Math.max(drag.t, t) };
  }
  draw();
});
canvas.addEventListener("pointerup", () => {
  if (!drag) return;
  if (drag.type === "sel" && !sel) seek(drag.t);
  drag = null;
  draw();
});
canvas.addEventListener("pointercancel", () => { drag = null; draw(); });
canvas.addEventListener("dblclick", (e) => {
  const [x, y] = pos(e);
  const c = y > RULER && !nearLine(y) && chunkAt(tOf(x));
  if (!c) return;
  // hızlanan sessizlik de "sessiz" sayılır: çift tıklama onu normale döndürür
  const quiet = isCut(c[2]) || (settings.silent === "speed" && Math.abs(c[2] - settings.silentSpeed) < 0.01);
  applyManual(quiet ? "keep" : "cut", c[0] / cur.fps, c[1] / cur.fps);
});
canvas.addEventListener("wheel", (e) => {
  if (!cur) return;
  e.preventDefault();
  if (e.ctrlKey) zoom(e.deltaY > 0 ? 1.25 : 0.8, tOf(pos(e)[0]));
  else setView(view.start + ((e.deltaY + e.deltaX) / 800) * view.span, view.span);
}, { passive: false });
$("#scroll").oninput = (e) => setView(e.target.value * (cur.duration - view.span), view.span);
$("#zoomin").onclick = () => zoom(0.5);
$("#zoomout").onclick = () => zoom(2);
$("#selmenu").onclick = (e) => { const k = e.target.dataset.kind; if (!k || !sel) return;
  if (k === "fx") { applyManual(k, sel.a, sel.b, [newFx("zoom")]); showTab("fx"); $("#fxranges").scrollIntoView({ block: "nearest" }); }
  else applyManual(k, sel.a, sel.b); };
$("#undo").onclick = undo;
$("#clearmanual").onclick = () => { cur.history.push(cur.manual); cur.manual = []; manualChanged(); };

// ---- Oynatma ----
// ---- Kesimleri dinleme ----
const AROUND = 1.5;      // seconds heard on each side of a cut
let hearing = null;      // {to, back} while one is playing
let heard = null;        // start of the last cut heard, where "next" continues from
function cutPoints() {
  const out = [], c = cur?.chunks || [];
  for (let i = 0; i < c.length; i++) {
    if (!isCut(c[i][2])) continue;
    const first = i;
    while (i + 1 < c.length && isCut(c[i + 1][2])) i++;
    if (first > 0 && i < c.length - 1) out.push({ a: c[first][0] / cur.fps, b: c[i][1] / cur.fps });
  }
  return out;
}
// The moment that is `amount` seconds of kept video away from t
function keptAway(t, amount, dir) {
  const c = (cur.chunks || []).filter((x) => !isCut(x[2])).map((x) => [x[0] / cur.fps, x[1] / cur.fps]);
  if (dir < 0) c.reverse();
  for (const [a, b] of c) {
    const from = dir < 0 ? Math.min(b, t) : Math.max(a, t), room = dir < 0 ? from - a : b - from;
    if (room <= 0) continue;
    if (room >= amount) return from + dir * amount;
    amount -= room; t = dir < 0 ? a : b;
  }
  return t;
}
function hearCut(dir) {
  if (!cur || cur.kind === "timeline") return;
  const from = heard ?? video.currentTime, all = cutPoints();
  const p = dir > 0 ? all.find((x) => x.a > from + 0.001) : all.findLast((x) => x.a < from - 0.001);
  if (!p) return toast(all.length ? (dir > 0 ? "That was the last cut." : "That was the first cut.") : "There are no cuts inside this video.");
  heard = p.a;
  hearing = { to: keptAway(p.b, AROUND, 1), back: p.b };
  video.currentTime = keptAway(p.a, AROUND, -1);
  video.play().catch(() => {});
}
$("#prevcut").onclick = () => hearCut(-1);
$("#nextcut").onclick = () => hearCut(1);

function seek(t) { hearing = heard = null; video.currentTime = clampT(t); draw(); }
function togglePlay() {
  if (!cur) return;
  hearing = heard = null;
  if (video.paused) video.play().catch(() => {}); else video.pause();
}
$("#play").onclick = togglePlay;
video.onplay = () => { $("#play").textContent = "Pause"; requestAnimationFrame(tick); };
video.onpause = () => { $("#play").textContent = "Play"; };
video.onseeked = video.ontimeupdate = () => { showTime(); if (video.paused) draw(); };
function showTime() { $("#time").textContent = `${clock(video.currentTime)} / ${clock(cur?.duration || 0)}`; }
function tick() {
  if (video.paused || !cur) return;
  if (hearing && !video.seeking && video.currentTime >= hearing.to - 0.02) {
    video.pause();
    video.currentTime = hearing.back;
    hearing = null;
    return;
  }
  let rate = 1;
  if (($("#skip").checked || hearing) && !video.seeking) {
    const c = chunkAt(video.currentTime);
    if (c && isCut(c[2])) {
      const end = c[1] / cur.fps;
      if (end >= cur.duration - 0.05) video.pause();
      else video.currentTime = end + 0.001;
    } else if (c) rate = Math.min(16, Math.max(0.0625, c[2]));
  }
  if (!video.seeking && video.playbackRate !== rate) video.playbackRate = rate;
  const t = video.currentTime;
  if (!drag && (t > view.start + view.span || t < view.start)) setView(t - view.span * 0.05, view.span);
  showTime();
  draw();
  requestAnimationFrame(tick);
}
addEventListener("keydown", (e) => {
  if (e.target.matches("input[type=text], select")) return;
  if (e.ctrlKey && e.key.toLowerCase() === "z") { e.preventDefault(); undo(); return; }
  if (e.ctrlKey || e.altKey || e.metaKey) return;
  if (e.code === "Space" && !e.target.matches("button, summary, input[type=checkbox]")) { e.preventDefault(); togglePlay(); }
  else if (cur && !e.target.matches("input") && e.key === "ArrowLeft") seek(video.currentTime - 1);
  else if (cur && !e.target.matches("input") && e.key === "ArrowRight") seek(video.currentTime + 1);
  else if (e.key === ",") hearCut(-1);
  else if (e.key === ".") hearCut(1);
  else if (e.key === "Escape" && sel) { sel = null; draw(); }
  else if (e.key === "Delete" && sel) applyManual("cut", sel.a, sel.b);
});

// ---- Ayarlar ----
function fillForm() {
  for (const el of form.elements) {
    if (!el.name) continue;
    if (el.type === "checkbox") el.checked = settings[el.name];
    else el.value = settings[el.name];
    if (el.type === "range") {
      const u = el.dataset.unit, v = fmt(settings[el.name]);
      el.parentElement.querySelector("output").textContent = v + u;
    }
  }
  form.querySelectorAll("[data-show]").forEach((el) => (el.hidden = !el.dataset.show.split(" ").includes(settings.method)));
  form.querySelectorAll("[data-export]").forEach((el) => (el.hidden = !el.dataset.export.split(" ").includes(settings.export)));
  const vid = ["video", "clips"].includes(settings.export), aud = vid || ["mp3", "wav"].includes(settings.export);
  form.querySelectorAll("[data-silent]").forEach((el) => (el.hidden = settings.silent !== "speed"));
  form.querySelectorAll("[data-active]").forEach((el) => (el.hidden = settings.active !== "speed"));
  $("#taperow").hidden = settings.silent !== "speed" && settings.active !== "speed";
  $("#silentcut").hidden = settings.silent !== "cut";
  $("#transopts").hidden = !settings.transition;
  $("#crfrow").hidden = !vid || settings.quality !== "crf" || settings.codec.includes("nvenc");
  $("#lufsrow").hidden = !aud || settings.normalize !== "ebu";
  $("#peakrow").hidden = !aud || settings.normalize !== "peak";
  $("#mixrow").hidden = !aud || !(cur?.audio > 1);
  const st = form.elements.stream, n = cur?.audio || 0;
  $("#streamrow").hidden = n < 2 || !["audio", "both", "wordcut"].includes(settings.method);
  st.replaceChildren(new Option("All", "all"), ...Array.from({ length: n }, (_, i) => new Option(`Track ${i + 1}`, i)));
  st.value = settings.stream;
  if (st.selectedIndex < 0) { settings.stream = "all"; st.value = "all"; }
  const v = cur?.video;
  $("#reslimit").hidden = !(vid && v && !settings.license && (Math.max(v.w, v.h) > 3200 || Math.min(v.w, v.h) > 1800));
  tickFillers();
  renderModels();
  renderQuiet();
  $("#license").textContent = settings.license ? settings.license.split("\\").pop() : "Choose license file";
  $("#licenseclear").hidden = !settings.license;
  $("#outdir").textContent = settings.outdir || "Next to the source file";
  $("#outdir").title = settings.outdir;
  $("#outdirclear").hidden = !settings.outdir;
}
const save = debounce(() => api("settings", { settings }).catch(() => {}), 500);
const updateCommand = debounce(async () => {
  if (!cur) { $("#command").textContent = "Choose a file first."; return; }
  try { $("#command").textContent = (await api("command", { id: cur.id, settings, manual: cur.manual })).command; }
  catch (e) { $("#command").textContent = e.message; }
}, 200);
function changed() { save(); refreshSoon(); updateCommand(); }
form.addEventListener("input", (e) => {
  const el = e.target;
  if (!el.name) return;
  if (el.name === "quality" && el.value === "crf" && settings.codec.includes("nvenc")) settings.codec = "h264";  // NVENC, CRF'yi yok sayıyor
  if (el.name === "codec" && el.value.includes("nvenc") && settings.quality === "crf") settings.quality = "auto";
  settings[el.name] = el.type === "checkbox" ? el.checked : el.type === "range" ? +el.value : el.value;
  fillForm(); changed(); draw();
});
form.addEventListener("submit", (e) => e.preventDefault());
$("#reset").onclick = () => { settings = { ...structuredClone(DEFAULTS), whModel: settings.whModel, license: settings.license, updates: settings.updates }; fillForm(); renderFx(); changed(); draw(); };
$("#outdir").onclick = guard(async () => {
  const { dir } = await api("pickdir");
  if (dir) { settings.outdir = dir; fillForm(); changed(); }
});
$("#outdirclear").onclick = () => { settings.outdir = ""; fillForm(); changed(); };
$("#copy").onclick = guard(async () => {
  await navigator.clipboard.writeText($("#command").textContent);
  $("#copy").textContent = "Copied";
  setTimeout(() => ($("#copy").textContent = "Copy command"), 1500);
});

// ---- Sekmeler ----
function showTab(name) {
  document.querySelectorAll("#tabs button").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === name));
  form.querySelectorAll("[data-pane]").forEach((p) => (p.hidden = p.dataset.pane !== name));
}
$("#tabs").onclick = (e) => e.target.dataset.tab && showTab(e.target.dataset.tab);

// ---- Efekt zincirleri ----
const newFx = (name) => ({ name, args: FXALL[name][1].map((a) => a[1]) });
const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
function linkBtn(text, fn) { const b = el("button", "link", text); b.type = "button"; b.onclick = fn; return b; }
const fxTouched = () => { save(); if (cur) saveEdits(); refreshSoon(); updateCommand(); };
function chainEditor(list) {
  const box = el("div");
  const redraw = () => { box.replaceWith(chainEditor(list)); fxTouched(); };
  list.forEach((fx, i) => {
    const def = FXALL[fx.name];
    if (!def) return;
    const item = el("div", "fxitem"), head = el("div", "fxhead");
    head.append(el("b", "", def[0]));
    if (i) head.append(linkBtn("Move up", () => { list.splice(i - 1, 2, list[i], list[i - 1]); redraw(); }));
    head.append(linkBtn("Delete", () => { list.splice(i, 1); redraw(); }));
    item.append(head);
    if (def[1].length) {
      const args = el("div", "fxargs");
      def[1].forEach(([label, , hint], k) => {
        const l = el("label", def[1].length === 1 || label === "Text" || label === "File" ? "wide" : "", label), inp = el("input");
        inp.type = "text"; inp.spellcheck = false; inp.value = fx.args[k] ?? ""; inp.placeholder = hint; inp.title = hint;
        inp.oninput = () => { fx.args[k] = inp.value; fxTouched(); };
        l.append(inp); args.append(l);
      });
      item.append(args);
    }
    box.append(item);
  });
  const add = el("select");
  add.setAttribute("aria-label", "Add effect");
  add.append(new Option("Add effect…", ""));
  for (const [group, items] of Object.entries(FX)) {
    const g = document.createElement("optgroup"); g.label = group;
    for (const [name, d] of Object.entries(items)) g.append(new Option(d[0], name));
    add.append(g);
  }
  add.onchange = () => { list.push(newFx(add.value)); redraw(); };
  box.append(add);
  return box;
}
function renderFx() {
  form.querySelectorAll("[data-chain]").forEach((d) => d.replaceChildren(chainEditor(settings[d.dataset.chain])));
  const ranges = (cur?.manual || []).filter((m) => m.kind === "fx");
  $("#nofx").hidden = ranges.length > 0;
  $("#fxranges").replaceChildren(...ranges.map((m) => {
    const g = el("div", "group"), head = el("div", "fxhead");
    head.append(el("b", "num", `${clock(m.start / cur.fps)} – ${clock(m.end / cur.fps)}`),
      linkBtn("Go to", () => seek(m.start / cur.fps)), linkBtn("Remove", () => applyManual("clear", m.start / cur.fps, m.end / cur.fps)));
    g.append(head, chainEditor(m.fx));
    return g;
  }));
  $("#rules").replaceChildren(...settings.rules.map((r, i) => {
    const g = el("div", "group"), head = el("div", "fxhead"), inp = el("input");
    head.append(el("b", "", `Rule ${i + 1}`), linkBtn("Remove", () => { settings.rules.splice(i, 1); renderFx(); fxTouched(); }));
    inp.type = "text"; inp.value = r.expr; inp.placeholder = "audio:-12dB"; inp.setAttribute("aria-label", "Condition");
    inp.oninput = () => { r.expr = inp.value; fxTouched(); };
    g.append(head, inp, chainEditor(r.fx));
    return g;
  }));
}
$("#addrule").onclick = () => { settings.rules.push({ expr: "audio:-12dB", fx: [newFx("zoom")] }); renderFx(); fxTouched(); };
$("#sample").onclick = guard(async () => {
  if (!cur) throw new Error("Choose a file first.");
  await api("sample", { id: cur.id, settings, manual: cur.manual, at: video.currentTime });
});

// ---- Altyazı ----
const wordList = () => settings.words.split(",").map((w) => w.trim()).filter(Boolean);
async function loadFillers(f) {
  let list;
  try { list = (await api("fillers", { id: f.id })).fillers; } catch { return; } // not one word per line
  if (f !== cur) return;
  $("#tofillers").hidden = !list.length;
  const box = el("div");
  box.append(...list.map(({ word, count }) => {
    const label = el("label"), check = el("input");
    check.type = "checkbox"; check.value = word;
    check.onchange = () => {
      const rest = wordList().filter((w) => w.toLowerCase() !== word);
      settings.words = (check.checked ? [...rest, word] : rest).join(", ");
      fillForm(); changed();
    };
    label.append(check, word, el("small", "", `${count}×`));
    return label;
  }));
  $("#fillers").replaceChildren(el("p", "hint", list.length ? "Filler words in this video:" : "No common filler words in this video."), ...(list.length ? [box] : []));
  tickFillers();
}
function tickFillers() {
  const on = wordList().map((w) => w.toLowerCase());
  document.querySelectorAll("#fillers input").forEach((c) => (c.checked = on.includes(c.value)));
}
$("#tofillers").onclick = () => { settings.method = "wordcut"; fillForm(); changed(); showTab("cut"); };
async function loadCues() {
  const f = cur;
  $("#cues").replaceChildren(); $("#burn").hidden = $("#tofillers").hidden = true; $("#fillers").replaceChildren();
  if (!f) { $("#cuesrc").textContent = "Choose a file first."; return; }
  let r;
  try { r = await api("cues", { id: f.id }); } catch (e) { r = { cues: [], source: "", error: e.message }; }
  if (f !== cur) return;
  $("#cuesrc").textContent = r.error || (r.cues.length ? `From ${r.source}. Click a line to go to it.` : "This file has no subtitles.");
  $("#burn").hidden = !r.cues.length || !f.video;
  if (r.cues.length) loadFillers(f);
  $("#cues").replaceChildren(...r.cues.map((c) => {
    const li = el("li"), go = el("button", "go");
    go.type = "button";
    go.append(el("small", "", clock(c.start)), c.text);
    go.onclick = () => seek(c.start);
    li.append(go, linkBtn("Cut", () => applyManual("cut", c.start, c.end)));
    return li;
  }));
}
$("#burn").onclick = () => { settings.fxActive.push(newFx("burn")); renderFx(); fxTouched(); showTab("fx"); };
const pickOne = (key, kind) => guard(async () => {
  const { path } = await api("pickone", { kind });
  if (path) { settings[key] = path; fillForm(); changed(); }
});
let models = [];
const mb = (n) => `${Math.round(n / 1e6)} MB`;
async function loadModels() { ({ models } = await api("models")); renderModels(); }
function renderModels() {
  const own = settings.whModel && !models.some((m) => m.name === settings.whModel), box = $("#whmodel");
  const m = models.find((x) => x.name === settings.whModel);
  box.replaceChildren(...models.map((x) => new Option(`${x.label} (${x.installed ? "ready" : mb(x.size)})`, x.name)),
    ...(own && models.length ? [new Option(settings.whModel.split("\\").pop(), settings.whModel)] : []),
    new Option("Choose my own file…", "own"));
  box.value = settings.whModel;
  const busy = jobs.some((j) => j.kind === "download" && j.state === "running" && j.name === m?.name);
  $("#getmodel").hidden = !m || m.installed;
  $("#download").disabled = busy;
  $("#download").textContent = busy ? "Downloading…" : m ? `Download (${mb(m.size)})` : "";
  $("#deletemodel").hidden = !m?.installed;
  $("#transcribe").disabled = !!m && !m.installed;
}
$("#whmodel").onchange = guard(async (e) => {
  if (e.target.value === "own") { try { await pickOne("whModel", "model")(); } finally { renderModels(); } }
  else { settings.whModel = e.target.value; save(); renderModels(); }
});
$("#download").onclick = guard(() => api("download", { name: settings.whModel }));
$("#deletemodel").onclick = guard(async () => { ({ models } = await api("deletemodel", { name: settings.whModel })); renderModels(); });
$("#license").onclick = pickOne("license", "license");
$("#licenseclear").onclick = () => { settings.license = ""; fillForm(); changed(); };
$("#transcribe").onclick = guard(async () => {
  if (!cur) throw new Error("Choose a file first.");
  await api("transcribe", { id: cur.id, whisper: {
    model: settings.whModel, language: settings.whLang, prompt: settings.whPrompt, split: settings.whSplit, translate: settings.whTranslate } });
});
$("#clearcache").onclick = guard(async () => { await api("clearcache"); $("#clearcache").textContent = "Cache cleared"; });
$("#mic").onclick = guard(async () => {
  $("#mic").disabled = true; $("#mic").textContent = "Recording (Ctrl+C to stop)";
  try { await openPaths([(await api("mic")).path]); }
  finally { $("#mic").disabled = false; $("#mic").textContent = "Record microphone"; }
});

// ---- Dışa aktarma ----
const startExport = guard((list) => api("export", { settings, items: list.map((f) => ({ id: f.id, manual: f.manual })) }));
$("#export").onclick = () => startExport([cur]);
$("#exportall").onclick = () => startExport(files);
const STATE = { waiting: "Waiting", done: "Done", error: "Failed", cancelled: "Cancelled" };
function renderJobs() {
  $("#jobs").replaceChildren(...jobs.slice().reverse().map((j) => {
    const li = document.createElement("li");
    li.className = j.state;
    const top = document.createElement("div"), name = document.createElement("b"), st = document.createElement("span");
    top.className = "top"; st.className = "state num";
    name.textContent = j.output ? j.output.split("\\").pop() : j.name;
    if (j.kind === "download") name.textContent = j.name === ENGINE ? "auto-editor" : models.find((m) => m.name === j.name)?.label.split(",")[0] + " speech model";
    if (j.kind === "sample") name.textContent = "Sample: " + j.name;
    name.title = j.output || j.name;
    st.textContent = STATE[j.state] || (j.kind === "transcribe" ? "Transcribing" : "") + (j.kind === "transcribe" && !j.progress ? "" : `${j.kind === "transcribe" ? " " : ""}${Math.round(j.progress * 100)}%`) + (j.eta > 1 ? `, ${clock(j.eta)} left` : "");
    top.append(name, st);
    li.append(top);
    if (j.state === "running") { const p = document.createElement("progress"); if (j.kind !== "transcribe" || j.progress) p.value = j.progress; li.append(p); }
    if (j.error) { const p = document.createElement("div"); p.className = "err"; p.textContent = j.error; li.append(p); }
    const acts = document.createElement("div");
    acts.className = "acts";
    const act = (label, route) => {
      const b = document.createElement("button");
      b.className = "link"; b.textContent = label; b.onclick = guard(() => api(route, { job: j.id }));
      acts.append(b);
    };
    if (j.state === "done") { if (j.kind !== "download") act("Open", "play"); act("Show in folder", "reveal"); }
    if (j.state === "waiting" || j.state === "running") act("Cancel", "cancel");
    if (acts.children.length) li.append(acts);
    return li;
  }));
}
new EventSource(`/events?t=${BOOT.token}`).onmessage = (e) => {
  const before = jobs;
  jobs = JSON.parse(e.data);
  renderJobs();
  if (!BOOT.engine) { renderEngine(); if (jobs.some((j) => j.name === ENGINE && j.state === "done")) guard(engineReady)(); }
  if (jobs.some((j) => j.kind === "download" && before.find((b) => b.id === j.id)?.state !== j.state)) loadModels().catch(() => {});
  // döküm bitince altyazı listesi ve kesimler yenilenir
  if (jobs.some((j) => j.kind === "transcribe" && j.state === "done" && j.file === cur?.id && before.find((b) => b.id === j.id && b.state !== "done"))) { loadCues(); refresh(); }
};

// ---- Başlangıç ----
$("#add").onclick = $("#add2").onclick = pickFiles;
const hasFiles = (e) => e.dataTransfer?.types.includes("Files");
let dragDepth = 0;
addEventListener("dragenter", (e) => { if (hasFiles(e)) { dragDepth++; $("#dropzone").hidden = false; } });
addEventListener("dragleave", (e) => { if (hasFiles(e) && --dragDepth <= 0) { dragDepth = 0; $("#dropzone").hidden = true; } });
addEventListener("dragover", (e) => e.preventDefault());
addEventListener("drop", guard(async (e) => {
  e.preventDefault();
  dragDepth = 0; $("#dropzone").hidden = true;
  const list = [...e.dataTransfer.files].map((f) => ({ name: f.name, size: f.size, modified: f.lastModified }));
  if (!list.length) return;
  const { paths, missing } = await api("dropped", { files: list });
  if (paths.length) await openPaths(paths);
  if (missing.length) toast(`Couldn’t find where ${missing.join(", ")} is. Open it with “Add files”.`);
}));
showTab("cut");
fillForm();
renderFx();
loadCues();
loadModels().catch(() => {});
updateCommand();
renderFiles();
const ENGINE = "auto-editor.exe";
let waiting = BOOT.waiting;
function renderEngine() {
  const busy = jobs.some((j) => j.kind === "download" && j.name === ENGINE && j.state === "running");
  $("#setup").hidden = !!BOOT.engine;
  $("#intro").hidden = !BOOT.engine;
  $("#add").disabled = $("#mic").disabled = !BOOT.engine;
  $("#getengine").disabled = busy;
  $("#getengine").textContent = busy ? "Downloading…" : `Download auto-editor (${mb(BOOT.engineSize)})`;
  $("#ver").textContent = BOOT.engine;
}
async function engineReady() {
  BOOT.engine = (await api("engine")).engine;
  renderEngine();
  if (BOOT.engine && waiting.length) { const paths = waiting; waiting = []; await openPaths(paths); }
}
$("#getengine").onclick = guard(() => api("download", { name: ENGINE }));
renderEngine();
addFiles(BOOT.files);
$("#appver").textContent = BOOT.version;
if (settings.updates) api("newer").then(({ version }) => {
  $("#newer").hidden = !version;
  $("#newer").textContent = `Version ${version} is available`;
}).catch(() => {});
