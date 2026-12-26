// Settings: where copies go, how safe "safe" is, what happens on its own, and alerts.
// Changes are kept as a draft until Save, so nothing half-typed is ever used.
import { $, bytes, esc, icon, onAction, onInput, post, setHTML } from "./util.js";
import { refresh } from "./shell.js";
import { pref, setPref } from "./celebrate.js";
import { confirmBox } from "./dialogs.js";
import { pickFolder } from "./picker.js";
import { toast } from "./toasts.js";

let draft = null; // the settings being edited
let saved = null; // the settings as last saved, to tell what changed
let problem = "";
let notice = "";
let savedAt = 0; // when the last save worked, to say so for a moment
let nextId = 1;
const sections = []; // extra sections other modules add: fn(draft, state) -> html

/** What gets compared and sent: the draft without the page's own notes. */
export function clean(s) {
  return {
    destinations: s.destinations.map((d) => ({ name: String(d.name || "").trim(), path: String(d.path || "").trim(), enabled: d.enabled !== false })),
    folder: s.folder, file: s.file, day_starts_at: Number(s.day_starts_at),
    kind_folders: { ...s.kind_folders }, separate_raw: !!s.separate_raw,
    min_copies: Number(s.min_copies), separate_drives: !!s.separate_drives,
    auto_start: !!s.auto_start, auto_eject: !!s.auto_eject, ntfy_topic: String(s.ntfy_topic || "").trim(),
    share_auto: !!s.share_auto, share_folder: String(s.share_folder || "").trim(),
    google_client_id: String(s.google_client_id || "").trim(), google_client_secret: String(s.google_client_secret || "").trim(),
  };
}
const same = (a, b) => JSON.stringify(clean(a)) === JSON.stringify(clean(b));
export const isDirty = () => !!(draft && saved && !same(draft, saved));
export const getDraft = () => draft;
export function addSection(fn) {
  sections.push(fn);
}

function load(settings) {
  saved = structuredClone(settings);
  draft = structuredClone(settings);
  draft.destinations.forEach((d) => { d._id = nextId++; });
  problem = "";
}

export function enter(store) {
  if (store.state && (!draft || !isDirty())) load(store.state.settings);
}

let current = null;
/** Draw the page again from the draft (after any change). */
export function redraw() {
  if (current) render(current);
}

export function render(store) {
  current = store;
  const s = store.state;
  if (!draft) load(s.settings);
  // Saved somewhere else (another tab, or the config file was edited) while nothing is changed here.
  if (!isDirty() && !same(s.settings, saved)) load(s.settings);
  setHTML($("#page-settings"), `
    <header class="page-head"><div class="page-head-left"><h1>Settings</h1></div>
      ${s.settings.config_path ? `<span class="config-path" title="${esc(s.settings.config_path)}">${icon("text")}Saved in ${esc(s.settings.config_path)}</span>` : ""}</header>
    <div class="settings">
      ${drivesSection(s)}
      ${sections.map((fn) => fn(draft, s)).join("")}
      ${driveSection(s)}
      ${automationSection(s)}
      ${alertsSection(s)}
    </div>
    ${saveBar()}`);
  const nav = $('.nav a[data-page="settings"]');
  if (nav) nav.classList.toggle("dirty", isDirty());
}

// ----- backup drives ---------------------------------------------------------------------------
function liveInfo(s, d) {
  return s.destinations.find((x) => x.path.toLowerCase() === String(d.path).trim().toLowerCase()) || null;
}
const letter = (p) => (/^[a-z]:/i.test(p) ? p.slice(0, 2).toUpperCase() : "");

function driveWarnings(s) {
  // Same drive twice only counts once; the same folder twice is a mistake.
  const out = new Map();
  const seen = new Map();
  for (const d of draft.destinations) {
    const path = String(d.path).trim().toLowerCase().replace(/[\\/]+$/, "");
    if (!path || d.enabled === false) continue;
    const other = draft.destinations.find((x) => x !== d && x.enabled !== false && String(x.path).trim().toLowerCase().replace(/[\\/]+$/, "") === path);
    if (other) {
      out.set(d._id, `Same folder as ${other.name || "another drive"}`);
      continue;
    }
    const info = liveInfo(s, d);
    if (info && info.warning) out.set(d._id, info.warning);
    else if (draft.separate_drives && letter(d.path)) {
      const first = seen.get(letter(d.path));
      if (first) out.set(d._id, `Same drive as ${first}: only counts as one copy`);
      else seen.set(letter(d.path), d.name || letter(d.path));
    }
  }
  return out;
}

