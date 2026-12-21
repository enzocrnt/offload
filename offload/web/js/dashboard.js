// The dashboard: what's happening with the card that's plugged in.
import { $, ACTIVE, bytes, esc, icon, onAction, post, setHTML } from "./util.js";
import * as hero from "./hero.js";
import * as stats from "./stats.js";
import * as details from "./details.js";
import * as preview from "./preview.js";
import * as actions from "./actions.js";
import { renderActivity, renderOffloads } from "./recent.js";

let chosen = null; // the card picked with the tabs, while it's still around

/** The card to show: the one picked, else the one being copied, else the newest. */
function pickCard(cards) {
  const picked = chosen && cards.find((c) => c.id === chosen);
  if (picked) return picked;
  chosen = null;
  return cards.find((c) => c.job && ACTIVE.includes(c.job.state)) || cards.find((c) => c.present) || cards[0] || null;
}

export function render(store) {
  const s = store.state;
  const card = pickCard(s.cards);
  renderDemo(s);
  renderTabs(s, card);
  renderDrives(s);
  hero.render($("#hero"), s, card);
  const last = store.history && store.history.offloads[0];
  stats.render($("#stats"), card, last);
  details.render($("#details"), s, card);
  preview.render(card, last);
  actions.render($("#actions"), s, card, last);
  renderOffloads($("#recent"), store.history, s);
  renderActivity($("#activity"), s);
}

function renderTabs(s, card) {
  const el = $("#cardTabs");
  if (s.cards.length < 2) {
    setHTML(el, "");
    return;
  }
  setHTML(el, s.cards.map((c) => {
    const ph = hero.phase(c);
    const j = c.job;
    const note = ph === "copying" ? `<span class="num">${Math.floor(j.percent)}%</span>` : { safe: "Safe", new: "New files",
      partial: "Not safe yet", failed: "Failed", removed: "Removed", scanning: "Reading", checking: "Checking", queued: "Next",
      stopped: "Stopped", empty: "Empty" }[ph] || "";
    return `<button class="card-tab ${c === card ? "on" : ""} t-${ph}" data-key="${esc(c.id)}" data-action="pick-card"
      data-card="${esc(c.id)}" role="tab" aria-selected="${c === card}">
      <span class="dot"></span>${esc(c.label)}<span class="note">${note}</span></button>`;
  }).join(""));
}

function renderDrives(s) {
  setHTML($("#driveChips"), s.destinations.map((d, i) => {
    const cls = !d.enabled ? "off" : d.connected ? "" : "gone";
    const free = !d.enabled ? "Turned off" : d.connected ? `${bytes(d.free)} free` : "Not connected";
    return `<button class="drive-chip ${cls}" data-key="${esc(d.name)}" data-action="open-dest" data-dest="${i}"
      title="${esc(d.path)}${d.warning ? "\n" + esc(d.warning) : ""}">
      ${icon("drive")}<span><b>${esc(d.name)}</b><small class="num">${free}</small></span>
      ${d.warning ? `<span class="warn-dot" aria-label="${esc(d.warning)}"></span>` : ""}</button>`;
  }).join(""));
}

function renderDemo(s) {
  const el = $("#demoBar");
  const d = s.demo;
  el.hidden = !d;
  if (!d) return;
  setHTML(el, `
    <span class="tag">Demo</span>
    <span class="what">${d.inserted ? "The demo card is plugged in. Shoot more photos to see new files get copied."
      : "A pretend SD card, so you can try offload without a card reader."}</span>
    <span class="btns">${d.inserted
      ? `<button class="btn small outline" data-action="demo" data-demo="shoot">Shoot 3 more photos</button>
         <button class="btn small ghost" data-action="demo" data-demo="eject">Pull out the card</button>`
      : `<button class="btn small primary" data-action="demo" data-demo="insert">Plug in the demo card</button>`}
      <button class="btn small ghost" data-action="demo" data-demo="reset" title="Delete the demo card and its copies">Reset</button></span>`);
}

onAction("demo", async (el) => {
  await post(`/api/demo/${el.dataset.demo}`);
});
onAction("pick-card", async (el) => {
  chosen = el.dataset.card;
});
onAction("open-dest", async (el) => {
  await post("/api/open", { dest: Number(el.dataset.dest) });
});
