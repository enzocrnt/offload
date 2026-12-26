// Logs: every past offload with its details, and everything offload did, with a search.
import { $, bytes, clock, esc, icon, onAction, onInput, plural, rate, setHTML, took } from "./util.js";
import { loadHistory, onActivity, render as redraw, store } from "./shell.js";
import { cover, levelIcon, offloadWhat, resultChip } from "./recent.js";
import { shareRowButton } from "./share.js";

const STEP = 40; // rows added by "Show more"
const view = { tab: "offloads", search: "", problems: false, limit: STEP };

export const enter = () => { loadHistory(); };
onActivity(() => { if (store.page === "logs") loadHistory(); });

/** "Today", "Yesterday" or "Monday 14 December": the heading over each day. */
function dayOf(ts) {
  const d = new Date(ts * 1000);
  const now = new Date();
  const days = Math.round((new Date(now.toDateString()) - new Date(d.toDateString())) / 86400000);
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  return d.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long", year: d.getFullYear() === now.getFullYear() ? undefined : "numeric" });
}

function byDay(items, time) {
  const days = [];
  for (const item of items) {
    const day = dayOf(time(item));
    if (!days.length || days[days.length - 1].day !== day) days.push({ day, items: [] });
    days[days.length - 1].items.push(item);
  }
  return days;
}

const has = (text) => text.toLowerCase().includes(view.search.trim().toLowerCase());
const wasProblem = (r) => r.state === "failed" || r.state === "partial" || r.error_count > 0;

function shownOffloads(h) {
  return h.offloads.filter((r) => (!view.problems || wasProblem(r))
    && has([r.card_label, r.shoot, r.message, r.open_path, ...(r.cameras || []), ...(r.dests || []).map((d) => d.name)].join(" ")));
}
function shownActivity(h) {
  return h.activity.filter((a) => (!view.problems || a.level === "warn" || a.level === "error") && has(a.text));
}

function details(r) {
  const drives = (r.dests || []).map((d) => {
    const ok = d.ok && !d.failed;
    const what = d.ok ? `${plural(d.copied, "file")} copied${d.failed ? `, ${d.failed} failed` : ""}` : esc(d.error || "Couldn't copy here");
    return `<li><span class="step-mark ${ok ? "done" : "bad"}">${icon(ok ? "check" : "x")}</span>
      <div><b>${esc(d.name)}</b><span class="log-path" title="${esc(d.path)}">${esc(d.path)}</span></div><span class="muted num">${what}</span></li>`;
  }).join("");
  const facts = [
    ["Camera", (r.cameras || []).join(", ")],
    ["Speed", r.avg_speed ? rate(r.avg_speed) : ""],
    ["Took", r.elapsed ? took(r.elapsed) : ""],
    ["Already backed up", r.files_already ? plural(r.files_already, "file") : ""],
    ["Finished", r.finished ? new Date(r.finished * 1000).toLocaleString() : ""],
  ].filter(([, v]) => v).map(([k, v]) => `<div><dt>${k}</dt><dd class="num">${esc(v)}</dd></div>`).join("");
  const more = r.error_count > (r.errors || []).length ? `<li>and ${r.error_count - r.errors.length} more</li>` : "";
  const problems = r.error_count ? `<div class="log-problems"><b>${icon("alert")}${plural(r.error_count, "problem")}</b>
    <ul>${r.errors.map((e) => `<li>${esc(e)}</li>`).join("")}${more}</ul></div>` : "";
  return `<div class="log-more"><p>${esc(r.message)}</p>${drives ? `<ul class="log-drives">${drives}</ul>` : ""}
    ${facts ? `<dl class="log-facts">${facts}</dl>` : ""}${problems}</div>`;
}