function driveCard(d, s, warning) {
  const info = liveInfo(s, d);
  const free = d._free ?? (info && info.free);
  const total = d._total ?? (info && info.total);
  const connected = d._free != null || (info && info.connected);
  const on = d.enabled !== false;
  const used = total ? (100 * (total - free)) / total : 0;
  let meta;
  if (!String(d.path).trim()) meta = `<span class="dc-hint">Choose a folder for this drive</span>`;
  else if (connected && total) meta = `<span class="num">${bytes(free)} free of ${bytes(total)}</span><i class="dc-meter"><i style="width:${used.toFixed(1)}%"></i></i>`;
  else if (info) meta = `<span class="dc-gone">${icon("alert")}Not connected right now</span>`;
  else meta = `<span class="dc-hint">Save to check this folder</span>`;
  return `<div class="drive-card ${on ? "" : "off"}" data-key="drive-${d._id}">
    <span class="dc-icon">${icon(/^\\\\/.test(d.path) ? "cloud" : "drive")}</span>
    <div class="dc-main">
      <input class="dc-name" value="${esc(d.name)}" data-input="drive-name" data-id="${d._id}" maxlength="40" placeholder="Drive name" aria-label="Drive name" spellcheck="false">
      <div class="dc-path-row">
        <input class="input mono dc-path" value="${esc(d.path)}" data-input="drive-path" data-id="${d._id}" placeholder="D:\\Photos" spellcheck="false" aria-label="Folder for ${esc(d.name)}">
        <button class="btn outline small dc-browse" data-action="browse-drive" data-id="${d._id}">${icon("folder")}Browse…</button>
      </div>
      <div class="dc-meta">${meta}</div>
      ${warning ? `<div class="dc-warn">${icon("alert")}${esc(warning)}</div>` : ""}
    </div>
    <div class="dc-side">
      <label class="switch" title="${on ? "Copies go to this drive" : "Turned off: no copies go here"}"><input type="checkbox" data-change="drive-on" data-id="${d._id}" ${on ? "checked" : ""} aria-label="Copy to ${esc(d.name)}"><span class="knob"></span></label>
      <button class="btn ghost small square" data-action="remove-drive" data-id="${d._id}" title="Remove ${esc(d.name)}" aria-label="Remove ${esc(d.name)}">${icon("trash")}</button>
    </div>
  </div>`;
}

function drivesSection(s) {
  const warnings = driveWarnings(s);
  const n = draft.min_copies;
  const on = draft.destinations.filter((d) => d.enabled !== false && String(d.path).trim()).length;
  const short = on < n ? `<p class="sec-warn">${icon("alert")}Each card needs ${n} copies but only ${on} ${on === 1 ? "drive is" : "drives are"} on, so cards won't be called safe to format.</p>` : "";
  return `<section class="panel set-section" aria-labelledby="h-drives">
    <div class="sec-head"><span class="sec-icon">${icon("drive")}</span><div>
      <h2 id="h-drives">Backup drives</h2><p>Where copies of your cards go. Use different drives, so one failing doesn't take your photos with it.</p></div></div>
    <div class="drive-list">${draft.destinations.map((d) => driveCard(d, s, warnings.get(d._id))).join("")}
      <button class="add-drive" data-action="add-drive">${icon("plus")}Add a backup drive</button></div>
    ${short}
    <div class="set-row"><div><b>Copies needed before it's safe to format</b><p>Every photo and video needs this many checked copies first.</p></div>
      <div class="stepper"><button class="btn small square outline" data-action="copies" data-step="-1" aria-label="Fewer copies" ${n <= 1 ? "disabled" : ""}>\u2212</button>
        <b class="num" aria-live="polite">${n}</b><button class="btn small square outline" data-action="copies" data-step="1" aria-label="More copies" ${n >= 5 ? "disabled" : ""}>+</button></div></div>
    ${toggleRow("separate_drives", "Only count copies on different drives", "Two folders on the same drive count as one copy, since one broken drive would lose both.", draft.separate_drives)}
  </section>`;
}

