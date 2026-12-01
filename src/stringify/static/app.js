// Stringify front end: hash router, API helper and the projects list.
// To add a screen: write a module that exports render(root, params) and add one line to ROUTES.
import * as setup from "/static/setup.js";
import * as review from "/static/review.js";
import * as build from "/static/build.js";

// ---- helpers shared by all screens -----------------------------------------

/** Call the server. Throws Error(detail) on non-2xx; error.status holds the HTTP status. */
export async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (body instanceof FormData) {
    opts.body = body;
  } else if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  let data = null;
  try { data = await res.json(); } catch { /* empty or non-JSON body */ }
  if (!res.ok) {
    let detail = data && data.detail;
    if (Array.isArray(detail)) detail = detail.map((d) => d.msg || String(d)).join("; ");
    const err = new Error(detail || `Request failed (${res.status})`);
    err.status = res.status;
    throw err;
  }
  return data;
}

/** Tiny element builder: el("div", {class: "x", onclick: fn}, child, "text"). */
export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
    else if (k === "class") node.className = v;
    else if (k === "value") node.value = v;
    else if (k === "checked") node.checked = !!v;
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

export function navigate(hash) { location.hash = hash; }

/** Review / Build links for a project, from the status fields the server adds
 *  (has_result, active_job_id, approved, has_progress, build_done). */
export function planLinks(p) {
  const out = [];
  if (p.active_job_id) {
    out.push(el("a", { class: "btn", href: `#/p/${p.id}/review?job=${encodeURIComponent(p.active_job_id)}` }, "Review plan"));
  } else if (p.has_result) {
    out.push(el("a", { class: "btn", href: `#/p/${p.id}/review` }, "Review plan"));
  }
  if (p.has_progress) {
    out.push(el("a", { class: "btn", href: `#/p/${p.id}/build` }, p.build_done ? "Build (done)" : "Resume building"));
  } else if (p.approved && p.has_result) {
    out.push(el("a", { class: "btn", href: `#/p/${p.id}/build` }, "Build"));
  }
  return out;
}

// ---- projects list ---------------------------------------------------------

async function renderProjects(root) {
  root.replaceChildren(el("h1", {}, "Your projects"),
    el("p", { class: "lead" }, "Start a new string-art plan from a photo, or pick up where you left off."));

  const msg = el("p", { class: "error" });
  const nameIn = el("input", { type: "text", placeholder: "e.g. Dog portrait" });
  const fileIn = el("input", { type: "file", accept: "image/*" });
  const createBtn = el("button", { class: "primary", type: "submit" }, "Create project");
  const form = el("form", { class: "newform" },
    el("label", { class: "field" }, el("span", { class: "lbl" }, "Project name"), nameIn),
    el("label", { class: "field" }, el("span", { class: "lbl" }, "Photo"), fileIn),
    createBtn);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    msg.textContent = "";
    if (!fileIn.files[0]) { msg.textContent = "Choose a photo first."; return; }
    const fd = new FormData();
    fd.append("file", fileIn.files[0]);
    fd.append("name", nameIn.value.trim() || fileIn.files[0].name.replace(/\.[^.]+$/, ""));
    createBtn.disabled = true;
    try {
      const { id } = await api("POST", "/api/projects", fd);
      navigate(`#/p/${id}/setup`);
    } catch (err) {
      msg.textContent = err.message;
      createBtn.disabled = false;
    }
  });
  root.append(el("section", { class: "panel" }, el("h2", {}, "New project"), form, msg));

  const list = el("div", { class: "cards" });
  root.append(list);
  let projects;
  try { projects = await api("GET", "/api/projects"); }
  catch (err) { list.append(el("p", { class: "error" }, err.message)); return; }
  if (!projects.length) {
    list.replaceWith(el("p", { class: "hint" }, "No projects yet. Create your first one above."));
    return;
  }
  for (const p of projects) {
    const when = new Date(p.updated);
    const dup = el("button", { class: "small", onclick: async () => {
      dup.disabled = true;
      try { await api("POST", `/api/projects/${encodeURIComponent(p.id)}/duplicate`); renderProjects(root); }
      catch (err) { alert(err.message); dup.disabled = false; }
    } }, "Duplicate");
    const del = el("button", { class: "small danger", onclick: async () => {
      if (!confirm(`Delete "${p.name}"?\n\nThis permanently removes its photo, plan, instructions and build progress. It can't be undone.`)) return;
      del.disabled = true;
      try { await api("DELETE", `/api/projects/${encodeURIComponent(p.id)}`); renderProjects(root); }
      catch (err) {
        alert(err.status === 409 ? "This project is still generating. Cancel it first, then delete." : err.message);
        del.disabled = false;
      }
    } }, "Delete");
    list.append(el("div", { class: "card" },
      el("div", { class: "name" }, p.name, p.approved ? el("span", { class: "badge" }, "Approved") : null),
      el("div", { class: "meta" }, "Updated ", isNaN(when) ? p.updated : when.toLocaleString()),
      el("div", { class: "actions" },
        el("a", { class: "btn primary", href: `#/p/${p.id}/setup` }, "Open"),
        ...planLinks(p),
        dup, del)));
  }
}

// ---- router ----------------------------------------------------------------
// Each route module exports render(root, params) and may return a cleanup function.
// params = { id, query: URLSearchParams }
const ROUTES = {
  setup,
  review,
  build,
};

let cleanup = null;
let navToken = 0;
export const ID_RE = /^[A-Za-z0-9_-]+$/;

async function route() {
  const root = document.getElementById("app");
  const token = ++navToken;
  if (cleanup) { try { cleanup(); } catch (e) { console.error(e); } cleanup = null; }
  const [path, qs] = location.hash.slice(1).split("?");
  const params = { query: new URLSearchParams(qs || "") };
  const m = path.match(/^\/p\/([^/]+)\/(\w+)$/);
  const notFound = () => root.replaceChildren(el("h1", {}, "Not found"),
    el("p", {}, el("a", { href: "#/" }, "Back to projects")));
  try {
    if (m && ROUTES[m[2]]) {
      const job = params.query.get("job");
      if (!ID_RE.test(m[1]) || (job !== null && !ID_RE.test(job))) { notFound(); return; }
      params.id = m[1];
      const c = (await ROUTES[m[2]].render(root, params)) || null;
      if (token !== navToken) { if (c) { try { c(); } catch (e) { console.error(e); } } return; }
      cleanup = c;
    } else {
      await renderProjects(root);
    }
  } catch (err) {
    if (token !== navToken) return;   // a newer navigation owns the page
    root.replaceChildren(el("p", { class: "error" }, err.message),
      el("p", {}, el("a", { href: "#/" }, "Back to projects")));
  }
}

window.addEventListener("hashchange", route);
route();

// The page's code is read fresh from disk, but the running server keeps the code it started
// with. If Stringify was updated since it started, say so plainly instead of half-working.
async function checkStale() {
  try {
    const s = await (await fetch("/api/status")).json();
    let bar = document.getElementById("stale-bar");
    if (s.stale && !bar) {
      bar = el("div", { id: "stale-bar", class: "stale-bar", role: "alert" },
        el("strong", {}, "Stringify was updated since it started. "),
        "Some features won't work until you restart it: close the Stringify Terminal window, then double-click Stringify.command.");
      document.body.prepend(bar);
    }
  } catch { /* server not reachable; nothing to add */ }
}
checkStale();
setInterval(checkStale, 60000);
