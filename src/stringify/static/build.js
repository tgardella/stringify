// Build mode: one color chunk at a time, with resumable progress saved to the server.
// Progress = { chunk: index into chunks with >= 2 pins, step: lines completed in that chunk }.
import { api, el } from "/static/app.js";

export async function render(root, params) {
  const pid = params.id;
  const base = `/api/projects/${encodeURIComponent(pid)}`;
  const listeners = [];
  let alive = true;
  let saveTimer = null;
  let dirty = false;
  let inFlight = false;   // a PUT is outstanding; it may be lost at unload, so flush resends
  let savedTimer = null;

  const on = (target, type, fn) => { target.addEventListener(type, fn); listeners.push([target, type, fn]); };

  let result;
  try { result = await api("GET", `${base}/result`); }
  catch (err) { if (err.status !== 404) throw err; result = null; }
  const chunks = result ? result.chunks.filter((c) => c.pins.length >= 2) : [];
  if (!chunks.length) {
    root.replaceChildren(el("h1", {}, "No plan yet"),
      el("p", { class: "lead" }, "Generate and approve a plan before you start building."),
      el("a", { class: "btn primary", href: `#/p/${pid}/setup` }, "Go to setup"));
    return;
  }
  let saved = { chunk: 0, step: 0 };
  try { saved = await api("GET", `${base}/progress`); } catch (err) { if (err.status !== 404) throw err; }

  const palette = result.palette;
  const numPins = result.settings.num_pins;
  const boardColor = result.settings.board === "black" ? "#000000" : "#ffffff";
  const lineCount = (i) => chunks[i].pins.length - 1;
  // offsets[i] = number of lines before chunk i; used for overall counters and the incremental canvas.
  const offsets = [];
  let totalLines = 0;
  for (let i = 0; i < chunks.length; i++) { offsets.push(totalLines); totalLines += lineCount(i); }
  const colorOf = (i) => palette[chunks[i].color_index] || { name: "Color", hex: "#888888" };
  const firstOfColor = (i) => chunks.findIndex((c) => c.color_index === chunks[i].color_index) === i;

  // Clamp saved progress: the result may have changed since it was saved.
  let chunk = Math.min(Math.max(0, saved.chunk | 0), chunks.length - 1);
  let step = Math.min(Math.max(0, saved.step | 0), lineCount(chunk));

  // ---- saving ------------------------------------------------------------
  const savedLabel = el("span", { class: "build-saved", role: "status" }, "");
  function flash(text) {
    savedLabel.textContent = text;
    clearTimeout(savedTimer);
    if (text === "Saved") savedTimer = setTimeout(() => { savedLabel.textContent = ""; }, 1500);
  }
  async function save() {
    clearTimeout(saveTimer); saveTimer = null;
    const c = chunk, s = step;
    inFlight = true;
    try {
      await api("PUT", `${base}/progress`, { chunk: c, step: s });
      if (c === chunk && s === step) dirty = false;   // stays dirty if the position moved meanwhile
      if (alive) flash("Saved");
    } catch (err) { dirty = true; if (alive) flash("Not saved"); }
    finally { inFlight = false; }
  }
  function scheduleSave() {
    dirty = true;
    flash("Saving…");
    clearTimeout(saveTimer);
    saveTimer = setTimeout(save, 300);
  }
  function flushSave() {   // used when leaving: fire-and-forget, survives page unload
    if (!dirty && !inFlight) return;
    clearTimeout(saveTimer); saveTimer = null; dirty = false;
    try {
      fetch(`${base}/progress`, { method: "PUT", keepalive: true,
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ chunk, step }) }).catch(() => {});
    } catch { /* nothing more to do */ }
  }

  // ---- layout ------------------------------------------------------------
  const header = el("div", { class: "build-head" });
  const bigPins = el("div", { class: "build-pins", "aria-live": "polite" });
  const counter = el("div", { class: "build-counter" });
  const endCard = el("div", { class: "build-end hidden" });
  const strip = el("div", { class: "build-strip", "aria-label": "Pins in this chunk" });
  const canvas = el("canvas", { class: "build-canvas", "aria-label": "Board diagram" });
  const drawer = el("div", { class: "build-drawer hidden" });
  const backBtn = el("button", { type: "button", class: "big", onclick: () => back() }, "← Back");
  const nextBtn = el("button", { type: "button", class: "big primary", onclick: () => next() }, "Next →");
  const nextChunkBtn = el("button", { type: "button", onclick: () => jump(chunk + 1) }, "Next chunk");
  const drawerBtn = el("button", { type: "button", onclick: () => {
    drawer.classList.toggle("hidden");
    if (!drawer.classList.contains("hidden")) drawer.querySelector(".cur")?.scrollIntoView({ block: "nearest" });
  } }, "All chunks");

  root.replaceChildren(
    el("div", { class: "build" },
      header,
      el("div", { class: "build-main" },
        el("div", { class: "build-left" },
          el("section", { class: "panel build-pins-panel" }, bigPins, counter, endCard,
            el("div", { class: "build-controls" }, backBtn, nextBtn)),
          el("section", { class: "panel" }, strip),
          el("div", { class: "build-tools" }, nextChunkBtn, drawerBtn, savedLabel,
            el("span", { class: "hint" }, "Keys: → or space = next, ← = back")),
          drawer),
        el("section", { class: "panel build-diagram" }, canvas,
          el("p", { class: "hint diagram-key" }, "Green pin = where your thread is now. Follow the arrow to the next pin.")))));

  // ---- diagram -----------------------------------------------------------
  // Done lines accumulate on an offscreen canvas; going forward only draws the new lines.
  const pinsLayer = document.createElement("canvas");
  const linesLayer = document.createElement("canvas");
  let size = 0, dpr = 1, drawn = 0;
  const pinPos = (pin) => {
    const a = -Math.PI / 2 + (2 * Math.PI * (pin - 1)) / numPins;
    const r = size / 2 - 22 * dpr;
    return [size / 2 + r * Math.cos(a), size / 2 + r * Math.sin(a)];
  };
  const globalIndex = () => offsets[chunk] + step;
  // line k (global) -> [chunkIndex, pinA, pinB]
  function lineAt(k) {
    let lo = 0, hi = chunks.length - 1;
    while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (offsets[mid] <= k) lo = mid; else hi = mid - 1; }
    const p = chunks[lo].pins, s = k - offsets[lo];
    return [lo, p[s], p[s + 1]];
  }
  function drawLine(ctx, a, b, color, width, alpha) {
    const [x1, y1] = pinPos(a), [x2, y2] = pinPos(b);
    ctx.globalAlpha = alpha; ctx.strokeStyle = color; ctx.lineWidth = width;
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
    ctx.globalAlpha = 1;
  }
  function drawPins() {
    const ctx = pinsLayer.getContext("2d");
    ctx.clearRect(0, 0, size, size);
    const dark = boardColor === "#000000";
    const ink = dark ? "255,255,255" : "0,0,0";
    ctx.fillStyle = `rgba(${ink},.55)`;
    ctx.font = `${10 * dpr}px system-ui, sans-serif`;
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    for (let p = 1; p <= numPins; p++) {
      const [x, y] = pinPos(p);
      ctx.beginPath(); ctx.arc(x, y, (p === 1 ? 3.5 : 1.6) * dpr, 0, 2 * Math.PI);
      ctx.fillStyle = p === 1 ? "#e53935" : `rgba(${ink},.55)`; ctx.fill();
      if (p % 10 === 0 || p === 1) {
        const a = -Math.PI / 2 + (2 * Math.PI * (p - 1)) / numPins, r = size / 2 - 10 * dpr;
        ctx.fillStyle = `rgba(${ink},${p === 1 ? .9 : .4})`;
        ctx.fillText(String(p), size / 2 + r * Math.cos(a), size / 2 + r * Math.sin(a));
      }
    }
  }
  function resizeCanvas() {
    const w = Math.max(240, Math.min(canvas.parentElement.clientWidth - 40, window.innerHeight - 140, 640));
    const ndpr = window.devicePixelRatio || 1;
    const nsize = Math.round(w * ndpr);
    if (nsize === size && ndpr === dpr) return;
    dpr = ndpr; size = nsize;
    for (const c of [canvas, pinsLayer, linesLayer]) { c.width = size; c.height = size; }
    canvas.style.width = canvas.style.height = `${w}px`;
    drawn = 0;
    drawPins();
  }
  const HERE = "#22c55e";   // green: the pin you are on now
  // Green ring on the current pin, an arrow along the line and an arrowhead at
  // the next pin, plus number tags on both so the direction is unmistakable.
  function drawDirection(ctx, fromPin, toPin, x1, y1, x2, y2) {
    const dx = x2 - x1, dy = y2 - y1, len = Math.hypot(dx, dy) || 1;
    const ux = dx / len, uy = dy / len;
    const head = (cx, cy, s) => {
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.lineTo(cx - ux * s - uy * s * 0.6, cy - uy * s + ux * s * 0.6);
      ctx.lineTo(cx - ux * s + uy * s * 0.6, cy - uy * s - ux * s * 0.6);
      ctx.closePath(); ctx.fill(); ctx.stroke();
    };
    ctx.fillStyle = HERE; ctx.strokeStyle = "rgba(0,0,0,.6)"; ctx.lineWidth = 1.5 * dpr;
    // arrowheads at the middle and end of the line
    head(x1 + dx * 0.55, y1 + dy * 0.55, 13 * dpr);
    head(x2 - ux * 7 * dpr, y2 - uy * 7 * dpr, 16 * dpr);
    // you-are-here pin: filled green with a halo
    ctx.beginPath(); ctx.arc(x1, y1, 11 * dpr, 0, 2 * Math.PI);
    ctx.fillStyle = "rgba(34,197,94,.3)"; ctx.fill();
    ctx.beginPath(); ctx.arc(x1, y1, 6.5 * dpr, 0, 2 * Math.PI);
    ctx.fillStyle = HERE; ctx.fill(); ctx.strokeStyle = "#ffffff"; ctx.lineWidth = 2 * dpr; ctx.stroke();
    // next pin: hollow ring
    ctx.beginPath(); ctx.arc(x2, y2, 6.5 * dpr, 0, 2 * Math.PI);
    ctx.fillStyle = boardColor; ctx.fill(); ctx.strokeStyle = HERE; ctx.lineWidth = 3 * dpr; ctx.stroke();
    tag(ctx, x1, y1, `${fromPin}`, HERE, "#04210f");
    tag(ctx, x2, y2, `→ ${toPin}`, "#ffffff", "#111111");
  }
  // number tag placed just inside the ring, toward the centre
  function tag(ctx, x, y, text, bg, fg) {
    const c = size / 2, vx = c - x, vy = c - y, d = Math.hypot(vx, vy) || 1;
    const tx = x + (vx / d) * 30 * dpr, ty = y + (vy / d) * 30 * dpr;
    ctx.font = `bold ${14 * dpr}px system-ui, sans-serif`;
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    const w = ctx.measureText(text).width + 12 * dpr, h = 20 * dpr;
    ctx.fillStyle = bg;
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(tx - w / 2, ty - h / 2, w, h, 6 * dpr); else ctx.rect(tx - w / 2, ty - h / 2, w, h);
    ctx.fill();
    ctx.fillStyle = fg; ctx.fillText(text, tx, ty);
  }
  function drawDiagram() {
    if (!size) return;
    const target = globalIndex();
    const lctx = linesLayer.getContext("2d");
    if (target < drawn) { lctx.clearRect(0, 0, size, size); drawn = 0; }
    for (let k = drawn; k < target; k++) {
      const [ci, a, b] = lineAt(k);
      drawLine(lctx, a, b, colorOf(ci).hex, Math.max(0.6, 0.7 * dpr), 0.4);
    }
    drawn = target;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = boardColor; ctx.fillRect(0, 0, size, size);
    ctx.drawImage(linesLayer, 0, 0);
    ctx.drawImage(pinsLayer, 0, 0);
    if (step < lineCount(chunk)) {
      const p = chunks[chunk].pins;
      const [x1, y1] = pinPos(p[step]), [x2, y2] = pinPos(p[step + 1]);
      // thin contrasting under-stroke keeps the bold line visible against similar colors
      drawLine(ctx, p[step], p[step + 1], boardColor === "#000000" ? "#ffffff" : "#000000", 4.5 * dpr, 0.35);
      drawLine(ctx, p[step], p[step + 1], colorOf(chunk).hex, 3 * dpr, 1);
      drawDirection(ctx, p[step], p[step + 1], x1, y1, x2, y2);
    }
  }

  // ---- rendering ---------------------------------------------------------
  let chips = [];
  let stripChunk = -1;
  function buildStrip() {
    stripChunk = chunk;
    chips = chunks[chunk].pins.map((p, i) => el("span", { class: "chip" }, String(p)));
    strip.replaceChildren(...chips);
  }
  function updateStrip() {
    if (stripChunk !== chunk) buildStrip();
    chips.forEach((c, i) => {
      c.classList.toggle("done", i < step);
      c.classList.toggle("current", i === step);
    });
    const cur = chips[Math.min(step, chips.length - 1)];
    strip.scrollLeft = cur.offsetLeft - strip.clientWidth / 2 + cur.offsetWidth / 2;
  }
  function updateDrawer() {
    drawer.replaceChildren(...chunks.map((c, i) => {
      const done = i < chunk || (i === chunk && step === lineCount(i));
      return el("button", { type: "button", class: "row" + (i === chunk ? " cur" : ""), onclick: () => jump(i) },
        el("span", { class: "cdot", style: `background:${colorOf(i).hex}` }),
        el("span", { class: "nm" }, `Chunk ${i + 1} · ${colorOf(i).name}`),
        el("span", { class: "rng" }, `lines ${offsets[i] + 1}–${offsets[i] + lineCount(i)}`),
        el("span", { class: "ck" }, done ? "✓" : ""));
    }));
  }
  function update() {
    const L = lineCount(chunk), p = chunks[chunk].pins, col = colorOf(chunk);
    const first = firstOfColor(chunk);
    header.replaceChildren(
      el("div", { class: "build-title" }, `Chunk ${chunk + 1} of ${chunks.length}`),
      el("span", { class: "cdot big", style: `background:${col.hex}` }),
      el("strong", {}, col.name),
      el("span", { class: "build-start" }, `${first ? "Start at pin" : "Continue from pin"} ${p[0]}`),
      el("a", { class: "btn small", href: "#/" }, "Projects"));
    const atEnd = step >= L;
    const lastChunk = chunk === chunks.length - 1;
    bigPins.classList.toggle("hidden", atEnd);
    counter.classList.toggle("hidden", atEnd);
    endCard.classList.toggle("hidden", !atEnd);
    if (atEnd) {
      if (lastChunk) {
        endCard.replaceChildren(el("h2", {}, "All done! 🎉"),
          el("p", {}, `${totalLines} lines in ${chunks.length} chunks. Nicely wound.`));
      } else {
        const nc = colorOf(chunk + 1), np = chunks[chunk + 1].pins[0];
        endCard.replaceChildren(el("h2", {}, "Pause this color"),
          el("p", {}, `Next: ${nc.name}, `,
            el("span", { class: "cdot", style: `background:${nc.hex}` }),
            ` ${firstOfColor(chunk + 1) ? "start at" : "continue from"} pin ${np}`));
      }
    } else {
      bigPins.replaceChildren(el("span", { class: "cur" }, String(p[step])), el("span", { class: "arrow" }, "→"),
        el("span", { class: "nxt" }, String(p[step + 1])));
      counter.textContent = `Line ${step + 1} of ${L} in this chunk · overall ${globalIndex() + 1} of ${totalLines}`;
    }
    backBtn.disabled = chunk === 0 && step === 0;
    nextBtn.disabled = atEnd && lastChunk;
    nextChunkBtn.disabled = lastChunk;
    updateStrip();
    updateDrawer();
    drawDiagram();
  }

  function go(c, s, persist = true) {
    chunk = c; step = s;
    update();
    if (persist) scheduleSave();
  }
  function next() {
    if (step < lineCount(chunk)) go(chunk, step + 1);
    else if (chunk < chunks.length - 1) go(chunk + 1, 0);
  }
  function back() {
    if (step > 0) go(chunk, step - 1);
    else if (chunk > 0) go(chunk - 1, lineCount(chunk - 1));
  }
  function jump(i) {
    if (i < 0 || i >= chunks.length) return;
    go(i, 0);
    drawer.classList.add("hidden");
  }

  on(document, "keydown", (e) => {
    if (e.repeat) return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const t = e.target;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT")) return;
    if (e.key === " " && t && t.tagName === "BUTTON") return;   // let a focused button handle its own space
    if (e.key === "ArrowRight" || e.key === " ") { e.preventDefault(); next(); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); back(); }
  });
  on(window, "pagehide", flushSave);
  on(window, "resize", () => { resizeCanvas(); drawDiagram(); });

  resizeCanvas();
  update();

  return () => {
    alive = false;
    flushSave();
    clearTimeout(saveTimer);
    clearTimeout(savedTimer);
    for (const [t, ty, fn] of listeners) t.removeEventListener(ty, fn);
  };
}
