// A folder picker for choosing where copies go. Browsers can't hand a page the real path of
// a folder, so offload lists folders itself (only on this computer, only folder names).
import { $, bytes, esc, icon, onAction, post, setHTML } from "./util.js";

let places = null; // drives and handy folders, loaded when the picker opens
let here = null; // the folder being looked at, from /api/browse?path=
let problem = "";
let making = false;
let opts = {};
let done = null;

async function browse(path = "") {
  const r = await fetch(`/api/browse${path ? `?path=${encodeURIComponent(path)}` : ""}`, { cache: "no-store" });
  const data = await r.json().catch(() => ({ error: "offload isn't running." }));
  if (!r.ok || data.error) throw new Error(data.error || "Couldn't open that folder.");
  return data;
}

/**
 * Show the picker. Resolves to {path, free, total, name} for the folder chosen, or null.
 * options: {title, start, used: [{name, path}] already taken by other drives}
 */
export async function pickFolder(options = {}) {
  opts = options;
  here = null;
  problem = "";
  making = false;
  const dlg = $("#picker");
  setHTML(dlg, `<div class="pk"><div class="pk-loading"><span class="spinner"></span>Looking for drives\u2026</div></div>`);
  dlg.showModal();
  const result = new Promise((resolve) => {
    done = resolve;
    dlg.addEventListener("close", () => { if (done) { done(null); done = null; } }, { once: true });
  });
  try {
    places = await browse();
  } catch (e) {
    places = { drives: [], folders: [] };
    problem = e.message;
  }
  if (options.start) {
    try {
      here = await browse(options.start);
    } catch {
      here = null; // the folder isn't there anymore: start from the drives
    }
  }
  draw();
  return result;
}

function finish(value) {
  const dlg = $("#picker");
  const resolve = done;
  done = null;
  if (resolve) resolve(value);
  dlg.close();
}

const driveIcon = (d) => (d.kind === "removable" ? "usb" : d.kind === "network" ? "cloud" : "drive");
const sameFolder = (a, b) => String(a).toLowerCase().replace(/[\\/]+$/, "") === String(b).toLowerCase().replace(/[\\/]+$/, "");

function driveOf(path) {
  if (!places) return null;
  const p = String(path).toLowerCase();
  return places.drives.filter((d) => p.startsWith(d.path.toLowerCase())).sort((a, b) => b.path.length - a.path.length)[0] || null;
}

/** A name for a drive picked here: its label ("Samsung T7"), or the folder's own name. */
function suggestName(path) {
  const d = driveOf(path);
  const label = d ? d.name.replace(/\s*\([A-Za-z]:\)$/, "") : "";
  const parts = String(path).split(/[\\/]/).filter(Boolean);
  const folder = parts.length > 1 ? parts[parts.length - 1] : "";
  // The drive's own label ("Samsung T7") says the most, unless it's the system drive or a generic one.
  if (label && !(d && d.system) && !["Local Disk", "USB drive", "Network drive"].includes(label)) return label;
  return folder || label || "Backup drive";
}

function warning() {
  if (!here) return "";
  if (here.on_card) return `<p class="pk-warn bad">${icon("alert")}This folder is on a memory card. Choose a folder on another drive.</p>`;
  const taken = (opts.used || []).find((u) => sameFolder(u.path, here.path));
  if (taken) return `<p class="pk-warn">${icon("alert")}${esc(taken.name)} already copies to this folder.</p>`;
  const d = driveOf(here.path);
  if (d && d.system) return `<p class="pk-warn">${icon("info")}This is your computer's main drive. It works, but a separate drive keeps your photos safe if this computer breaks.</p>`;
  return "";
}