function offloadRow(r, s) {
  return `<li class="log-row" data-key="${esc(r.id)}"><details>
      <summary>${cover(r)}
        <div class="o-main"><div class="o-title">${esc(r.card_label)}${r.shoot ? ` <span class="o-shoot">${esc(r.shoot)}</span>` : ""}</div>
          <div class="o-sub num">${offloadWhat(r)}</div></div>
        <div class="o-side"><span class="o-when">${clock(r.finished)}</span>${resultChip(r)}</div>${icon("chevron", "turn")}</summary>
      ${details(r)}</details>
    <div class="o-buttons">${shareRowButton(s, r)}${r.open_path ? `<button class="btn ghost small square" data-action="open-job" data-job="${esc(r.id)}" title="Open the folder" aria-label="Open the folder">${icon("folder")}</button>` : ""}</div></li>`;
}

const activityRow = (a) => `<li class="feed-${a.level}" data-key="a${a.seq}"><span class="f-dot">${levelIcon[a.level] ? icon(levelIcon[a.level]) : ""}</span>
  <span class="f-text">${esc(a.text)}</span><time class="f-time num" datetime="${new Date(a.t * 1000).toISOString()}">${clock(a.t)}</time></li>`;

function empty(offloads) {
  if (view.search || view.problems) {
    return `<div class="panel log-day"><div class="empty-note">${icon(view.search ? "logs" : "check")}<p>${view.search ? `Nothing matches \u201c${esc(view.search)}\u201d${view.problems ? " with problems" : ""}.` : "No problems. Nice."}</p></div></div>`;
  }
  return `<div class="panel log-day"><div class="empty-note">${icon(offloads ? "sd" : "logs")}<p>${offloads ? "Cards you offload show up here." : "Plug in a card and you'll see each step here."}</p></div></div>`;
}

function body(h, s) {
  if (!h) return `<p class="page-lead">Loading\u2026</p>`;
  const offloads = view.tab === "offloads";
  const all = offloads ? shownOffloads(h) : shownActivity(h);
  if (!all.length) return empty(offloads);
  const days = byDay(all.slice(0, view.limit), offloads ? (r) => r.finished : (a) => a.t);
  return days.map(({ day, items }) => `<section class="log-group"><h2 class="log-date">${day}</h2>
    <div class="panel log-day"><ul class="${offloads ? "log-list" : "feed"}">${items.map((x) => (offloads ? offloadRow(x, s) : activityRow(x))).join("")}</ul></div></section>`).join("")
    + (all.length > view.limit ? `<button class="btn outline log-show" data-action="log-more">Show more</button>` : "");
}

export function render() {
  const s = store.state;
  const h = store.history;
  const done = h ? h.offloads.filter((r) => r.files_total) : [];
  const total = done.reduce((n, r) => n + (r.bytes_done || 0), 0);
  const tab = (name, label, n) => `<button class="seg-btn ${view.tab === name ? "on" : ""}" data-action="log-tab" data-tab="${name}" aria-pressed="${view.tab === name}">${label}${n ? ` <span class="num">${n}</span>` : ""}</button>`;
  setHTML($("#page-logs"), `
    <header class="page-head"><div class="page-head-left"><h1>Logs</h1></div>
      <span class="muted num">${done.length ? `${plural(done.length, "offload")} \u00b7 ${bytes(total)} copied` : ""}</span></header>
    <div class="log-tools">
      <div class="seg" role="group" aria-label="What to show">${tab("offloads", "Offloads", h && h.offloads.length)}${tab("activity", "Activity", h && h.activity.length)}</div>
      <input class="input log-search" type="search" value="${esc(view.search)}" data-input="log-search" placeholder="${view.tab === "offloads" ? "Search card, shoot, camera or folder" : "Search activity"}" aria-label="Search the logs" spellcheck="false">
      <button class="btn small outline log-filter ${view.problems ? "on" : ""}" data-action="log-problems" aria-pressed="${view.problems}">${icon("alert")}Problems only</button>
    </div>
    <div class="log-body">${body(h, s)}</div>`);
}

onAction("log-tab", (el) => { view.tab = el.dataset.tab; view.limit = STEP; redraw(); });
onAction("log-problems", () => { view.problems = !view.problems; view.limit = STEP; redraw(); });
onAction("log-more", () => { view.limit += STEP; redraw(); });
onInput("log-search", (el) => { view.search = el.value; view.limit = STEP; redraw(); });
