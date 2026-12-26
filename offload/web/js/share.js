// Sharing a shoot to Google Drive: the button, the "what to share" pop-up, upload progress,
// and the link (copy it, show it as a QR code, open it in Drive).
import { $, bytes, esc, icon, onAction, plural, post, rate, setHTML, timeLeft } from "./util.js";
import { onRender, refresh, store } from "./shell.js";

const ACTIVE = ["queued", "uploading", "waiting", "paused"];
let dlg = null;
let view = null; // what the pop-up shows: {job, preview, name, photos, videos, raw, problem, busy, connecting}
const copied = new Map(); // share id -> when "Copied" was shown

/** The newest share of an offload, if it hasn't been stopped. */
export function shareFor(s, jobId) {
  const sh = (s.shares || []).find((x) => x.job === jobId);
  return sh && sh.state !== "cancelled" ? sh : null;
}

const busyIcon = (sh) => (sh.state === "paused" ? "pause" : sh.state === "waiting" ? "alert" : "cloud-up");

/** The share button, or the upload's progress, or the finished link. For the actions row. */
export function shareBlock(s, jobId) {
  const sh = shareFor(s, jobId);
  if (!sh) {
    return { button: `<button class="btn outline" data-action="share-open" data-job="${esc(jobId)}">${icon("cloud-up")}Share to Google Drive</button>`, card: "" };
  }
  return { button: "", card: shareCard(s, sh) };
}

function shareCard(s, sh) {
  const counts = `${sh.files_done} of ${plural(sh.files_total, "file")}`;
  if (sh.state === "done") {
    const recent = copied.has(sh.id) && Date.now() - copied.get(sh.id) < 2000;
    return `<div class="share-card done">
      <div class="share-head">${icon("check")}<b>Shared to Google Drive</b></div>
      <p class="share-sub">${plural(sh.files_done, "file")} in \u201c${esc(sh.name)}\u201d \u00b7 anyone with the link can view${
        sh.skipped ? ` \u00b7 ${plural(sh.skipped, "missing file")} left out` : ""}</p>
      <div class="share-link">
        <span class="mono" title="${esc(sh.link)}">${esc(sh.link.replace(/^https:\/\//, ""))}</span>
        <button class="btn primary small" data-action="share-copy" data-id="${esc(sh.id)}">${icon(recent ? "check" : "copy")}${recent ? "Copied" : "Copy link"}</button>
      </div>
      <div class="share-more">
        <button class="btn ghost small" data-action="share-qr" data-id="${esc(sh.id)}">${icon("qr")}QR code</button>
        <button class="btn ghost small" data-action="share-open-drive" data-id="${esc(sh.id)}">${icon("open")}Open in Drive</button>
        ${s.settings.ntfy_topic ? `<span class="share-note">${icon("phone")}Link sent to your phone</span>` : ""}
      </div>
      ${sh.demo ? `<p class="share-note">${icon("info")}Demo: nothing went to Google. The files are in the demo folder.</p>` : ""}
    </div>`;
  }
  if (sh.state === "failed") {
    return `<div class="share-card bad">
      <div class="share-head">${icon("alert")}<b>Upload stopped</b><span class="share-count num">${counts}</span></div>
      <p class="share-sub">${esc(sh.message)}</p>
      <div class="share-more">
        <button class="btn outline small" data-action="share-resume" data-id="${esc(sh.id)}">${icon("refresh")}Try again</button>
        <button class="btn ghost small" data-action="share-cancel" data-id="${esc(sh.id)}">Stop</button>
      </div></div>`;
  }
  // queued, uploading, waiting or paused
  const p = sh.state === "queued" && !sh.bytes_done ? 0 : sh.percent;
  const title = { queued: "Waiting to upload", uploading: "Uploading to Google Drive", waiting: "Upload waiting", paused: "Upload paused" }[sh.state];
  const bits = [`<span class="num">${bytes(sh.bytes_done)} of ${bytes(sh.bytes_total)}</span>`];
  if (sh.state === "uploading" && sh.speed) bits.push(`<span class="num">${rate(sh.speed)}</span>`);
  if (sh.state === "uploading" && sh.eta != null) bits.push(timeLeft(sh.eta));
  const connect = sh.waiting === "google" && !s.drive.connected
    ? `<button class="btn primary small" data-action="drive-connect">${icon("cloud-up")}Connect Google Drive</button>` : "";
  return `<div class="share-card ${sh.state}">
    <div class="share-head">${icon(busyIcon(sh))}<b>${title}</b><span class="share-count num">${counts}</span></div>
    <div class="share-bar ${sh.state}"><i style="width:${p}%"></i></div>
    <p class="share-sub">${sh.state === "waiting" || sh.state === "paused" ? esc(sh.message) : bits.join(" \u00b7 ")}</p>
    <div class="share-more">
      ${connect}
      ${sh.state === "paused"
        ? `<button class="btn outline small" data-action="share-resume" data-id="${esc(sh.id)}">${icon("play-solid")}Resume</button>`
        : `<button class="btn outline small" data-action="share-pause" data-id="${esc(sh.id)}">${icon("pause")}Pause</button>`}
      <button class="btn ghost small" data-action="share-cancel" data-id="${esc(sh.id)}">Stop</button>
      ${sh.link ? `<button class="btn ghost small" data-action="share-copy" data-id="${esc(sh.id)}" title="Friends see each photo as it arrives">${icon("copy")}Copy link</button>` : ""}
    </div>
    ${sh.state === "uploading" || sh.state === "queued" ? `<p class="share-note">${icon("info")}You can eject the card: uploads read from your backup.</p>` : ""}
  </div>`;
}