function draw() {
  const dlg = $("#picker");
  const drives = places ? places.drives : [];
  const folders = places ? places.folders : [];
  const current = here ? driveOf(here.path) : null;
  const side = `<aside class="pk-side">
    <h3>Drives</h3>
    ${drives.length ? drives.map((d) => `<button class="pk-place ${current === d ? "on" : ""}" data-action="pk-go" data-path="${esc(d.path)}"
        ${d.card ? `disabled title="This is a memory card"` : ""}>
        ${icon(d.card ? "sd" : driveIcon(d))}<span><b>${esc(d.name)}</b><small class="num">${d.card ? "Memory card" : d.total ? `${bytes(d.free)} free` : ""}${d.system ? " \u00b7 Main drive" : ""}</small></span></button>`).join("")
      : `<p class="pk-none">No drives found.</p>`}
    <h3>Folders</h3>
    ${folders.map((f) => `<button class="pk-place" data-action="pk-go" data-path="${esc(f.path)}">${icon(f.name === "Home" ? "home" : f.name === "Pictures" ? "image" : f.name === "Videos" ? "play" : "folder")}<span><b>${esc(f.name)}</b></span></button>`).join("")}
  </aside>`;

  let main;
  if (!here) {
    main = `<div class="pk-start">${icon("drive")}<b>Pick a drive on the left</b><p>An external SSD, a USB drive or a second internal drive is best: if one drive fails, your other copy is safe.</p></div>`;
  } else {
    const crumbs = here.crumbs.map((c, i) => i === here.crumbs.length - 1
      ? `<span class="crumb now">${esc(c.name)}</span>`
      : `<button class="crumb" data-action="pk-go" data-path="${esc(c.path)}">${esc(c.name)}</button>`).join(`<i>\u203a</i>`);
    main = `<nav class="crumbs" aria-label="Folder path">${crumbs}</nav>
      <div class="pk-tools">
        <button class="btn small ghost" data-action="pk-go" data-path="${esc(here.parent || "")}" ${here.parent ? "" : "disabled"}>${icon("up")}Up</button>
        <button class="btn small ghost" data-action="pk-new" ${here.on_card ? "disabled" : ""}>${icon("folder-plus")}New folder</button>
      </div>
      ${making ? `<div class="pk-newrow">${icon("folder-plus")}<input class="input" id="pkNewName" data-enter="pk-make" placeholder="Name for the new folder" maxlength="80" spellcheck="false" aria-label="New folder name">
        <button class="btn small primary" data-action="pk-make">Create</button><button class="btn small ghost" data-action="pk-new-cancel">Cancel</button></div>` : ""}
      <ul class="pk-list">${here.folders.map((f) => `<li data-key="${esc(f.path)}"><button data-action="pk-go" data-path="${esc(f.path)}">${icon("folder")}<span>${esc(f.name)}</span>${icon("chevron", "go")}</button></li>`).join("")}</ul>
      ${here.folders.length ? "" : `<p class="pk-empty">No folders in here. You can use this one, or make a new folder.</p>`}
      ${here.more ? `<p class="pk-empty">\u2026and ${here.more} more folders</p>` : ""}`;
  }

  const chosen = here
    ? `<div class="pk-chosen">${icon("folder")}<span class="mono" title="${esc(here.path)}">${esc(here.path)}</span>${here.total ? `<small class="num">${bytes(here.free)} free</small>` : ""}</div>`
    : `<div class="pk-chosen none">No folder chosen yet</div>`;
  setHTML(dlg, `<div class="pk">
    <header class="pk-head"><div><h2>${esc(opts.title || "Choose a backup folder")}</h2>
      <p>offload puts each shoot in its own folder inside the one you choose.</p></div>
      <button class="btn ghost small square" data-action="pk-cancel" aria-label="Close">${icon("x")}</button></header>
    <div class="pk-body">${side}<section class="pk-main">${main}</section></div>
    ${problem ? `<p class="pk-warn bad pk-problem">${icon("alert")}${esc(problem)}</p>` : ""}
    <footer class="pk-foot">${chosen}${warning()}
      <div class="pk-buttons"><button class="btn ghost" data-action="pk-cancel">Cancel</button>
      <button class="btn primary" data-action="pk-use" ${!here || here.on_card ? "disabled" : ""}>Use this folder</button></div></footer>
  </div>`);
  if (making) {
    const input = $("#pkNewName");
    if (input && document.activeElement !== input) input.focus();
  }
}

onAction("pk-go", async (el) => {
  if (!el.dataset.path) return;
  problem = "";
  making = false;
  try {
    here = await browse(el.dataset.path);
  } catch (e) {
    problem = e.message;
  }
  draw();
  const list = $("#picker .pk-list");
  if (list) list.scrollTop = 0;
});
onAction("pk-new", () => {
  making = true;
  problem = "";
  draw();
});
onAction("pk-new-cancel", () => {
  making = false;
  draw();
});
onAction("pk-make", async () => {
  const input = $("#pkNewName");
  const name = input ? input.value.trim() : "";
  if (!name || !here) return;
  const res = await post("/api/mkdir", { parent: here.path, name });
  if (!res.ok) {
    problem = res.error || "Couldn't make that folder.";
    draw();
    return;
  }
  making = false;
  problem = "";
  try {
    here = await browse(res.path); // step into the new folder, ready to use
  } catch (e) {
    problem = e.message;
  }
  draw();
});
onAction("pk-use", () => {
  if (here && !here.on_card) finish({ path: here.path, free: here.free, total: here.total, name: suggestName(here.path) });
});
onAction("pk-cancel", () => finish(null));
