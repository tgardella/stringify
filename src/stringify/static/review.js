// Review screen: generation progress with live preview, then compare, zoom, stats and approve.
import { api, el, navigate } from "/static/app.js";
import { postGenerate } from "/static/setup.js";

export async function render(root, params) {
  const pid = params.id;
  const jobId = params.query.get("job");
  const timers = new Set();
  const listeners = [];          // [target, type, fn] removed on leave
  let alive = true;

  const on = (target, type, fn, opts) => {
    target.addEventListener(type, fn, opts);
    listeners.push([target, type, fn, opts]);
  };
  const stopTimers = () => { timers.forEach((t) => clearInterval(t)); timers.clear(); };
  const backToSetup = () => el("a", { class: "btn", href: `#/p/${pid}/setup` }, "Back to setup");

  async function getResult() {
    try { return await api("GET", `/api/projects/${encodeURIComponent(pid)}/result`); }
    catch (err) { if (err.status === 404) return null; throw err; }
  }

  // ---- running job -----------------------------------------------------
  function showJob(id) {
    const msg = el("p", { class: "hint", role: "status" }, "Starting…");
    const bar = el("div", {});
    const progress = el("div", { class: "progress", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100 }, bar);
    const live = el("img", { class: "live-img hidden", alt: "Live preview of the plan so far" });
    const cancelBtn = el("button", { type: "button", class: "danger", onclick: async () => {
      cancelBtn.disabled = true;
      try { await api("POST", `/api/jobs/${encodeURIComponent(id)}/cancel`); } catch (err) { msg.textContent = err.message; }
    } }, "Cancel");
    root.replaceChildren(el("h1", {}, "Generating your plan"),
      el("p", { class: "lead" }, "This can take a few minutes. The picture below sharpens as lines are added."),
      el("section", { class: "panel" }, progress, msg, live, el("div", { class: "btn-row" }, cancelBtn)));

    let busy = false, framing = false, fails = 0;
    const refreshFrame = () => {
      if (framing) return;
      framing = true;
      const probe = new Image();       // swap only once loaded, so a 404 never shows a broken image
      probe.onload = () => { framing = false; if (alive) { live.src = probe.src; live.classList.remove("hidden"); } };
      probe.onerror = () => { framing = false; };
      probe.src = `/api/jobs/${encodeURIComponent(id)}/preview.png?t=${Date.now()}`;
    };
    const tick = async () => {
      if (busy || !alive) return;
      busy = true;
      try {
        const j = await api("GET", `/api/jobs/${encodeURIComponent(id)}`);
        fails = 0;
        if (!alive) return;
        if (j.state === "running" || j.state === "queued") {
          const pct = j.total ? Math.min(100, (100 * j.done) / j.total) : 0;
          bar.style.width = pct + "%";
          progress.setAttribute("aria-valuenow", String(Math.round(pct)));
          msg.textContent = j.state === "queued" ? "Waiting to start…"
            : `${j.done} of ${j.total} lines${j.message ? " · " + j.message : ""}`;
          refreshFrame();
          return;
        }
        stopTimers();
        if (j.state === "done") await fallback();
        else if (j.state === "cancelled") await showStopped("Generation was cancelled.", false);
        else await showStopped(j.message || "Generation failed.", true);
      } catch (err) {
        if (!alive) return;
        if (err.status === 404) {          // job is gone (server restarted or stale link)
          stopTimers();
          await fallback();
        } else if (++fails >= 5) {
          stopTimers();
          showFatal(err.message);
        } else msg.textContent = err.message;
      } finally { busy = false; }
    };
    const t = setInterval(tick, 1000);
    timers.add(t);
    tick();
  }

  function showFatal(text) {
    root.replaceChildren(el("h1", {}, "Something went wrong"), el("p", { class: "error" }, text),
      el("div", { class: "btn-row" }, backToSetup()));
  }
  async function fallback() {
    try { await showResult(); } catch (err) { if (alive) showFatal(err.message); }
  }

  async function showStopped(text, isError) {
    const prev = await getResult();
    if (!alive) return;
    root.replaceChildren(el("h1", {}, isError ? "Generation failed" : "Generation cancelled"),
      el("p", { class: isError ? "error" : "lead" }, text),
      el("div", { class: "btn-row" }, backToSetup(),
        prev ? el("button", { type: "button", onclick: () => showResult(prev) }, "Show previous result") : null));
  }

  // ---- result ----------------------------------------------------------
  async function showResult(known) {
    const [result, project] = await Promise.all([known || getResult(), api("GET", `/api/projects/${encodeURIComponent(pid)}`)]);
    if (!alive) return;
    if (!result) {
      root.replaceChildren(el("h1", {}, "No result yet"),
        el("p", { class: "lead" }, "Generate a plan from the setup screen first."),
        el("div", { class: "btn-row" }, backToSetup()));
      return;
    }
    const bust = Date.now();
    const compare = el("section", { class: "panel compare" },
      el("figure", {}, el("img", { src: `/api/projects/${encodeURIComponent(pid)}/target.png?t=${bust}`, alt: "Your photo as the optimizer sees it" }),
        el("figcaption", {}, "Your photo (as the optimizer sees it)")),
      el("figure", {}, el("img", { src: `/api/projects/${encodeURIComponent(pid)}/preview.png?t=${bust}`, alt: "Simulated finished piece" }),
        el("figcaption", {}, "Finished piece from a distance")));

    const versionsPanel = await buildVersions(result, bust);
    if (!alive) return;
    const zoomPanel = buildZoom(bust);
    const statsPanel = buildStats(result);
    const actions = el("section", { class: "panel" });
    let approved = !!project.approved;
    const msg = el("span", { class: "error", role: "alert" });

    function drawActions() {
      const regen = el("button", { type: "button", onclick: async () => {
        regen.disabled = true; msg.textContent = "";
        try {
          const res = await postGenerate(pid);
          if (res) navigate(`#/p/${pid}/review?job=${res.job_id}`);
        } catch (err) {
          if (err.code === "job_running" && err.activeJobId) { navigate(`#/p/${pid}/review?job=${encodeURIComponent(err.activeJobId)}`); return; }
          msg.textContent = err.message;
        }
        regen.disabled = false;
      } }, "Regenerate");
      const tweak = el("a", { class: "btn", href: `#/p/${pid}/setup` }, "Tweak settings");
      let tail;
      if (approved) {
        tail = [el("a", { class: "btn", href: `/api/projects/${encodeURIComponent(pid)}/instructions.txt`, download: "" }, "Download instructions (.txt)"),
          el("a", { class: "btn primary", href: `#/p/${pid}/build` }, "Start building")];
      } else {
        const approve = el("button", { type: "button", class: "primary", onclick: async () => {
          approve.disabled = true; msg.textContent = "";
          try { await api("POST", `/api/projects/${encodeURIComponent(pid)}/approve`); approved = true; if (alive) drawActions(); }
          catch (err) { msg.textContent = err.message; approve.disabled = false; }
        } }, "Approve");
        tail = [approve];
      }
      actions.replaceChildren(el("div", { class: "btn-row", style: "margin-top:0" }, tweak, regen, ...tail, msg),
        approved ? null : el("p", { class: "hint" }, "Approving saves the instructions file for this plan. You can still tweak and regenerate later."));
    }
    drawActions();

    root.replaceChildren(el("h1", {}, "Review your plan"),
      el("p", { class: "lead" }, "Compare the simulated result with your photo before you start building."),
      compare, versionsPanel, zoomPanel, statsPanel, actions);
  }

  // ---- auto-stop: keep going, compare, choose ---------------------------
  const PROGRESS_TEXT = "You have build progress on this project. Switching plans will reset it. Continue?";
  async function postWithConfirm(path) {
    try { return await api("POST", path); }
    catch (err) {
      if (err.status === 409 && err.message === "progress_exists") {
        if (!confirm(PROGRESS_TEXT)) return null;
        return await api("POST", path + "?confirm=true");
      }
      if (err.status === 409 && err.message === "job_running") {
        throw new Error("Something is still running for this project. Wait for it to finish and try again.");
      }
      throw err;
    }
  }
  async function buildVersions(result, bust) {
    const target = result.settings.target_lines;
    const total = result.total_lines;
    const msg = el("span", { class: "error", role: "alert" });
    if (result.has_other) {
      let other;
      try { other = await api("GET", `/api/projects/${encodeURIComponent(pid)}/other`); }
      catch { return null; }
      const curIsFull = result.extended_from != null;
      const label = (r, full) => full ? `All ${r.total_lines} lines (kept going)` : `Auto-stopped at ${r.total_lines} lines`;
      const useBtn = el("button", { type: "button", class: "primary", onclick: async () => {
        useBtn.disabled = true; msg.textContent = "";
        try {
          const r = await postWithConfirm(`/api/projects/${encodeURIComponent(pid)}/swap`);
          if (r && alive) await showResult();
        } catch (err) { msg.textContent = err.message; }
        if (alive) useBtn.disabled = false;
      } }, "Use this version instead");
      const fig = (src, caption, extra) => el("figure", {}, el("img", { src, alt: caption }),
        el("figcaption", {}, caption), extra);
      return el("section", { class: "panel" },
        el("h2", {}, "Compare versions"),
        el("p", { class: "hint" }, "The planner stopped early because more lines weren't making the picture more accurate. Here it is both ways. Pick the one you like; the stats, approval, instructions and build mode all follow the version you use."),
        el("div", { class: "compare", style: "padding:0;border:0;background:none" },
          fig(`/api/projects/${encodeURIComponent(pid)}/preview.png?t=${bust}`,
            `${label(result, curIsFull)} · in use`, el("p", { class: "hint", style: "text-align:center" }, "✓ This is the current plan")),
          fig(`/api/projects/${encodeURIComponent(pid)}/other/preview.png?t=${bust}`,
            label(other, !curIsFull), el("div", { style: "text-align:center" }, useBtn))),
        msg);
    }
    if (result.stopped_early && total < target) {
      const go = el("button", { type: "button", onclick: async () => {
        go.disabled = true; msg.textContent = "";
        try {
          const r = await postWithConfirm(`/api/projects/${encodeURIComponent(pid)}/extend`);
          if (r) navigate(`#/p/${pid}/review?job=${r.job_id}`);
        } catch (err) { msg.textContent = err.message; }
        if (alive) go.disabled = false;
      } }, `Keep going to ${target} lines`);
      return el("section", { class: "panel" },
        el("h2", {}, "Stopped early"),
        el("p", {}, `The planner stopped at ${total} of ${target} lines because more lines weren't making the picture more accurate.`),
        el("p", { class: "hint" }, `Want it fuller? Keep going adds the remaining ${target - total} lines (picking the least harmful line each time), and keeps this version too so you can compare the two side by side and choose. Raising Fill density in setup is the other way to get a denser piece.`),
        el("div", { class: "btn-row" }, go, msg));
    }
    return null;
  }

  function buildStats(result) {
    const lpc = result.lines_per_color || [];
    const len = result.thread_lengths_m || [];
    const rows = result.palette.map((c, i) => el("tr", {},
      el("td", {}, el("span", { class: "dot", style: `background:${c.hex}` })),
      el("td", {}, c.name),
      el("td", { class: "num" }, lpc[i] ?? 0),
      el("td", { class: "num" }, (len[i] ?? 0).toFixed(1))));
    const totalLen = len.reduce((a, b) => a + b, 0);
    const chunks = result.num_chunks ?? result.chunks.length;
    const table = el("table", { class: "stats" },
      el("thead", {}, el("tr", {}, el("th", {}), el("th", {}, "Color"), el("th", { class: "num" }, "Lines"), el("th", { class: "num" }, "Length (m)"))),
      el("tbody", {}, rows),
      el("tfoot", {}, el("tr", {}, el("td", {}), el("td", {}, "Total"),
        el("td", { class: "num" }, result.total_lines ?? lpc.reduce((a, b) => a + b, 0)),
        el("td", { class: "num" }, totalLen.toFixed(1)))));
    const total = result.total_lines ?? lpc.reduce((a, b) => a + b, 0);
    // count real color changes between consecutive non-empty chunks (robust for older results
    // where two adjacent chunks could share a color)
    const nonEmpty = (result.chunks || []).filter((c) => c.pins.length >= 2);
    let switches = 0;
    for (let i = 1; i < nonEmpty.length; i++) if (nonEmpty[i].color_index !== nonEmpty[i - 1].color_index) switches++;
    return el("section", { class: "panel" }, el("h2", {}, "Thread you will need"), table,
      el("p", {}, `${chunks} chunks, so ${switches} color ${switches === 1 ? "switch" : "switches"} while building.`),
      result.stopped_early
        ? el("p", { class: "notice" }, `Stopped at ${total} lines — adding more lines wasn't improving the picture.`) : null);
  }

  // ---- zoomable close-up -----------------------------------------------
  function buildZoom(bust) {
    const view = el("div", { class: "zoom-view", tabindex: 0, "aria-label": "Close-up. Scroll to zoom, drag to pan." });
    const status = el("span", { class: "hint" });
    const details = el("details", { class: "panel" }, el("summary", {}, "Close-up (true thread width)"));
    const bar = el("div", { class: "zoom-bar" });
    details.append(bar, view);

    let img = null, s = 1, fit = 1, tx = 0, ty = 0, started = false;
    const apply = () => { if (img) img.style.transform = `translate(${tx}px, ${ty}px) scale(${s})`; };
    function zoomAt(factor, cx, cy) {
      const ns = Math.min(fit * 16, Math.max(fit * 0.5, s * factor));
      const k = ns / s;
      tx = cx - (cx - tx) * k; ty = cy - (cy - ty) * k; s = ns;
      apply();
    }
    const center = () => ({ x: view.clientWidth / 2, y: view.clientHeight / 2 });
    const mkBtn = (label, text, fn) => el("button", { type: "button", class: "small", "aria-label": label, onclick: fn }, text);
    bar.append(
      mkBtn("Zoom in", "+", () => { const c = center(); zoomAt(1.5, c.x, c.y); }),
      mkBtn("Zoom out", "−", () => { const c = center(); zoomAt(1 / 1.5, c.x, c.y); }),
      mkBtn("Fit to window", "Fit", () => { if (img) fitView(); }), status);

    function fitView() {
      fit = Math.min(view.clientWidth / img.naturalWidth, view.clientHeight / img.naturalHeight) || 1;
      s = fit;
      tx = (view.clientWidth - img.naturalWidth * s) / 2;
      ty = (view.clientHeight - img.naturalHeight * s) / 2;
      apply();
    }
    function load() {
      started = true;
      status.textContent = "Loading…";
      img = el("img", { alt: "Close-up of the simulated piece", draggable: "false" });
      img.onload = () => { status.textContent = ""; fitView(); };
      img.onerror = () => { status.className = "error"; status.textContent = "Could not load the close-up."; };
      view.append(img);
      img.src = `/api/projects/${encodeURIComponent(pid)}/preview.png?hires=1&t=${bust}`;
    }
    on(details, "toggle", () => { if (details.open && !started) load(); });

    on(view, "wheel", (e) => {
      if (!img) return;
      e.preventDefault();
      const r = view.getBoundingClientRect();
      zoomAt(e.deltaY < 0 ? 1.15 : 1 / 1.15, e.clientX - r.left, e.clientY - r.top);
    }, { passive: false });
    let drag = null;
    on(view, "pointerdown", (e) => {
      if (!img) return;
      drag = { x: e.clientX - tx, y: e.clientY - ty };
      view.setPointerCapture(e.pointerId);
      view.classList.add("dragging");
    });
    on(view, "pointermove", (e) => { if (drag) { tx = e.clientX - drag.x; ty = e.clientY - drag.y; apply(); } });
    const end = () => { drag = null; view.classList.remove("dragging"); };
    on(view, "pointerup", end);
    on(view, "pointercancel", end);
    on(window, "resize", () => { if (img && img.naturalWidth) fitView(); });
    return details;
  }

  // ---- entry -----------------------------------------------------------
  const cleanup = () => {
    alive = false;
    stopTimers();
    for (const [t, type, fn, opts] of listeners) t.removeEventListener(type, fn, opts);
  };
  if (jobId) showJob(jobId);
  else fallback();
  return cleanup;
}
