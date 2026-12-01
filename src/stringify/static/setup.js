// Setup screen: circle cropper, settings form, palette panel, generate button.
import { api, el, navigate, planLinks } from "/static/app.js";

const DEFAULTS = {
  diameter_mm: 500, num_pins: 288, board: "white", thread_width_mm: 0.41, cell_mm: 1.75,
  target_lines: 2000, chunk_size: 60, min_pin_skip: 0, brightness: 0, contrast: 1, gamma: 1, lookahead: 3, density: 0,
  focus: 0, focus_x: 0, focus_y: 0, focus_r: 0.5, detail: 0,
  method: "blend", sep_colors: 0, sep_assign: [], sep_strict: 0.3,
};
const FOCUS_SLIDERS = [
  { key: "focus", label: "Focus strength", min: 0, max: 1, step: 0.05, pct: true,
    help: "How much more the planner cares about getting things right inside the dashed focus circle (up to 4× at its centre, fading out to normal at its edge). 0% = off." },
  { key: "detail", label: "Detail boost", min: 0, max: 1, step: 0.05, pct: true,
    help: "Sharpens fine detail (eyes, lips, edges) inside the focus circle before planning. The round preview shows the effect." },
];
const STRICT_SLIDER = { key: "sep_strict", label: "Keep threads in their areas", min: 0, max: 1, step: 0.05, pct: true,
  help: "How strongly each thread is kept inside the areas you gave it. Higher = cleaner color areas, but straight lines can't avoid every crossing, so very high may leave gaps." };

// Number fields. int:true fields are sent as integers.
const BASIC_FIELDS = [
  { key: "diameter_mm", label: "Board diameter", unit: "mm", step: 1, min: 50, int: false,
    help: "Width of your round board, edge to edge." },
  { key: "num_pins", label: "Pins", unit: "", step: 1, min: 3, int: true,
    help: "How many nails go around the edge. They are shown on the photo as small dots." },
  { key: "thread_width_mm", label: "Thread width", unit: "mm", step: 0.01, min: 0.05, int: false,
    help: "T135 ≈ 0.41 mm · size 277 ≈ 0.58 mm (est.)" },
  { key: "target_lines", label: "Total lines", unit: "", step: 100, min: 1, int: true,
    help: "How many strings to place in all. More lines means more detail and more work." },
  { key: "chunk_size", label: "Max lines per color turn", unit: "", step: 1, min: 1, int: true,
    help: "Maximum lines per colors" },
];
const ADVANCED_FIELDS = [
  { key: "cell_mm", label: "Cell size", unit: "mm", step: 0.05, min: 0.1, int: false,
    help: "How big an area the planner blends together, like your eye does from across the room. Keep it at least 3× the thread width (1.2–2 mm for 0.41 mm thread). Too small and tones can't blend, so faces come out flat and washed out." },
  { key: "lookahead", label: "Lookahead", unit: "lines", step: 1, min: 1, int: true,
    help: "How many lines the planner thinks ahead. Higher can look better but is slower." },
  { key: "min_pin_skip", label: "Minimum pin skip", unit: "pins", step: 1, min: 0, int: true,
    help: "Smallest jump between pins. 0 = auto." },
];
const DENSITY_SLIDER = { key: "density", label: "Fill density", min: 0, max: 1, step: 0.05, pct: true,
  help: "0% = only add lines that make the picture more accurate (it may stop before Total lines). Higher = cover more of the board for a fuller, denser look, trading a little accuracy. Around 40–60% works well; very high washes out detail." };
const SLIDERS = [
  { key: "brightness", label: "Brightness", min: -1, max: 1, step: 0.05, help: "Lighten or darken the whole photo." },
  { key: "contrast", label: "Contrast", min: 0.2, max: 3, step: 0.05, help: "Higher makes light and dark areas stand apart more." },
  { key: "gamma", label: "Gamma", min: 0.3, max: 3, step: 0.05, help: "Below 1 brightens the mid-tones, above 1 darkens them." },
];

const CONFIRM_TEXT = "You have build progress on this project. Regenerating will reset it. Continue?";

/** Start generation, asking for confirmation if build progress exists.
 *  Resolves to {job_id}, or null if the user declined. A running job throws Error with status 409,
 *  code "job_running" and activeJobId (the running generate job's id, or null if unknown). */
export async function postGenerate(pid) {
  try {
    return await api("POST", `/api/projects/${encodeURIComponent(pid)}/generate`);
  } catch (err) {
    if (err.status === 409 && err.message === "progress_exists") {
      if (!confirm(CONFIRM_TEXT)) return null;
      return await api("POST", `/api/projects/${encodeURIComponent(pid)}/generate?confirm=true`);
    }
    if (err.status === 409 && err.message === "job_running") {
      const e = new Error("Something is still running for this project. Wait for it to finish and try again.");
      e.status = 409;
      e.code = "job_running";
      e.activeJobId = null;
      try {
        const p = await api("GET", `/api/projects/${encodeURIComponent(pid)}`);
        e.activeJobId = p.active_job_id || null;
      } catch { /* keep the plain message */ }
      throw e;
    }
    throw err;
  }
}