/** A small button for a row in Recent offloads: share, progress, or copy the link. */
export function shareRowButton(s, r) {
  if (!r.open_path || !["done", "partial"].includes(r.state) || !r.files_total) return "";
  const sh = shareFor(s, r.id);
  if (!sh) {
    return `<button class="btn ghost small square" data-action="share-open" data-job="${esc(r.id)}" title="Share to Google Drive" aria-label="Share to Google Drive">${icon("cloud-up")}</button>`;
  }
  if (sh.state === "done") {
    return `<button class="btn ghost small square shared" data-action="share-copy" data-id="${esc(sh.id)}" title="Copy the Google Drive link" aria-label="Copy the Google Drive link">${icon("link")}</button>`;
  }
  return `<span class="chip share-chip ${sh.state}" title="${esc(sh.message || "Uploading to Google Drive")}">${icon(busyIcon(sh))}<span class="num">${Math.floor(sh.percent)}%</span></span>`;
}

// ----- the "what to share" pop-up ------------------------------------------------------
function ensureDialog() {
  if (dlg) return dlg;
  dlg = document.createElement("dialog");
  dlg.className = "share-dialog";
  dlg.addEventListener("close", () => { view = null; });
  document.body.appendChild(dlg);
  return dlg;
}

function sizeOf(v) {
  const k = v.preview.kinds;
  let n = 0;
  let files = 0;
  if (v.photos !== "none") { n += v.photos === "small" ? k.photo.small_bytes : k.photo.bytes; files += k.photo.count; }
  if (v.videos) { n += k.video.bytes; files += k.video.count; }
  if (v.raw) { n += k.raw.bytes; files += k.raw.count; }
  return { bytes: n, files };
}

function aboutTime(n, speed) {
  if (!speed || !n) return "";
  const s = n / speed;
  if (s < 60) return "under a minute";
  if (s < 3600) return `about ${Math.round(s / 60)} min`;
  return `about ${(s / 3600).toFixed(1)} h`;
}