function toggleRow(key, title, text, on, kind = "setting") {
  return `<label class="set-row toggle"><div><b>${title}</b><p>${text}</p></div>
    <span class="switch"><input type="checkbox" data-change="${kind}" data-name="${key}" ${on ? "checked" : ""}><span class="knob"></span></span></label>`;
}

// ----- Google Drive ---------------------------------------------------------------------------------
function shareChoices() {
  const bits = [{ small: "smaller copies of photos", full: "full-size photos", none: "" }[draft.share_photos]];
  if (draft.share_videos) bits.push("clips");
  if (draft.share_raw) bits.push("RAW files");
  const list = bits.filter(Boolean);
  return list.length ? list.join(", ").replace(/, ([^,]*)$/, " and $1") : "nothing yet";
}

function driveSection(s) {
  const d = s.drive;
  let account;
  if (d.connected) {
    account = `<div class="set-row"><div><b>Connected${d.demo ? " (demo)" : ""}</b><p>${esc(d.email || "Your Google account")}</p></div>
      <button class="btn outline small" data-action="drive-disconnect">Disconnect</button></div>`;
  } else if (d.configured) {
    account = `<div class="set-row"><div><b>Not connected</b><p>Sign in with Google once. offload can only see the folders it makes, never the rest of your Drive.</p></div>
      <button class="btn primary small" data-action="drive-connect">${icon("cloud-up")}Connect Google Drive</button></div>`;
  } else {
    account = "";
  }
  const keyForm = d.demo ? "" : `<${d.configured ? "details" : "div"} class="set-row stack google-key" ${draft.google_client_id && !saved.google_client_id ? "open" : ""}>
      ${d.configured ? `<summary><b>Use your own Google sign-in key</b></summary>` : `<div><b>Add a Google sign-in key</b>
      <p>offload signs in to Google with a key from a free Google Cloud project. Making one takes about 5 minutes, once:
      <a href="https://github.com/enzocrnt/offload#google-drive" target="_blank" rel="noopener noreferrer">step-by-step guide</a>.</p></div>`}
      <div class="key-fields">
        <input class="input mono" value="${esc(draft.google_client_id)}" data-input="setting-text" data-name="google_client_id" placeholder="1234-abc.apps.googleusercontent.com" spellcheck="false" aria-label="Client ID">
        <input class="input mono" type="password" value="${esc(draft.google_client_secret || "")}" data-input="setting-text" data-name="google_client_secret"
          placeholder="${s.settings.google_secret_set ? "Client secret (saved)" : "Client secret"}" spellcheck="false" autocomplete="off" aria-label="Client secret">
      </div></${d.configured ? "details" : "div"}>`;
  return `<section class="panel set-section" id="driveSection" aria-labelledby="h-drive">
    <div class="sec-head"><span class="sec-icon">${icon("cloud-up")}</span><div><h2 id="h-drive">Google Drive</h2>
      <p>Share a shoot with a link: friends open it on their phone, no sign-in needed.</p></div></div>
    ${account}
    ${keyForm}
    <div class="set-row"><div><b>Folder in your Drive</b><p>Each shared shoot gets its own folder inside this one.</p></div>
      <input class="input share-folder" value="${esc(draft.share_folder)}" data-input="setting-text" data-name="share_folder" maxlength="80" spellcheck="false" aria-label="Folder in your Drive"></div>
    ${toggleRow("share_auto", "Upload after every backup", `Uploads ${shareChoices()} on its own, using your last choices. Off: a Share button shows after each backup instead.`, draft.share_auto)}
  </section>`;
}

onAction("drive-disconnect", async () => {
  const ok = await confirmBox({ title: "Disconnect Google Drive?", iconName: "cloud-up", ok: "Disconnect",
    body: "Shared folders and their links keep working. offload just stops uploading until you connect again." });
  if (!ok) return;
  await post("/api/drive/disconnect");
});

