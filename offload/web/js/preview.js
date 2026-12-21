// The photo panel: the newest shot as it's copied, and a filmstrip of the ones before it.
import { $, esc, icon, onAction, setHTML } from "./util.js";

let pinned = null; // a shot the user clicked, shown instead of the newest one
let pinnedJob = null;
let shown = null; // the preview on the stage now

const thumbUrl = (id) => `/api/thumb/${id}.jpg`;

function exposure(s) {
  if (!s) return "";
  return s >= 1 ? `${Math.round(s * 10) / 10} s` : `1/${Math.round(1 / s)} s`;
}
function clipLength(s) {
  if (!s && s !== 0) return "";
  s = Math.round(s);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
function shotLine(info, kind) {
  if (!info) return "";
  const bits = [];
  if (info.camera) bits.push(esc(info.camera.replace(/[-_]/g, " ")));
  if (info.lens) bits.push(esc(info.lens));
  if (kind === "videos") {
    if (info.duration_s) bits.push(`${clipLength(info.duration_s)} clip`);
  } else {
    if (info.focal_mm) bits.push(`${Math.round(info.focal_mm)} mm`);
    if (info.f_number) bits.push(`f/${Number(info.f_number).toFixed(1).replace(/\.0$/, "")}`);
    if (info.exposure_s) bits.push(exposure(info.exposure_s));
    if (info.iso) bits.push(`ISO ${info.iso}`);
  }
  return bits.join(" \u00b7 ");
}
function takenAt(info) {
  if (!info || !info.taken) return "";
  const d = new Date(info.taken);
  return isNaN(d) ? "" : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function render(card, last) {
  const j = card && card.job;
  const recent = j && j.recent ? [...j.recent].reverse() : []; // newest first
  if (j && pinnedJob !== j.id) {
    pinned = null;
    pinnedJob = j.id;
  }
  const ready = recent.filter((r) => r.ready);
  const pick = (pinned && recent.find((r) => r.key === pinned)) || ready[0] || null;
  if (!pick) pinned = null;

  let still = null; // {thumb, name, info, kind, files}
  let empty = "";
  if (pick) still = pick;
  else if (card && card.cover) still = { thumb: card.cover, name: "Newest photo on the card", kind: "photos" };
  else if (!card && last && last.cover && last.cover_ready) still = { thumb: last.cover, name: `From ${last.card_label}${last.shoot ? ` \u00b7 ${last.shoot}` : ""}`, kind: "photos" };
  else if (recent.length) empty = "Making a preview\u2026";
  else if (card && card.present) empty = "The newest photo shows up here.";
  else empty = "Photos show up here as they're copied.";

  stage(still, empty, j && j.state === "copying", !!pinned);
  caption(still);
  film(recent, still);
}

function stage(still, empty, live, isPinned) {
  const el = $("#stage");
  const id = still ? still.thumb : null;
  el.classList.toggle("has-photo", !!id);
  el.classList.toggle("video", !!(still && still.kind === "videos"));
  const tag = $(".stage-tag", el) || el.appendChild(Object.assign(document.createElement("div"), { className: "stage-tag" }));
  setHTML(tag, isPinned ? `<button class="chip blue" data-action="latest">${icon("arrow")}Show the newest</button>`
    : live && id ? `<span class="chip live-chip"><span class="rec"></span>Live</span>` : "");
  setHTML($("#stageEmpty"), id ? "" : `${icon("camera")}<p>${esc(empty)}</p>`);
  if (id === shown) return;
  shown = id;
  const old = [...el.querySelectorAll(".layer")];
  if (!id) {
    old.forEach((n) => n.remove());
    return;
  }
  const layer = document.createElement("div");
  layer.className = "layer";
  layer.innerHTML = `<img class="bg" alt="" src="${thumbUrl(id)}"><img class="fg" alt="${esc(still.name || "")}" src="${thumbUrl(id)}">${
    still.kind === "videos" ? `<span class="play">${icon("play")}</span>` : ""}`;
  const fg = layer.querySelector(".fg");
  const done = () => {
    layer.classList.add("in");
    setTimeout(() => old.forEach((n) => n.remove()), 450);
  };
  fg.addEventListener("load", done, { once: true });
  fg.addEventListener("error", done, { once: true });
  el.insertBefore(layer, tag);
}

function caption(still) {
  const el = $("#caption");
  if (!still || !still.info) {
    setHTML(el, still ? `<div class="cap-name">${esc(still.name)}</div>` : "");
    return;
  }
  const files = (still.files || []).map((f) => `<span class="ext">${esc(f)}</span>`).join("");
  const time = takenAt(still.info);
  setHTML(el, `<div class="cap-name"><span title="${esc(still.name)}">${esc(still.name)}</span>${files}${time ? `<span class="cap-time num">${time}</span>` : ""}</div>
    <div class="cap-line">${shotLine(still.info, still.kind) || "&nbsp;"}</div>`);
}

function film(recent, still) {
  const el = $("#film");
  el.hidden = recent.length < 2;
  setHTML(el, recent.map((r) => `<button class="frame ${still && still.key === r.key ? "on" : ""} ${r.kind}" data-key="${esc(r.key)}"
      data-action="pick-shot" data-shot="${esc(r.key)}" title="${esc(r.name)}" aria-label="${esc(r.name)}">
      ${r.ready ? `<img alt="" src="${thumbUrl(r.thumb)}" loading="lazy">` : `<span class="shimmer"></span>`}
      ${r.kind === "videos" ? `<span class="badge-play">${icon("play")}</span>` : ""}</button>`).join(""));
}

onAction("pick-shot", async (el) => {
  pinned = el.dataset.shot;
});
onAction("latest", async () => {
  pinned = null;
});