export async function render(root, params) {
  const pid = params.id;
  const [project, inventory] = await Promise.all([
    api("GET", `/api/projects/${encodeURIComponent(pid)}`), api("GET", "/api/inventory")]);
  const img = await loadImage(`/api/projects/${encodeURIComponent(pid)}/image`);

  const state = {
    name: project.name,
    crop: { ...project.crop },
    settings: { ...DEFAULTS, ...project.settings },
    palette: project.palette.map((c) => ({ ...c })),
    inventory: inventory.map((c) => ({ ...c })),
  };
  const timers = new Set();      // intervals/timeouts to clear on leave
  let alive = true;

  // ---- autosave --------------------------------------------------------
  const status = el("span", { class: "status" });
  let saveTimer = null;
  let dirty = false;
  function setStatus(text, cls = "") { status.textContent = text; status.className = "status " + cls; }
  function scheduleSave() {
    dirty = true;
    edits++;
    setStatus("Saving…");
    clearTimeout(saveTimer);
    saveTimer = setTimeout(save, 500);
  }
  let inflight = null;     // promise of the PUT currently running
  let lastOk = true;       // did the most recent PUT succeed?
  let edits = 0;           // bumped on every edit; lets us spot edits made during a PUT
  async function put() {
    dirty = false;
    const seq = edits;
    try {
      const p = await api("PUT", `/api/projects/${encodeURIComponent(pid)}`, {
        name: state.name, crop: state.crop, settings: state.settings, palette: state.palette });
      lastOk = true;
      if (edits === seq) state.crop = { ...p.crop };   // adopt the server's clamped crop only if untouched since
      if (alive) { setStatus("Saved", "ok"); drawCropper(); refreshSeparation(); }
      return true;
    } catch (err) {
      lastOk = false;
      if (alive) setStatus(err.message, "error");
      return false;
    }
  }
  /** Resolves true only when the server holds the current state. */
  async function save() {
    clearTimeout(saveTimer);
    if (inflight) await inflight;
    if (!dirty && lastOk) return true;
    if (inflight) return save();
    inflight = put();
    try { return await inflight; } finally { inflight = null; }
  }

  // ---- header ----------------------------------------------------------
  const nameInput = el("input", { type: "text", value: state.name, "aria-label": "Project name",
    oninput: () => { state.name = nameInput.value; scheduleSave(); } });
  const head = el("div", { class: "setup-head" },
    el("a", { href: "#/" }, "← Projects"),
    el("div", { class: "title" }, nameInput), ...planLinks({ ...project, id: pid }), status);

  // ---- cropper ---------------------------------------------------------
  const canvas = el("canvas", { "aria-label": "Photo with board circle. Drag to move, scroll to resize." });
  const ctx = canvas.getContext("2d");
  const cropPanel = el("section", { class: "panel" },
    el("h2", {}, "1. Frame your photo"),
    el("p", { class: "hint" }, "Drag the circle to move it. Drag its right-hand handle or scroll to resize. The dots are the pins; pin 1 is at the top."),
    el("div", { class: "crop-wrap" }, canvas));

  const HANDLE_R = 8; // screen px
  function fitCanvas() {
    const w = Math.max(240, Math.floor(canvas.parentElement.clientWidth || 480));
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(w * (img.naturalHeight / img.naturalWidth) * dpr);
    canvas.style.height = (canvas.height / dpr) + "px";
  }
  const scale = () => canvas.width / img.naturalWidth;       // image px -> canvas px

  function clampCrop() {
    const c = state.crop;
    c.r = Math.max(10, Math.min(c.r, Math.min(img.naturalWidth, img.naturalHeight) / 2));
    c.cx = Math.min(Math.max(c.cx, c.r), img.naturalWidth - c.r);
    c.cy = Math.min(Math.max(c.cy, c.r), img.naturalHeight - c.r);
  }

  // Live image adjustments: the same math as imageprep.adjust (contrast around
  // 0.5, then brightness, clip, then gamma), applied per channel via a lookup table.
  const adjCache = { key: "", canvas: document.createElement("canvas") };
  function adjustLUT(b, c, g) {
    const lut = new Uint8ClampedArray(256);
    for (let v = 0; v < 256; v++) {
      const x = Math.min(1, Math.max(0, (v / 255 - 0.5) * c + 0.5 + b));
      lut[v] = Math.round(Math.pow(x, g) * 255);
    }
    return lut;
  }
  function adjustedImage(w, h) {
    const st = state.settings;
    const b = +st.brightness || 0, c = +st.contrast || 1, g = +st.gamma || 1;
    const bw = st.method === "bw";
    if (b === 0 && c === 1 && g === 1 && !bw) return img;
    const key = `${w}x${h}|${b}|${c}|${g}|${bw}`;
    if (adjCache.key !== key) {
      const ac = adjCache.canvas;
      ac.width = w; ac.height = h;
      const actx = ac.getContext("2d", { willReadFrequently: true });
      actx.drawImage(img, 0, 0, w, h);
      const data = actx.getImageData(0, 0, w, h);
      const px = data.data, lut = adjustLUT(b, c, g);
      for (let i = 0; i < px.length; i += 4) {
        px[i] = lut[px[i]]; px[i + 1] = lut[px[i + 1]]; px[i + 2] = lut[px[i + 2]];
        if (bw) px[i] = px[i + 1] = px[i + 2] = Math.round(0.2126 * px[i] + 0.7152 * px[i + 1] + 0.0722 * px[i + 2]);
      }
      actx.putImageData(data, 0, 0);
      adjCache.key = key;
    }
    return adjCache.canvas;
  }

  function drawCropper() {
    if (!canvas.width) return;
    const s = scale(), c = state.crop;
    const cx = c.cx * s, cy = c.cy * s, r = c.r * s;
    const dpr = window.devicePixelRatio || 1;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(adjustedImage(canvas.width, canvas.height), 0, 0, canvas.width, canvas.height);
    // darken outside the circle
    ctx.save();
    ctx.fillStyle = "rgba(0,0,0,0.6)";
    ctx.beginPath();
    ctx.rect(0, 0, canvas.width, canvas.height);
    ctx.arc(cx, cy, r, 0, Math.PI * 2, true);
    ctx.fill("evenodd");
    ctx.restore();
    ctx.lineWidth = 2 * dpr;
    ctx.strokeStyle = "#ffffff";
    ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.stroke();
    // pins: pin 1 at 12 o'clock, going clockwise
    const n = Math.max(3, state.settings.num_pins | 0);
    const dot = Math.max(1, Math.min(2.5 * dpr, (Math.PI * r / n) * 0.6));
    for (let i = 0; i < n; i++) {
      const a = -Math.PI / 2 + (2 * Math.PI * i) / n;
      ctx.fillStyle = i === 0 ? "#ff5a4f" : "#ffd23f";
      ctx.beginPath();
      ctx.arc(cx + r * Math.cos(a), cy + r * Math.sin(a), i === 0 ? dot * 1.8 : dot, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.font = `bold ${13 * dpr}px system-ui, sans-serif`;
    ctx.textAlign = "center";
    ctx.fillStyle = "#ff5a4f";
    ctx.strokeStyle = "rgba(0,0,0,.7)"; ctx.lineWidth = 3 * dpr;
    let ly = cy - r - 8 * dpr;
    if (ly < 14 * dpr) ly = cy - r + 20 * dpr;   // no room above: draw inside the ring
    ctx.strokeText("1", cx, ly);
    ctx.fillText("1", cx, ly);
    // resize handle on the right edge
    ctx.fillStyle = "#ffffff";
    ctx.strokeStyle = "#2f6f6a"; ctx.lineWidth = 3 * dpr;
    ctx.beginPath(); ctx.arc(cx + r, cy, HANDLE_R * dpr, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    if (focusOn()) {
      const f = focusImg();
      ctx.save();
      ctx.setLineDash([8 * dpr, 6 * dpr]);
      ctx.lineWidth = 2.5 * dpr; ctx.strokeStyle = "#4fd1ff";
      ctx.beginPath(); ctx.arc(f.x * s, f.y * s, f.r * s, 0, Math.PI * 2); ctx.stroke();
      ctx.restore();
      ctx.fillStyle = "#4fd1ff"; ctx.strokeStyle = "#0b3a4a"; ctx.lineWidth = 2 * dpr;
      ctx.beginPath(); ctx.arc((f.x + f.r) * s, f.y * s, (HANDLE_R - 2) * dpr, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    }
    drawAdjThumb();
  }

  // ---- detail focus circle (stored relative to the board: centre -1..1, radius 0..1) ----
  const focusOn = () => (+state.settings.focus > 0) || (+state.settings.detail > 0);
  function focusImg() {
    const c = state.crop, st = state.settings;
    return { x: c.cx + st.focus_x * c.r, y: c.cy + st.focus_y * c.r, r: st.focus_r * c.r };
  }
  function setFocusFromImg(x, y, r) {
    const c = state.crop, st = state.settings;
    const round = (v) => Math.round(v * 1000) / 1000;
    let fx = (x - c.cx) / c.r, fy = (y - c.cy) / c.r;
    const d = Math.hypot(fx, fy);
    if (d > 0.95) { fx *= 0.95 / d; fy *= 0.95 / d; }          // centre stays on the board
    st.focus_x = round(fx); st.focus_y = round(fy);
    if (r !== undefined) st.focus_r = round(Math.min(1, Math.max(0.05, r / c.r)));
  }

  // pointer position in image pixels
  function toImage(e) {
    const rect = canvas.getBoundingClientRect();
    const k = img.naturalWidth / rect.width;
    return { x: (e.clientX - rect.left) * k, y: (e.clientY - rect.top) * k, k };
  }
  let drag = null;
  function hitTest(p) {
    const c = state.crop;
    if (Math.hypot(p.x - (c.cx + c.r), p.y - c.cy) <= (HANDLE_R + 6) * p.k) return "resize";
    if (focusOn()) {
      const f = focusImg();
      if (Math.hypot(p.x - (f.x + f.r), p.y - f.y) <= (HANDLE_R + 6) * p.k) return "focus-resize";
      if (Math.hypot(p.x - f.x, p.y - f.y) <= f.r) return "focus-move";
    }
    if (Math.hypot(p.x - c.cx, p.y - c.cy) <= c.r) return "move";
    return null;
  }
  canvas.addEventListener("pointerdown", (e) => {
    const p = toImage(e), c = state.crop;
    const hit = hitTest(p);
    if (hit === "resize") drag = { mode: "resize" };
    else if (hit === "focus-resize") drag = { mode: "focus-resize" };
    else if (hit === "focus-move") { const f = focusImg(); drag = { mode: "focus-move", dx: p.x - f.x, dy: p.y - f.y }; }
    else if (hit === "move") drag = { mode: "move", dx: p.x - c.cx, dy: p.y - c.cy };
    else return;
    canvas.setPointerCapture(e.pointerId);
    e.preventDefault();
  });
  canvas.addEventListener("pointermove", (e) => {
    const p = toImage(e), c = state.crop;
    if (!drag) {
      const hit = hitTest(p);
      canvas.style.cursor = (hit === "resize" || hit === "focus-resize") ? "ew-resize" : hit ? "move" : "default";
      return;
    }
    if (drag.mode === "focus-move") {
      setFocusFromImg(p.x - drag.dx, p.y - drag.dy);
      drawCropper(); scheduleSave(); return;
    }
    if (drag.mode === "focus-resize") {
      const f = focusImg();
      setFocusFromImg(f.x, f.y, Math.hypot(p.x - f.x, p.y - f.y));
      drawCropper(); scheduleSave(); return;
    }
    if (drag.mode === "move") { c.cx = p.x - drag.dx; c.cy = p.y - drag.dy; }
    else {
      // keep the circle centered; the radius follows the pointer, then clamp to the image
      c.r = Math.hypot(p.x - c.cx, p.y - c.cy);
      const maxR = Math.min(c.cx, c.cy, img.naturalWidth - c.cx, img.naturalHeight - c.cy);
      c.r = Math.min(c.r, Math.max(10, maxR));
    }
    clampCrop(); drawCropper(); scheduleSave();
  });
  const endDrag = () => { drag = null; };
  canvas.addEventListener("pointerup", endDrag);
  canvas.addEventListener("pointercancel", endDrag);
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    state.crop.r *= e.deltaY < 0 ? 1.04 : 1 / 1.04;
    clampCrop(); drawCropper(); scheduleSave();
  }, { passive: false });
  const onResize = () => { fitCanvas(); drawCropper(); };
  window.addEventListener("resize", onResize);

  // ---- settings form ---------------------------------------------------
  // Cells much smaller than ~3 thread widths can't represent blended tones.
  function checkCellSize() {
    const cell = +state.settings.cell_mm, w = +state.settings.thread_width_mm;
    const min = Math.round(3 * w * 100) / 100;
    const bad = cell > 0 && w > 0 && cell < 3 * w;
    cellWarn.classList.toggle("hidden", !bad);
    if (bad) cellWarn.textContent = `Heads up: cell size ${cell} mm is too small for ${w} mm thread, so tones can't blend and the result will look flat and washed out. Use at least ${min} mm (Advanced → Cell size); 1.5 mm works well.`;
  }
  function numberField(f) {
    const input = el("input", { type: "number", step: f.step, min: f.min, value: state.settings[f.key] });
    input.addEventListener("input", () => {
      if (input.value.trim() === "") return;
      const v = f.int ? parseInt(input.value, 10) : parseFloat(input.value);
      if (Number.isNaN(v)) return;
      state.settings[f.key] = v;
      if (f.key === "num_pins") drawCropper();
      if (f.key === "cell_mm" || f.key === "thread_width_mm") checkCellSize();
      scheduleSave();
    });
    return el("label", { class: "field" },
      el("span", { class: "lbl" }, f.label, f.unit ? el("span", { class: "unit" }, ` (${f.unit})`) : null),
      input, el("span", { class: "help" }, f.help));
  }
  function boardToggle() {
    const mk = (val, text) => el("label", {},
      el("input", { type: "radio", name: "board", value: val, checked: state.settings.board === val,
        onchange: () => { state.settings.board = val; drawCropper(); scheduleSave(); } }), text);
    return el("div", { class: "field" },
      el("span", { class: "lbl" }, "Board background"),
      el("div", { class: "toggle" }, mk("black", "Black"), mk("white", "White")),
      el("div", { class: "help" }, "The color of the board under the thread. Light threads need a black board."));
  }
  const sliderInputs = [];
  // Small circular preview of the framed photo with the current adjustments.
  const adjThumb = el("canvas", { class: "adj-thumb", width: 440, height: 440, "aria-label": "Preview of the framed photo with adjustments" });
  function drawAdjThumb() {
    if (!canvas.width) return;
    const t = adjThumb.getContext("2d"), S = adjThumb.width, c = state.crop;
    const src = adjustedImage(canvas.width, canvas.height), s = scale();
    t.clearRect(0, 0, S, S);
    t.save();
    t.beginPath(); t.arc(S / 2, S / 2, S / 2 - 1, 0, Math.PI * 2); t.clip();
    t.fillStyle = state.settings.board === "black" ? "#000" : "#fff";
    t.fillRect(0, 0, S, S);
    t.drawImage(src, (c.cx - c.r) * s, (c.cy - c.r) * s, 2 * c.r * s, 2 * c.r * s, 0, 0, S, S);
    t.restore();
    const st = state.settings;
    if (st.method === "bw") previewLevels(t, S);
    if (+st.detail > 0) previewDetail(t, S, st);
    if (focusOn()) {
      t.save();
      t.setLineDash([6, 5]); t.lineWidth = 2; t.strokeStyle = "#4fd1ff";
      t.beginPath(); t.arc(S / 2 + st.focus_x * S / 2, S / 2 + st.focus_y * S / 2, st.focus_r * S / 2, 0, Math.PI * 2); t.stroke();
      t.restore();
    }
  }
  // Black & white auto-levels (like imageprep.bw_levels): darkest ~1% -> black, lightest ~1% -> white.
  function previewLevels(t, S) {
    const data = t.getImageData(0, 0, S, S), px = data.data, hist = new Uint32Array(256);
    let n = 0;
    for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
      if ((x + 0.5 - S / 2) ** 2 + (y + 0.5 - S / 2) ** 2 > (S / 2 - 1) ** 2) continue;
      hist[px[(y * S + x) * 4]]++; n++;
    }
    let lo = 0, hi = 255, acc = 0;
    for (; lo < 255 && (acc += hist[lo]) < n * 0.01; lo++);
    acc = 0;
    for (; hi > 0 && (acc += hist[hi]) < n * 0.01; hi--);
    if (hi - lo < 3) return;
    for (let i = 0; i < px.length; i += 4) {
      const v = Math.max(0, Math.min(255, Math.round((px[i] - lo) * 255 / (hi - lo))));
      px[i] = px[i + 1] = px[i + 2] = v;
    }
    t.putImageData(data, 0, 0);
  }
  // Same unsharp mask as imageprep.detail_boost, scaled to the preview's size.
  const blurCanvas = document.createElement("canvas");
  function previewDetail(t, S, st) {
    blurCanvas.width = S; blurCanvas.height = S;
    const b = blurCanvas.getContext("2d", { willReadFrequently: true });
    b.filter = `blur(${(S / 160).toFixed(2)}px)`;
    b.drawImage(adjThumb, 0, 0);
    const orig = t.getImageData(0, 0, S, S), blur = b.getImageData(0, 0, S, S).data, px = orig.data;
    const fx = S / 2 + st.focus_x * S / 2, fy = S / 2 + st.focus_y * S / 2, fr = Math.max(1, st.focus_r * S / 2);
    const amt = 1.5 * st.detail;
    for (let y = 0; y < S; y++) {
      for (let x = 0; x < S; x++) {
        const d2 = ((x + 0.5 - fx) ** 2 + (y + 0.5 - fy) ** 2) / (fr * fr);
        if (d2 >= 1) continue;
        const m = amt * (1 - d2) * (1 - d2), i = (y * S + x) * 4;
        for (let k = 0; k < 3; k++) px[i + k] = px[i + k] + m * (px[i + k] - blur[i + k]);
      }
    }
    t.putImageData(orig, 0, 0);
  }
  function redrawAdjusted() { drawCropper(); }
  function sliderField(f) {
    const out = el("output", {}, fmt(state.settings[f.key] ?? 0, f));
    const input = el("input", { type: "range", min: f.min, max: f.max, step: f.step, value: state.settings[f.key] ?? 0 });
    input.addEventListener("input", () => {
      state.settings[f.key] = parseFloat(input.value);
      out.textContent = fmt(state.settings[f.key], f);
      redrawAdjusted();
      scheduleSave();
    });
    sliderInputs.push({ f, input, out });
    return el("div", { class: "field wide" },
      el("span", { class: "lbl" }, f.label),
      el("div", { class: "slider-row" }, input, out),
      el("span", { class: "help" }, f.help));
  }
  const fmt = (v, f) => (f && f.pct) ? `${Math.round(v * 100)}%` : (Math.round(v * 100) / 100).toString();

  const basics = el("section", { class: "panel" },
    el("h2", {}, "2. Board and thread"),
    el("div", { class: "fields" }, ...BASIC_FIELDS.slice(0, 2).map(numberField),
      boardToggle(), ...BASIC_FIELDS.slice(2).map(numberField), sliderField(DENSITY_SLIDER)));
  const adjust = el("section", { class: "panel" },
    el("h2", {}, "Image adjustments"),
    el("p", { class: "hint" }, "Tweak how the photo is read before the plan is made. The preview and the photo above update as you drag."),
    el("div", { class: "adj-layout" },
      el("div", { class: "fields" }, ...SLIDERS.map(sliderField),
        el("button", { type: "button", onclick: () => {
          for (const { f, input, out } of sliderInputs.filter(({ f }) => SLIDERS.includes(f))) {
            const v = DEFAULTS[f.key];
            state.settings[f.key] = v; input.value = v; out.textContent = fmt(v);
          }
          redrawAdjusted(); scheduleSave();
        } }, "Reset adjustments")),
      adjThumb));
  const focusPanel = el("section", { class: "panel" },
    el("h2", {}, "Detail focus"),
    el("p", { class: "hint" }, "Spend more lines where it matters, like a face. Raise Focus strength or Detail boost, then drag the dashed blue circle on the photo onto the face; drag its blue handle to resize it."),
    el("div", { class: "fields" }, ...FOCUS_SLIDERS.map(sliderField)));
  const advanced = el("details", { class: "panel" },
    el("summary", {}, "Advanced"),
    el("div", { class: "fields" }, ...ADVANCED_FIELDS.map(numberField)));

  // ---- palette ---------------------------------------------------------
  const paletteChips = el("div", { class: "chips" });
  const swatchBox = el("div", { class: "swatches" });
  const invEditor = el("div");
  const suggestMsg = el("span", { class: "hint", role: "status" });
  const kInput = el("input", { type: "number", min: 1, max: 12, step: 1, value: 3, "aria-label": "Number of colors" });
  const suggestBtn = el("button", { type: "button", onclick: runSuggest }, "Suggest colors");

  const sameHex = (a, b) => a.toUpperCase() === b.toUpperCase();
  const dotEl = (hex) => el("span", { class: "dot", style: `background:${hex}` });

  let lastPaletteKey = state.palette.map((c) => c.hex).join(",");
  function drawPalette() {
    const key = state.palette.map((c) => c.hex).join(",");
    if (key !== lastPaletteKey) { state.settings.sep_assign = []; lastPaletteKey = key; }
    if (typeof checkBw === "function") checkBw();
    paletteChips.replaceChildren(...(state.palette.length ? state.palette.map((c, i) =>
      el("span", { class: "chip" }, dotEl(c.hex), c.name,
        el("button", { type: "button", "aria-label": `Remove ${c.name}`, title: "Remove from palette",
          onclick: () => { state.palette.splice(i, 1); drawPalette(); scheduleSave(); } }, "×")))
      : [el("span", { class: "hint" }, "No colors yet. Click a swatch below, or let the app suggest some.")]));
    swatchBox.replaceChildren(...state.inventory.map((c) => {
      const idx = state.palette.findIndex((p) => sameHex(p.hex, c.hex));
      return el("button", { type: "button", class: "swatch" + (idx >= 0 ? " on" : ""),
        title: idx >= 0 ? "Click to remove from palette" : "Click to add to palette",
        "aria-pressed": idx >= 0 ? "true" : "false",
        onclick: () => {
          if (idx >= 0) state.palette.splice(idx, 1); else state.palette.push({ name: c.name, hex: c.hex.toUpperCase() });
          drawPalette(); scheduleSave();
        } }, dotEl(c.hex), c.name);
    }));
    generateBtn.disabled = state.palette.length === 0;
    generateHint.textContent = state.palette.length ? "" : "Add at least one thread color first.";
  }

  // inventory editor (saved to /api/inventory)
  const invStatus = el("span", { class: "hint" });
  let invTimer = null;
  function saveInventory() {
    invStatus.textContent = "Saving…"; invStatus.className = "hint";
    clearTimeout(invTimer);
    invTimer = setTimeout(async () => {
      try {
        await api("PUT", "/api/inventory", state.inventory);
        invStatus.textContent = "Saved";
      } catch (err) { invStatus.textContent = err.message; invStatus.className = "error"; }
    }, 500);
    drawPalette();
  }
  function drawInventory() {
    invEditor.replaceChildren(...state.inventory.map((c, i) => {
      const color = el("input", { type: "color", value: c.hex.toLowerCase(), "aria-label": `Color for ${c.name}`,
        oninput: () => { c.hex = color.value.toUpperCase(); saveInventory(); } });
      const name = el("input", { type: "text", value: c.name, "aria-label": "Color name",
        oninput: () => { c.name = name.value; saveInventory(); } });
      const del = el("button", { type: "button", class: "small danger",
        onclick: () => { state.inventory.splice(i, 1); drawInventory(); saveInventory(); } }, "Delete");
      return el("div", { class: "inv-row" }, color, name, del);
    }));
  }
  const newName = el("input", { type: "text", placeholder: "Color name, e.g. Navy" });
  const newColor = el("input", { type: "color", value: "#336699", "aria-label": "New color" });
  const addInv = () => {
    const name = newName.value.trim();
    if (!name) { newName.focus(); return; }
    state.inventory.push({ name, hex: newColor.value.toUpperCase() });
    newName.value = "";
    drawInventory(); saveInventory();
  };
  newName.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addInv(); } });

  // eyedropper: sample a spool photo
  const dropCanvas = el("canvas", { id: "eyedrop-canvas", class: "hidden" });
  const dropHint = el("p", { class: "hint hidden" }, "Click the thread in the photo to copy its color into the picker above.");
  const dropFile = el("input", { type: "file", accept: "image/*", class: "hidden",
    onchange: async () => {
      const f = dropFile.files[0];
      if (!f) return;
      const url = URL.createObjectURL(f);
      try {
        const im = await loadImage(url);
        const w = Math.min(520, im.naturalWidth);
        dropCanvas.width = w;
        dropCanvas.height = Math.round(w * im.naturalHeight / im.naturalWidth);
        dropCanvas.getContext("2d", { willReadFrequently: true }).drawImage(im, 0, 0, dropCanvas.width, dropCanvas.height);
        dropCanvas.classList.remove("hidden"); dropHint.classList.remove("hidden");
      } catch { dropHint.textContent = "Could not read that image."; dropHint.classList.remove("hidden"); }
      URL.revokeObjectURL(url);
      dropFile.value = "";
    } });
  dropCanvas.addEventListener("click", (e) => {
    const rect = dropCanvas.getBoundingClientRect();
    const x = Math.round((e.clientX - rect.left) * dropCanvas.width / rect.width);
    const y = Math.round((e.clientY - rect.top) * dropCanvas.height / rect.height);
    const x0 = Math.max(0, Math.min(dropCanvas.width - 5, x - 2));
    const y0 = Math.max(0, Math.min(dropCanvas.height - 5, y - 2));
    const d = dropCanvas.getContext("2d", { willReadFrequently: true }).getImageData(x0, y0, 5, 5).data;
    let r = 0, g = 0, b = 0;
    const n = d.length / 4;
    for (let i = 0; i < d.length; i += 4) { r += d[i]; g += d[i + 1]; b += d[i + 2]; }
    const h = (v) => Math.round(v / n).toString(16).padStart(2, "0");
    newColor.value = `#${h(r)}${h(g)}${h(b)}`;
  });

  // suggest colors
  async function runSuggest() {
    const k = parseInt(kInput.value, 10);
    if (!(k >= 1)) { suggestMsg.textContent = "Enter how many colors you want."; return; }
    suggestBtn.disabled = true;
    suggestMsg.className = "hint"; suggestMsg.textContent = "Starting…";
    try {
      if (!(await save())) throw new Error("Fix the problem shown at the top first.");
      const { job_id } = await api("POST", `/api/projects/${encodeURIComponent(pid)}/suggest`, { k });
      await new Promise((resolve, reject) => {
        let busy = false;   // a slow poll must not overlap the next tick
        const t = setInterval(async () => {
          if (busy) return;
          busy = true;
          try {
            const j = await api("GET", `/api/jobs/${encodeURIComponent(job_id)}`);
            if (!alive) { clearInterval(t); timers.delete(t); resolve(); return; }
            if (j.state === "done") {
              clearInterval(t); timers.delete(t);
              state.palette = j.palette.map((c) => ({ ...c }));
              drawPalette(); edits++; dirty = true; await save();
              suggestMsg.textContent = "Done. Adjust the colors below if you like.";
              resolve();
            } else if (j.state === "error" || j.state === "cancelled") {
              clearInterval(t); timers.delete(t);
              reject(new Error(j.message || "Color suggestion stopped."));
            } else {
              suggestMsg.textContent = `Testing colors… ${j.done}/${j.total}`;
            }
          } catch (err) { clearInterval(t); timers.delete(t); reject(err); }
          finally { busy = false; }
        }, 1000);
        timers.add(t);
      });
    } catch (err) {
      if (alive) { suggestMsg.className = "error"; suggestMsg.textContent = err.message; }
    }
    if (alive) suggestBtn.disabled = false;
  }

  const palettePanel = el("section", { class: "panel" },
    el("h2", {}, "3. Thread colors"),
    el("p", { class: "hint" }, "These are the threads this project will use."),
    paletteChips,
    el("h2", {}, "Your thread inventory"),
    el("p", { class: "hint" }, "Click a color to add it to, or remove it from, this project."),
    swatchBox,
    el("div", { class: "suggest" }, el("span", {}, "Let the app choose"), kInput, el("span", {}, "colors"),
      suggestBtn, suggestMsg),
    el("details", { style: "margin-top:16px" },
      el("summary", {}, "Edit inventory"),
      el("p", { class: "hint" }, "Add the threads you own. Changes are saved automatically."),
      invEditor,
      el("div", { class: "inv-row" }, newColor, newName, el("button", { type: "button", onclick: addInv }, "Add")),
      invStatus,
      el("div", { style: "margin-top:12px" },
        el("button", { type: "button", onclick: () => dropFile.click() }, "Pick from photo…"),
        el("span", { class: "hint" }, " Choose a photo of your spool, then click the thread to read its color."),
        dropFile, dropHint, dropCanvas)));

  // ---- planner: blend or color separation ------------------------------
  const sepBox = el("div", { class: "sep-box" });
  const sepRows = el("div", { class: "sep-rows" });
  const sepImg = el("img", { class: "sep-img", alt: "Your photo re-drawn in the assigned threads" });
  const sepMsg = el("p", { class: "hint", role: "status" });
  const sepCount = el("input", { type: "number", min: 0, max: 10, step: 1, value: state.settings.sep_colors,
    "aria-label": "Number of photo colors" });
  sepCount.addEventListener("input", () => {
    const v = parseInt(sepCount.value, 10);
    if (!(v === 0 || (v >= 2 && v <= 10))) return;
    state.settings.sep_colors = v;
    state.settings.sep_assign = [];          // new colors: start from the automatic matches
    scheduleSave();
  });
  let sepSeq = 0, sepData = null;
  async function refreshSeparation() {
    if (state.settings.method !== "separate" || !state.palette.length) return;
    const seq = ++sepSeq;
    sepMsg.textContent = "Updating…";
    try {
      const m = await api("GET", `/api/projects/${encodeURIComponent(pid)}/separation`);
      if (!alive || seq !== sepSeq) return;
      sepData = m;
      sepImg.src = m.image;
      drawSepRows();
      sepMsg.textContent = "";
    } catch (err) {
      if (alive && seq === sepSeq) sepMsg.textContent = err.message;
    }
  }
  function drawSepRows() {
    if (!sepData) return;
    const m = sepData;
    const name = (t) => (t < 0 ? "Board (no thread)" : state.palette[t]?.name ?? "?");
    sepRows.replaceChildren(...m.colors.map((hex, j) => {
      const sel = el("select", { "aria-label": `Thread for photo color ${j + 1}` },
        ...state.palette.map((c, t) => el("option", { value: t, selected: m.assign[j] === t }, c.name)),
        el("option", { value: -1, selected: m.assign[j] === -1 }, "Board (no thread)"));
      sel.addEventListener("change", () => {
        const a = m.assign.slice();
        a[j] = parseInt(sel.value, 10);
        m.assign = a;
        state.settings.sep_assign = a;
        scheduleSave();
      });
      const target = m.assign[j] < 0 ? (state.settings.board === "black" ? "#000000" : "#FFFFFF") : state.palette[m.assign[j]]?.hex;
      return el("div", { class: "sep-row" },
        el("span", { class: "dot big", style: `background:${hex}`, title: `Photo color ${hex}` }),
        el("span", { class: "sep-share", title: "How much of the picture is this photo color (not how many lines it will get)" }, `${Math.round(m.share[j] * 100)}%`),
        el("span", { class: "sep-arrow", "aria-hidden": "true" }, "→"),
        el("span", { class: "dot big", style: `background:${target}` }),
        sel,
        m.assign[j] !== m.auto[j] ? el("span", { class: "hint" }, `(auto: ${name(m.auto[j])})`) : null);
    }));
  }
  function methodToggle() {
    const mk = (val, text) => el("label", {},
      el("input", { type: "radio", name: "method", value: val, checked: state.settings.method === val,
        onchange: () => { state.settings.method = val; showMethod(); scheduleSave(); } }), text);
    return el("div", { class: "toggle" }, mk("blend", "Blend"), mk("separate", "Color separation"), mk("bw", "Black & white"));
  }
  const bwBox = el("div", { class: "sep-box" });
  const bwWarn = el("p", { class: "warn hidden", role: "status" });
  const isNeutral = (hex) => {
    const v = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
    return Math.max(...v) - Math.min(...v) <= 24;
  };
  function checkBw() {
    const colored = state.palette.filter((c) => !isNeutral(c.hex));
    const on = state.settings.method === "bw" && colored.length > 0;
    bwWarn.classList.toggle("hidden", !on);
    if (on) bwWarn.replaceChildren(
      `Black & white works with black, white and grey threads. ${colored.map((c) => c.name).join(", ")} will show as color in the result. `,
      el("button", { type: "button", class: "small", onclick: useNeutrals }, "Use my neutral threads instead"));
  }
  function useNeutrals() {
    const board = state.settings.board === "black" ? "#000000" : "#FFFFFF";
    state.palette = state.inventory.filter((c) => isNeutral(c.hex) && c.hex.toUpperCase() !== board)
      .map((c) => ({ name: c.name, hex: c.hex.toUpperCase() }));
    drawPalette(); scheduleSave();
  }
  bwBox.append(
    el("p", { class: "hint" }, "The photo is read as greys only, then stretched so its darkest part is black and its lightest part is white (the photo above shows this). Use black, white and/or grey threads: on a white board, Black (+ Grey) builds the shadows; on a black board, White (+ Grey) builds the highlights. \"Suggest colors\" only picks neutral threads in this mode."),
    bwWarn);
  function showMethod() {
    const m = state.settings.method;
    sepBox.classList.toggle("hidden", m !== "separate");
    bwBox.classList.toggle("hidden", m !== "bw");
    checkBw();
    drawCropper();
    if (m === "separate") refreshSeparation();
  }
  sepBox.append(
    el("p", { class: "hint" }, "The app finds the main colors in your framed photo and matches each one to a thread, or to the bare board. The % is how much of the picture each photo color covers (not a line count). Change any match below; an area you give a different thread is drawn in that thread, keeping its light and dark detail. The picture shows your photo re-drawn in those threads, which is what the plan will aim for. Lines still cross other areas (they're straight), so expect some mixing."),
    el("div", { class: "sep-layout" },
      el("div", {},
        el("label", { class: "field" },
          el("span", { class: "lbl" }, "Photo colors"), sepCount,
          el("span", { class: "help" }, "How many colors to split the photo into. 0 = automatic (number of threads + 1).")),
        sepRows,
        el("button", { type: "button", class: "small", onclick: () => {
          state.settings.sep_assign = []; scheduleSave();
        } }, "Reset to automatic"),
        sepMsg),
      sepImg),
    el("div", { class: "fields" }, sliderField(STRICT_SLIDER)));
  const plannerPanel = el("section", { class: "panel" },
    el("h2", {}, "4. Planner"),
    methodToggle(),
    el("p", { class: "hint" }, "Blend: every thread may go anywhere; the planner mixes them to match the photo as closely as it can (best accuracy). Color separation: you decide which thread covers which part of the picture, for bolder, cleaner color areas. Black & white: the classic look, using only black, white and grey threads."),
    sepBox, bwBox);

  // ---- generate --------------------------------------------------------
  const generateMsg = el("span", { class: "error", role: "alert" });
  const cellWarn = el("p", { class: "warn hidden", role: "status" });
  const generateHint = el("span", { class: "hint" });
  const generateBtn = el("button", { type: "button", class: "primary", onclick: generate }, "Generate plan");

  async function generate() {
    generateMsg.textContent = "";
    generateBtn.disabled = true;
    try {
      if (!(await save())) { generateMsg.textContent = "Fix the problem shown at the top first."; return; }
      const res = await postGenerate(pid);
      if (!res) return;   // declined the confirmation
      navigate(`#/p/${pid}/review?job=${res.job_id}`);
    } catch (err) {
      if (err.code === "job_running" && err.activeJobId && alive) {
        navigate(`#/p/${pid}/review?job=${encodeURIComponent(err.activeJobId)}`);   // show the running job
        return;
      }
      generateMsg.textContent = err.message;
    } finally {
      if (alive) drawPalette();   // re-evaluates the disabled state
    }
  }

  // ---- assemble --------------------------------------------------------
  root.replaceChildren(head,
    el("div", { class: "setup-grid" },
      el("div", {}, cropPanel, adjust, focusPanel),
      el("div", {}, basics, palettePanel, plannerPanel, advanced)),
    el("div", { class: "panel generate-bar" }, generateBtn, generateHint, generateMsg, cellWarn));
  checkCellSize();
  showMethod();
  fitCanvas(); clampCrop(); drawCropper();
  drawPalette(); drawInventory();
  setStatus("");

  // Leaving the page (tab closed, reload): send a pending autosave that survives unload.
  function flushOnUnload() {
    if (!dirty && !inflight) return;   // an in-flight PUT may be cut off by the unload: resend
    clearTimeout(saveTimer); saveTimer = null; dirty = false;
    try {
      fetch(`/api/projects/${encodeURIComponent(pid)}`, { method: "PUT", keepalive: true,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: state.name, crop: state.crop, settings: state.settings, palette: state.palette }),
      }).catch(() => {});
    } catch { /* nothing more to do */ }
  }
  window.addEventListener("pagehide", flushOnUnload);

  return () => {                // cleanup when leaving the screen
    alive = false;
    window.removeEventListener("pagehide", flushOnUnload);
    window.removeEventListener("resize", onResize);
    timers.forEach((t) => clearInterval(t));
    if (dirty) save();          // flush a pending autosave
  };
}

function loadImage(src) {
  return new Promise((resolve, reject) => {
    const im = new Image();
    im.onload = () => resolve(im);
    im.onerror = () => reject(new Error("Could not load the image."));
    im.src = src;
  });
}
