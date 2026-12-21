// Small helpers shared by every page: formatting, talking to the server, and
// updating the page in place.

export const $ = (sel, el = document) => el.querySelector(sel);
export const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
export const ACTIVE = ["queued", "scanning", "copying"];

export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const icon = (name, cls = "") => `<svg class="i${cls ? " " + cls : ""}" aria-hidden="true"><use href="#i-${name}"/></svg>`;

// ----- numbers and words -------------------------------------------------------------
export function bytes(n) {
  if (n == null || !isFinite(n)) return "–";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return (i < 2 ? Math.round(n) : n.toFixed(n >= 100 ? 0 : 1)) + " " + units[i];
}
export const rate = (n) => (n ? `${bytes(n)}/s` : "–");
export const plural = (n, word, many) => `${Number(n || 0).toLocaleString()} ${n === 1 ? word : many || word + "s"}`;
export const pct = (n) => `${Math.floor(n || 0)}%`;

/** 48 → "00:00:48", like a stopwatch. */
export function stopwatch(s) {
  s = Math.max(0, Math.round(s || 0));
  return [Math.floor(s / 3600), Math.floor((s % 3600) / 60), s % 60].map((v) => String(v).padStart(2, "0")).join(":");
}
/** 200 → "3 min 20 s" */
export function took(s) {
  if (s == null) return "";
  s = Math.max(1, Math.round(s));
  if (s < 60) return `${s} s`;
  if (s < 3600) return s % 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s / 60} min`;
  return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
}
export function timeLeft(s) {
  if (s == null || !isFinite(s)) return "";
  if (s < 10) return "a few seconds left";
  if (s < 60) return `about ${Math.round(s / 5) * 5} s left`;
  if (s < 3600) return `about ${Math.ceil(s / 60)} min left`;
  return `about ${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min left`;
}
export const clock = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
/** "Today 14:13", "Yesterday 09:02" or "Mon 14 Dec 18:40". */
export function when(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  const today = new Date();
  const days = Math.round((new Date(today.toDateString()) - new Date(d.toDateString())) / 86400000);
  if (days === 0) return `Today ${clock(ts)}`;
  if (days === 1) return `Yesterday ${clock(ts)}`;
  const day = d.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short", year: days > 300 ? "numeric" : undefined });
  return `${day} ${clock(ts)}`;
}
export function ago(ts, now = Date.now() / 1000) {
  const s = Math.max(0, now - ts);
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return when(ts);
}
export const listOf = (items) => (items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`);

/** Keep the end of long paths, where the folder names are: "D:\…\Drive A\Photos". */
export function shortPath(p, max = 40) {
  p = String(p || "");
  if (p.length <= max) return p;
  const sep = p.includes("\\") ? "\\" : "/";
  const parts = p.split(sep);
  let tail = parts.pop();
  while (parts.length > 1 && (parts[parts.length - 1] + sep + tail).length < max - 6) tail = parts.pop() + sep + tail;
  return `${parts[0]}${sep}\u2026${sep}${tail}`;
}
/** Put a relative "2026/Shoot" under a folder, with that folder's kind of slashes. */
export function joinPath(base, rel) {
  const sep = String(base).includes("\\") ? "\\" : "/";
  return String(base).replace(/[\\/]+$/, "") + (rel ? sep + String(rel).split("/").join(sep) : "");
}

// ----- updating the page in place --------------------------------------------------------
// The page is redrawn from the server's state several times a second. Instead of replacing
// the HTML (which would lose focus, hover and running animations), the new HTML is compared
// with what's there and only the differences are changed.
//  - Children with data-key are matched by key, so lists can grow without redrawing.
//  - Elements with data-own keep their children: a script looks after what's inside.
export function setHTML(el, html) {
  if (el.__html === html) return;
  el.__html = html;
  const t = document.createElement("template");
  t.innerHTML = html;
  patch(el, t.content);
}