// ----- automation and alerts -----------------------------------------------------------------------
function automationSection(s) {
  return `<section class="panel set-section" aria-labelledby="h-auto">
    <div class="sec-head"><span class="sec-icon">${icon("zap")}</span><div><h2 id="h-auto">Automation</h2><p>What offload does on its own.</p></div></div>
    ${s.startup == null ? "" : toggleRow("startup", "Start with Windows", "Waits by the clock when you sign in, ready for a card. The window stays closed.", s.startup, "startup")}
    ${toggleRow("auto_start", "Start copying when a card is plugged in", "Otherwise, click Offload now on the dashboard.", draft.auto_start)}
    ${toggleRow("auto_eject", "Eject the card when it's safe to format", "Then it can be pulled out right away.", draft.auto_eject)}
    ${toggleRow("sound", "Play a chime when a card is done", current.state.desktop ? "Only in this app." : "Only in this browser.", pref("sound"), "pref")}
    ${toggleRow("confetti", "Celebrate with confetti", current.state.desktop ? "Only in this app." : "Only in this browser.", pref("confetti"), "pref")}
  </section>`;
}

function alertsSection(s) {
  const can = "Notification" in window;
  const perm = can ? Notification.permission : "unsupported";
  const desktop = s.desktop || perm === "granted" ? `<span class="chip ok">${icon("check")}On</span>`
    : perm === "denied" ? `<span class="chip warn">Blocked in this browser's site settings</span>`
    : perm === "default" ? `<button class="btn small outline" data-action="desktop-alerts">${icon("bell")}Turn on</button>` : `<span class="chip">Not available</span>`;
  return `<section class="panel set-section" aria-labelledby="h-alerts">
    <div class="sec-head"><span class="sec-icon">${icon("bell")}</span><div><h2 id="h-alerts">Alerts</h2><p>Know when a card is done without watching the screen.</p></div></div>
    <div class="set-row"><div><b>Desktop alerts</b><p>A notification when a card finishes while ${s.desktop ? "you're using something else" : "this tab is in the background"}.</p></div>${desktop}</div>
    <div class="set-row stack"><div><b>Phone alerts</b><p>Get a push notification with the free <a href="https://ntfy.sh" target="_blank" rel="noopener noreferrer">ntfy</a> app:
      subscribe to a topic name only you know, and enter the same name here.</p></div>
      <div class="ntfy"><input class="input mono" value="${esc(draft.ntfy_topic)}" data-input="setting-text" data-name="ntfy_topic" placeholder="my-camera-offload-7f3k" maxlength="64" spellcheck="false" aria-label="ntfy topic">
        <button class="btn outline" data-action="test-ntfy" ${draft.ntfy_topic.trim() ? "" : "disabled"}>${icon("phone")}Send a test</button></div>
      ${notice ? `<p class="set-note">${esc(notice)}</p>` : ""}</div>
  </section>`;
}

function saveBar() {
  const dirty = isDirty();
  const justSaved = !dirty && !problem && Date.now() - savedAt < 2200;
  const text = problem ? `${icon("alert")}${esc(problem)}`
    : justSaved ? `${icon("check")}Settings saved.`
    : `${icon("info")}You have changes that aren't saved yet.`;
  return `<div class="save-bar ${dirty || problem || justSaved ? "show" : ""} ${problem ? "bad" : ""} ${justSaved ? "ok" : ""}" role="region" aria-label="Save settings">
    <span class="sb-text" role="status">${text}</span>
    ${justSaved ? "" : `<button class="btn ghost" data-action="discard" ${dirty ? "" : "disabled"}>Discard</button>
    <button class="btn primary" data-action="save" ${dirty ? "" : "disabled"}>Save changes</button>`}</div>`;
}

// ----- changes ------------------------------------------------------------------------------------------
const byId = (id) => draft.destinations.find((d) => String(d._id) === String(id));

