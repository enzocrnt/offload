// First run: one question, "where should your photos go?", asked in a pop-up the first time
// offload has nowhere to copy to. Once a folder is saved it never shows again (Settings has the rest).
import { $, esc, icon, joinPath, onAction, post } from "./util.js";
import { onRender, refresh } from "./shell.js";
import { pickFolder } from "./picker.js";
import { clean } from "./settings.js";

const LATER = "offload.setupLater"; // "Later" lasts until offload is opened again
let dlg = null;
let path = "";
let name = "Photos";
let problem = "";
let busy = false;
let suggested = "";

const needsSetup = (s) => !!s && !s.demo && !s.destinations.length;

async function suggestion() {
  if (suggested) return suggested;
  try {
    const places = await (await fetch("/api/browse", { cache: "no-store" })).json();
    const pics = (places.folders || []).find((f) => f.name === "Pictures") || (places.folders || []).find((f) => f.name === "Home");
    suggested = pics ? joinPath(pics.path, "offload") : "";
  } catch {
    suggested = "";
  }
  return suggested;
}

function draw() {
  dlg.innerHTML = `<div class="dlg setup">
    <img class="setup-logo" src="/static/brand/logo.svg" alt="" width="48" height="48">
    <h2>Where should your photos go?</h2>
    <p class="dlg-body">offload copies every card here, checks each copy, then tells you the card is safe to format.
      Each day and shoot gets its own folder inside.</p>
    <div class="setup-path">
      <span class="setup-folder">${icon("folder")}</span>
      <input class="input mono" id="setupPath" data-enter="setup-save" value="${esc(path)}" placeholder="C:\\Users\\you\\Pictures\\offload" spellcheck="false" aria-label="Folder for your photos">
      <button type="button" class="btn outline" data-action="setup-browse">Browse\u2026</button>
    </div>
    ${problem ? `<p class="setup-problem">${icon("alert")}${esc(problem)}</p>` : ""}
    <p class="setup-hint">${icon("info")}You can add a second backup drive later in Settings, so your photos survive a broken laptop.</p>
    <div class="dlg-buttons">
      <button type="button" class="btn ghost" data-action="setup-later">Later</button>
      <button type="button" class="btn primary" data-action="setup-save" ${busy ? "disabled" : ""}>${busy ? "Saving\u2026" : "Use this folder"}</button>
    </div>
  </div>`;
  const input = $("#setupPath");
  input.addEventListener("input", () => { path = input.value; problem = ""; });
}

/** Open the pop-up (from the dashboard's "Choose where photos go", or by itself on first run). */
export async function openSetup() {
  if (!dlg) {
    dlg = document.createElement("dialog");
    dlg.className = "setup-dialog";
    dlg.addEventListener("cancel", () => sessionStorage.setItem(LATER, "1"));
    document.body.appendChild(dlg);
  }
  if (dlg.open) return;
  problem = "";
  busy = false;
  path = path || (await suggestion());
  draw();
  dlg.showModal();
  $("#setupPath").focus();
}

onAction("setup", () => openSetup());
onAction("setup-later", () => {
  sessionStorage.setItem(LATER, "1");
  dlg.close();
});
onAction("setup-browse", async () => {
  const pick = await pickFolder({ title: "Choose a folder for your photos", start: path });
  if (!pick) return;
  path = pick.path;
  name = pick.name && pick.name !== "offload" ? pick.name : "Photos";
  problem = "";
  draw();
});
onAction("setup-save", async () => {
  if (busy) return;
  path = ($("#setupPath")?.value || "").trim();
  if (!path) {
    problem = "Choose a folder first.";
    draw();
    return;
  }
  busy = true;
  draw();
  const current = (await (await fetch("/api/state", { cache: "no-store" })).json()).settings;
  const res = await post("/api/settings", { ...clean(current), destinations: [{ name, path, enabled: true }], min_copies: 1 });
  busy = false;
  if (!res.ok) {
    problem = res.error || "Couldn't save that folder.";
    draw();
    return;
  }
  dlg.close();
  await refresh();
});

// Ask once on the first run, and again if a card shows up with nowhere to go.
let lastCards = null; // null until the first look, so a card already in doesn't count as arriving
onRender((store) => {
  const s = store.state;
  if (!s) return;
  const cardArrived = lastCards !== null && s.cards.length > lastCards;
  lastCards = s.cards.length;
  if (!needsSetup(s)) return;
  if (document.querySelector("dialog[open]")) return;
  if (sessionStorage.getItem(LATER) && !cardArrived) return;
  openSetup();
});