function drawDialog() {
  const v = view;
  const p = v.preview;
  if (!p.connected) {
    const configured = store.state && store.state.drive.configured;
    setHTML(dlg, `<div class="dlg share">
      <div class="dlg-icon primary">${icon("cloud-up")}</div>
      <h2>Connect Google Drive</h2>
      <p class="dlg-body">${configured
        ? "Sign in with Google once. offload can only see the folders it makes, never the rest of your Drive."
        : "offload needs a Google sign-in key first. Settings shows how to add one: it takes about 5 minutes, once."}</p>
      ${v.problem ? `<p class="setup-problem">${icon("alert")}${esc(v.problem)}</p>` : ""}
      ${v.connecting ? `<p class="setup-hint"><span class="spinner"></span>Finish signing in on the Google page. This updates by itself.</p>` : ""}
      <div class="dlg-buttons">
        <button type="button" class="btn ghost" data-action="share-close">Cancel</button>
        ${configured ? `<button type="button" class="btn primary" data-action="drive-connect">${v.connecting ? "Open Google again" : "Connect Google Drive"}</button>`
          : `<button type="button" class="btn primary" data-action="share-settings">Open Settings</button>`}
      </div></div>`);
    return;
  }
  if (!p.folder) {
    setHTML(dlg, `<div class="dlg share">
      <div class="dlg-icon danger">${icon("drive")}</div>
      <h2>Plug in your backup drive</h2>
      <p class="dlg-body">The photos from this shoot are on ${esc(p.missing.join(" or "))}. Plug it in to share them.</p>
      <div class="dlg-buttons">
        <button type="button" class="btn ghost" data-action="share-close">Cancel</button>
        <button type="button" class="btn primary" data-action="share-recheck">${icon("refresh")}Check again</button>
      </div></div>`);
    return;
  }
  const k = p.kinds;
  const total = sizeOf(v);
  const time = aboutTime(total.bytes, p.speed);
  const option = (value, title, sub, size, disabled = false) => `<label class="share-opt${disabled ? " off" : ""}">
    <input type="radio" name="sharePhotos" value="${value}" ${v.photos === value ? "checked" : ""} ${disabled ? "disabled" : ""}>
    <span class="share-opt-text"><b>${title}</b><small>${sub}</small></span><span class="share-opt-size num">${size}</span></label>`;
  const check = (name, on, title, sub, size, count) => count ? `<label class="share-opt">
    <input type="checkbox" data-share-check="${name}" ${on ? "checked" : ""}>
    <span class="share-opt-text"><b>${title}</b><small>${sub}</small></span><span class="share-opt-size num">${size}</span></label>` : "";
  setHTML(dlg, `<div class="dlg share">
    <h2>${icon("cloud-up")}Share to Google Drive</h2>
    <p class="dlg-body">Uploads to a new folder that anyone with the link can view${p.email ? `, in ${esc(p.email)}'s Drive` : ""}.</p>
    <label class="share-field"><span>Folder name</span>
      <input class="input" id="shareName" value="${esc(v.name)}" maxlength="120" spellcheck="false" data-enter="share-start"></label>
    ${k.photo.count ? `<fieldset class="share-group"><legend>${plural(k.photo.count, "photo")}</legend>
      ${option("small", "Smaller copies", p.small ? "2048 px, sharp on phones, no location. Recommended." : "Needs Pillow: pip install Pillow", `~${bytes(k.photo.small_bytes)}`, !p.small)}
      ${option("full", "Full size", "The JPGs exactly as the camera made them", bytes(k.photo.bytes))}
      ${option("none", "Don't share photos", "", "")}
    </fieldset>` : ""}
    ${check("videos", v.videos, plural(k.video.count, "clip"), "Videos are big: they take a while to upload", bytes(k.video.bytes), k.video.count)}
    ${check("raw", v.raw, plural(k.raw.count, "RAW file"), "For editing. Phones can't open them", bytes(k.raw.bytes), k.raw.count)}
    ${v.problem ? `<p class="setup-problem">${icon("alert")}${esc(v.problem)}</p>` : ""}
    <div class="dlg-buttons share-buttons">
      <span class="share-estimate">${total.files ? `${plural(total.files, "file")}${time ? ` \u00b7 ${time} on your connection` : ""}` : "Pick something to share"}</span>
      <button type="button" class="btn ghost" data-action="share-close">Cancel</button>
      <button type="button" class="btn primary" data-action="share-start" ${!total.files || v.busy ? "disabled" : ""}>
        ${v.busy ? "Starting\u2026" : `${icon("cloud-up")}Upload ${bytes(total.bytes)}`}</button>
    </div></div>`);
}

dialogEvents();
function dialogEvents() {
  document.addEventListener("change", (e) => {
    if (!view || !dlg || !dlg.contains(e.target)) return;
    if (e.target.name === "sharePhotos") view.photos = e.target.value;
    else if (e.target.dataset.shareCheck) view[e.target.dataset.shareCheck] = e.target.checked;
    else return;
    view.problem = "";
    drawDialog();
  });
  document.addEventListener("input", (e) => {
    if (view && e.target.id === "shareName") view.name = e.target.value;
  });
}

async function loadPreview(job) {
  const res = await fetch(`/api/share/preview?job=${encodeURIComponent(job)}`, { cache: "no-store" });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "Couldn't look at that shoot.");
  return data;
}

export async function openShare(job) {
  ensureDialog();
  let preview;
  try {
    preview = await loadPreview(job);
  } catch (e) {
    view = null;
    setHTML(dlg, `<div class="dlg share"><div class="dlg-icon danger">${icon("alert")}</div><h2>Can't share this shoot</h2>
      <p class="dlg-body">${esc(e.message)}</p>
      <div class="dlg-buttons"><button type="button" class="btn primary" data-action="share-close">OK</button></div></div>`);
    if (!dlg.open) dlg.showModal();
    return;
  }
  view = { job, preview, name: preview.name, photos: preview.photos, videos: preview.videos, raw: preview.raw, problem: "", busy: false };
  if (!preview.kinds.photo.count && view.photos !== "none") view.photos = "none";
  if (!preview.kinds.photo.count && !view.videos && !view.raw) view.videos = preview.kinds.video.count > 0;
  drawDialog();
  if (!dlg.open) dlg.showModal();
  $("#shareName")?.focus();
}

onAction("share-open", (el) => openShare(el.dataset.job));
onAction("share-close", () => dlg && dlg.close());
onAction("share-settings", () => {
  dlg.close();
  location.hash = "#/settings";
  setTimeout(() => document.getElementById("driveSection")?.scrollIntoView({ block: "start" }), 150);
});
onAction("share-recheck", () => view && openShare(view.job));
onAction("share-start", async () => {
  if (!view || view.busy) return;
  view.name = ($("#shareName")?.value || view.name).trim();
  view.busy = true;
  drawDialog();
  const res = await post("/api/share", { job: view.job, name: view.name, photos: view.photos, videos: view.videos, raw: view.raw });
  if (!view) return;
  view.busy = false;
  if (!res.ok) {
    view.problem = res.error || "Couldn't start the upload.";
    drawDialog();
    return;
  }
  dlg.close();
  refresh();
});

onAction("drive-connect", async () => {
  const res = await post("/api/drive/connect");
  if (!res.ok) {
    if (view) { view.problem = res.error || "Couldn't start signing in."; drawDialog(); }
    return;
  }
  window.open(res.url, "_blank");
  if (view) { view.connecting = true; view.problem = ""; drawDialog(); }
});

// While the pop-up waits for the Google sign-in, carry on as soon as it's done.
let wasConnected = null;
onRender((st) => {
  const s = st.state;
  if (!s) return;
  const now = s.drive.connected;
  if (wasConnected === false && now && view && view.preview && dlg && dlg.open) openShare(view.job);
  wasConnected = now;
});

// ----- the link ------------------------------------------------------------------------
const findShare = (id) => store.state && (store.state.shares || []).find((x) => x.id === id);

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const t = document.createElement("textarea");
    t.value = text;
    document.body.appendChild(t);
    t.select();
    const ok = document.execCommand("copy");
    t.remove();
    return ok;
  }
}

onAction("share-copy", async (el) => {
  const sh = findShare(el.dataset.id);
  if (!sh || !sh.link) return;
  if (await copyText(sh.link)) {
    copied.set(sh.id, Date.now());
    refresh();
    setTimeout(refresh, 2100);
  }
});

onAction("share-open-drive", async (el) => {
  const sh = findShare(el.dataset.id);
  if (!sh) return;
  if (sh.demo) await post("/api/open", { share: sh.id });
  else window.open(sh.link, "_blank", "noopener");
});

onAction("share-qr", (el) => {
  const sh = findShare(el.dataset.id);
  if (!sh || !sh.link) return;
  ensureDialog();
  view = null;
  setHTML(dlg, `<div class="dlg share qr">
    <h2>${esc(sh.name)}</h2>
    <p class="dlg-body">Friends scan this with their phone camera to open the photos.</p>
    <img class="qr-code" alt="QR code for the Google Drive link" src="/api/qr?text=${encodeURIComponent(sh.link)}">
    <div class="dlg-buttons"><button type="button" class="btn primary" data-action="share-close">Done</button></div></div>`);
  if (!dlg.open) dlg.showModal();
});

for (const act of ["pause", "resume", "cancel"]) {
  onAction(`share-${act}`, async (el) => {
    await post(`/api/share/${act}`, { id: el.dataset.id });
  });
}