onInput("drive-name", (el) => { const d = byId(el.dataset.id); if (d) d.name = el.value; problem = ""; redraw(); });
onInput("drive-path", (el) => {
  const d = byId(el.dataset.id);
  if (!d) return;
  d.path = el.value;
  delete d._free;
  delete d._total;
  problem = "";
  redraw();
});
onInput("drive-on", (el) => { const d = byId(el.dataset.id); if (d) d.enabled = el.checked; redraw(); });
onInput("setting", (el) => { draft[el.dataset.name] = el.checked; redraw(); });
onInput("setting-text", (el) => { draft[el.dataset.name] = el.value; notice = ""; redraw(); });
// Windows keeps this one, so it changes right away instead of waiting for Save.
onInput("startup", async (el) => {
  const res = await post("/api/startup", { on: el.checked });
  if (!res.ok) toast(res.error || "Couldn't change that.", "error");
  await refresh();
  el.checked = !!current.state.startup; // show what Windows really has, also after an error
});
onInput("pref", (el) => { setPref(el.dataset.name, el.checked); redraw(); });

/** Add a drive to the draft (used by "Add a backup drive" and the folder picker). */
export function addDrive(path = "", info = {}) {
  const taken = new Set(draft.destinations.map((d) => String(d.name).toLowerCase()));
  let name = info.name || (draft.destinations.length === 0 ? "Photos" : draft.destinations.length === 1 ? "Backup" : `Drive ${draft.destinations.length + 1}`);
  for (let i = 2; taken.has(name.toLowerCase()); i++) name = `${info.name || "Drive"} ${i}`;
  const on = draft.destinations.filter((x) => x.enabled !== false && String(x.path).trim()).length;
  if (path && on > 0 && Number(draft.min_copies) >= on) draft.min_copies = Math.min(5, on + 1);
  const d = { name, path, enabled: true, _id: nextId++ };
  if (info.free != null) Object.assign(d, { _free: info.free, _total: info.total });
  draft.destinations.push(d);
  return d;
}

/** The folders other drives already use, so the picker can say so. */
const usedBy = (except) => draft.destinations.filter((d) => d !== except && String(d.path).trim()).map((d) => ({ name: d.name, path: d.path }));

onAction("add-drive", async () => {
  const pick = await pickFolder({ title: "Add a backup drive", used: usedBy(null) });
  if (!pick) return;
  addDrive(pick.path, pick);
  redraw();
});
onAction("browse-drive", async (el) => {
  const d = byId(el.dataset.id);
  if (!d) return;
  const pick = await pickFolder({ title: `Choose a folder for ${d.name || "this drive"}`, start: d.path, used: usedBy(d) });
  if (!pick) return;
  Object.assign(d, { path: pick.path, _free: pick.free, _total: pick.total });
  problem = "";
  redraw();
});
onAction("remove-drive", async (el) => {
  const d = byId(el.dataset.id);
  if (!d) return;
  const ok = !String(d.path).trim() || await confirmBox({
    title: `Remove ${d.name || "this drive"}?`, iconName: "trash", tone: "danger", ok: "Remove", cancel: "Keep it",
    body: `offload stops copying to <b>${esc(d.path)}</b>. Photos already there stay where they are.`,
  });
  if (!ok) return;
  draft.destinations = draft.destinations.filter((x) => x !== d);
  const on = draft.destinations.filter((x) => x.enabled !== false && String(x.path).trim()).length;
  draft.min_copies = Math.max(1, Math.min(Number(draft.min_copies), on));
  redraw();
});
onAction("copies", (el) => {
  draft.min_copies = Math.max(1, Math.min(5, Number(draft.min_copies) + Number(el.dataset.step)));
  redraw();
});
onAction("discard", () => {
  load(saved);
  redraw();
});
onAction("save", async () => {
  const res = await post("/api/settings", clean(draft));
  if (!res.ok) {
    problem = res.error || "Couldn't save the settings.";
    redraw();
    return;
  }
  load(res.settings);
  savedAt = Date.now();
  setTimeout(redraw, 2300); // then the bar slides away
  await refresh();
});
onAction("desktop-alerts", async () => {
  await Notification.requestPermission();
  redraw();
});
onAction("test-ntfy", async () => {
  notice = "Sending\u2026";
  redraw();
  const res = await post("/api/notify-test", { topic: draft.ntfy_topic.trim() });
  notice = res.ok ? "Sent. Check your phone." : res.error || "Couldn't send it.";
  redraw();
});

window.addEventListener("beforeunload", (e) => {
  if (isDirty()) e.preventDefault();
});

