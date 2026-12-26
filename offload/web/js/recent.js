// The bottom of the dashboard: past offloads, and a live feed of what offload did.
import { ago, bytes, esc, icon, plural, setHTML, took, when } from "./util.js";
import { shareRowButton } from "./share.js";

export const resultChip = (r) => {
  if (r.state === "done") return `<span class="chip ok">${icon("check")}Safe to format</span>`;
  if (r.state === "partial") return `<span class="chip warn">Not safe yet</span>`;
  if (r.state === "failed") return `<span class="chip bad">Failed</span>`;
  return `<span class="chip">Stopped</span>`;
};

export function offloadWhat(r) {
  const st = r.stats;
  const bits = [];
  if (st && (st.photos || st.videos)) {
    if (st.photos) bits.push(plural(st.photos, "photo"));
    if (st.videos) bits.push(plural(st.videos, "clip"));
  } else if (r.files_total) {
    bits.push(plural(r.files_total, "file"));
  }
  if (r.files_total) bits.push(bytes(r.bytes_done));
  else if (r.state === "done") bits.push("already backed up");
  if (r.elapsed && r.files_total) bits.push(took(r.elapsed));
  return bits.join(" \u00b7 ");
}

export function cover(r, cls = "cover") {
  return r.cover && r.cover_ready
    ? `<span class="${cls}"><img alt="" src="/api/thumb/${esc(r.cover)}.jpg" loading="lazy"></span>`
    : `<span class="${cls} none">${icon("image")}</span>`;
}

export function renderOffloads(el, history, s) {
  const list = history ? history.offloads.slice(0, 5) : [];
  const body = list.length ? `<ul class="offloads">${list.map((r) => `
    <li data-key="${esc(r.id)}">${cover(r)}
      <div class="o-main"><div class="o-title">${esc(r.card_label)}${r.shoot ? ` <span class="o-shoot">${esc(r.shoot)}</span>` : ""}</div>
        <div class="o-sub num">${offloadWhat(r)}</div></div>
      <div class="o-side"><span class="o-when">${when(r.finished)}</span>${resultChip(r)}</div>
      <div class="o-buttons">${s ? shareRowButton(s, r) : ""}${r.open_path ? `<button class="btn ghost small square" data-action="open-job" data-job="${esc(r.id)}" title="Open the folder" aria-label="Open the folder">${icon("folder")}</button>` : ""}</div>
    </li>`).join("")}</ul>`
    : `<div class="empty-note">${icon("sd")}<p>${history ? "Cards you offload show up here." : "Loading\u2026"}</p></div>`;
  setHTML(el, `<div class="panel-head"><h2>Recent offloads</h2>${list.length ? `<a class="see-all" href="#/logs">See all${icon("chevron")}</a>` : ""}</div>${body}`);
}

export const levelIcon = { ok: "check", warn: "alert", error: "x", info: "" };

export function feedItem(a, now) {
  return `<li class="feed-${a.level}" data-key="a${a.seq}"><span class="f-dot">${levelIcon[a.level] ? icon(levelIcon[a.level]) : ""}</span>
    <span class="f-text">${esc(a.text)}</span><time class="f-time" datetime="${new Date(a.t * 1000).toISOString()}"
    title="${new Date(a.t * 1000).toLocaleString()}">${ago(a.t, now)}</time></li>`;
}

export function renderActivity(el, s) {
  const items = (s.activity || []).slice(0, 7);
  const now = s.time || Date.now() / 1000;
  setHTML(el, `<div class="panel-head"><h2>Activity</h2><span class="live-dot" title="Updates as it happens"></span></div>${
    items.length ? `<ul class="feed">${items.map((a) => feedItem(a, now)).join("")}</ul>`
      : `<div class="empty-note">${icon("logs")}<p>Plug in a card and you'll see each step here.</p></div>`}`);
}
