// The app shell: which page is showing, the sidebar, and the loop that keeps
// everything in step with offload.
import { $, $$, ACTIVE, esc, get, setHTML, setAfterAction, pct } from "./util.js";

export const store = {
  state: null, // the latest /api/state
  history: null, // /api/history: past offloads and the full activity feed
  page: "dashboard",
  online: true,
  seen: new Map(), // job id -> the state it had on the last poll
  lastSeq: null, // the newest activity line already shown
};

const pages = {};
const listeners = [];
/** Run fn(job) whenever a job stops: done, partial, failed or stopped. */
export const onJobFinished = (fn) => listeners.push(fn);
const renderListeners = [];
/** Run fn(store) after every refresh, whichever page is showing. */
export const onRender = (fn) => renderListeners.push(fn);
const activityListeners = [];
/** Run fn(line) for each new line in the activity feed (not the ones there when the page opened). */
export const onActivity = (fn) => activityListeners.push(fn);

// ----- the data loop -------------------------------------------------------------------
let timer = 0;
let running = null;
let again = false;

export function refresh() {
  if (running) {
    again = true;
    return running;
  }
  clearTimeout(timer);
  running = (async () => {
    try {
      store.state = await get("/api/state");
      store.online = true;
      noticeChanges();
      render();
    } catch {
      store.online = false;
    }
    renderShell();
    renderListeners.forEach((fn) => fn(store));
  })().finally(() => {
    running = null;
    if (again) {
      again = false;
      refresh();
      return;
    }
    const s = store.state;
    const busy = s && (s.jobs.some((j) => ACTIVE.includes(j.state)) || s.cards.some((c) => c.checking || c.ejecting));
    timer = setTimeout(refresh, !store.online ? 2000 : busy ? 400 : 1000);
  });
  return running;
}
setAfterAction(refresh);

export async function loadHistory() {
  try {
    store.history = await get("/api/history");
  } catch {
    return;
  }
  render();
}

function noticeChanges() {
  const s = store.state;
  for (const j of s.jobs) {
    const before = store.seen.get(j.id);
    if (before && ACTIVE.includes(before) && !ACTIVE.includes(j.state)) listeners.forEach((fn) => fn(j));
    store.seen.set(j.id, j.state);
  }
  const lines = s.activity || [];
  const newest = lines.length ? lines[0].seq : 0;
  if (store.lastSeq !== null) {
    lines.filter((l) => l.seq > store.lastSeq).reverse().forEach((l) => activityListeners.forEach((fn) => fn(l)));
  }
  store.lastSeq = Math.max(store.lastSeq || 0, newest);
}
onJobFinished(() => loadHistory());

// ----- pages ----------------------------------------------------------------------------
export function render() {
  if (!store.state) return;
  const page = pages[store.page];
  if (page) page.render(store);
}

function route() {
  const name = (location.hash.match(/^#\/(\w+)/) || [])[1];
  const page = name in pages ? name : "dashboard";
  if (!pages[page]) return;
  const changed = page !== store.page;
  store.page = page;
  for (const s of $$(".page")) s.hidden = s.id !== `page-${page}`;
  for (const a of $$(".nav a")) {
    a.classList.toggle("active", a.dataset.page === page);
    if (a.dataset.page === page) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  if (changed) window.scrollTo(0, 0);
  if (pages[page].enter) pages[page].enter(store);
  render();
}
export function addPage(name, module) {
  pages[name] = module;
}

// ----- the sidebar -------------------------------------------------------------------------
function renderShell() {
  $("#offline").hidden = store.online;
  const s = store.state;
  let cls = "";
  let text = "Watching for SD cards\u2026";
  let progress = null;
  if (!store.online) {
    cls = "off";
    text = "offload isn't running";
  } else if (s) {
    const copying = s.jobs.find((j) => j.state === "copying");
    const reading = s.jobs.find((j) => j.state === "scanning") || s.cards.find((c) => c.checking && c.present);
    if (copying) {
      cls = "busy";
      text = `Copying ${esc(copying.card_label)} \u00b7 <span class="num">${pct(copying.percent)}</span>`;
      progress = copying.percent;
    } else if (reading) {
      cls = "busy";
      text = `Reading ${esc(reading.card_label || reading.label)}\u2026`;
    } else if (!s.destinations.length) {
      text = "Choose where photos go to start";
    }
  }
  const el = $("#watchStatus");
  el.className = `watch ${cls}`;
  setHTML(el, `<span class="dot"></span><span style="flex:1;min-width:0">${text}${
    progress === null ? "" : `<div class="watch-bar"><i style="width:${progress}%"></i></div>`}</span>`);
  // The app window sends its own alerts from the tray icon.
  $("#alertsBtn").hidden = (s && s.desktop) || !("Notification" in window) || Notification.permission !== "default";
}

$("#alertsBtn").addEventListener("click", () => Notification.requestPermission().then(renderShell));
window.addEventListener("hashchange", route);

export function start() {
  route();
  refresh();
  loadHistory();
}