function patch(a, b) {
  const next = [...b.childNodes];
  const keyed = next.length > 0 && next.every((n) => n.nodeType === 1 && n.hasAttribute("data-key"));
  if (keyed) {
    const old = new Map();
    for (const n of [...a.childNodes]) {
      if (n.nodeType === 1 && n.hasAttribute("data-key") && !old.has(n.getAttribute("data-key"))) old.set(n.getAttribute("data-key"), n);
      else a.removeChild(n);
    }
    let ref = a.firstChild;
    for (const y of next) {
      const key = y.getAttribute("data-key");
      const x = old.get(key);
      if (x && x.nodeName === y.nodeName) {
        old.delete(key);
        update(x, y);
        if (x === ref) ref = ref.nextSibling;
        else a.insertBefore(x, ref);
      } else {
        a.insertBefore(y, ref);
      }
    }
    for (const x of old.values()) a.removeChild(x);
    return;
  }
  const old = [...a.childNodes];
  next.forEach((y, i) => {
    const x = old[i];
    if (!x) a.appendChild(y);
    else if (x.nodeType !== y.nodeType || x.nodeName !== y.nodeName) a.replaceChild(y, x);
    else if (x.nodeType !== 1) { if (x.nodeValue !== y.nodeValue) x.nodeValue = y.nodeValue; }
    else update(x, y);
  });
  for (let i = old.length - 1; i >= next.length; i--) a.removeChild(old[i]);
}

function update(x, y) {
  for (const at of [...x.attributes]) {
    if (!y.hasAttribute(at.name) && !(at.name === "open" && x.tagName === "DETAILS")) x.removeAttribute(at.name);
  }
  for (const at of [...y.attributes]) {
    if (x.getAttribute(at.name) !== at.value) x.setAttribute(at.name, at.value);
  }
  // Once someone has typed in a field or clicked a box, its attributes no longer change what
  // it shows, so set what it shows too: unless it's the field being typed in right now.
  if (x.tagName === "INPUT") {
    if (x.type === "checkbox" || x.type === "radio") {
      if (x.checked !== y.hasAttribute("checked")) x.checked = y.hasAttribute("checked");
    } else if (document.activeElement !== x && x.value !== (y.getAttribute("value") ?? "")) {
      x.value = y.getAttribute("value") ?? "";
    }
  } else if (x.tagName === "OPTION" && document.activeElement !== x.parentElement && x.selected !== y.hasAttribute("selected")) {
    x.selected = y.hasAttribute("selected");
  }
  if (!y.hasAttribute("data-own")) patch(x, y);
}

// ----- talking to offload ------------------------------------------------------------------
export async function get(url) {
  const r = await fetch(url, { cache: "no-store" });
  if (!r.ok) throw new Error(`Request failed (${r.status})`);
  return r.json();
}
export async function post(url, body = {}) {
  try {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok && !data.error) data.error = `Request failed (${r.status})`;
    if (!r.ok) data.ok = false;
    return data;
  } catch {
    return { ok: false, error: "offload isn't running. Start it again from the terminal." };
  }
}

// ----- events --------------------------------------------------------------------------------
// Buttons say what they do with data-action="name"; pages register what each name does.
// While an action runs its button is disabled, so a double click doesn't run it twice.
const actions = {};
const inputs = {};
export const onAction = (name, fn) => { actions[name] = fn; };
export const onInput = (name, fn) => { inputs[name] = fn; };
let afterAction = () => {};
export const setAfterAction = (fn) => { afterAction = fn; };

document.addEventListener("click", async (e) => {
  const el = e.target.closest("[data-action]");
  if (!el || el.disabled || el.getAttribute("aria-disabled") === "true") return;
  const fn = actions[el.dataset.action];
  if (!fn) return;
  e.preventDefault();
  const button = el.tagName === "BUTTON" ? el : null;
  if (button) { button.disabled = true; button.classList.add("busy"); }
  try {
    await fn(el, e);
  } finally {
    if (button) { button.disabled = false; button.classList.remove("busy"); }
    afterAction();
  }
});
for (const type of ["input", "change"]) {
  document.addEventListener(type, (e) => {
    const name = e.target.dataset && e.target.dataset[type === "input" ? "input" : "change"];
    if (name && inputs[name]) inputs[name](e.target, e);
  });
}
document.addEventListener("keydown", (e) => {
  const name = e.key === "Enter" && e.target.dataset && e.target.dataset.enter;
  if (name && actions[name]) {
    e.preventDefault();
    actions[name](e.target, e);
  }
});

export function debounce(fn, ms) {
  let t = 0;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
}
export const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
