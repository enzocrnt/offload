"use strict";

const $ = (sel, el = document) => el.querySelector(sel);
const ACTIVE = ["queued", "scanning", "copying"];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let state = null;
let firstLoad = true;
const lastJobState = new Map();

// ----- formatting ------------------------------------------------------------------
function bytes(n) {
  if (n == null) return "–";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return (i < 2 ? Math.round(n) : n.toFixed(n >= 100 ? 0 : 1)) + " " + units[i];
}
function duration(s) {
  if (s == null || !isFinite(s)) return "";
  if (s < 10) return "a few seconds left";
  if (s < 60) return `${Math.round(s / 5) * 5} s left`;
  if (s < 3600) return `${Math.ceil(s / 60)} min left`;
  return `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min left`;
}
function took(j) {
  if (!j.started || !j.finished) return "";
  const s = j.finished - j.started;
  return s < 60 ? `${Math.max(1, Math.round(s))} s` : `${Math.round(s / 60)} min`;
}
// Keep the end of long paths, where the folder names are: "D:\…\Drive A\Photos".
function shortPath(p, max = 34) {
  if (p.length <= max) return p;
  const sep = p.includes("\\") ? "\\" : "/";
  const parts = p.split(sep);
  let tail = parts.pop();
  while (parts.length > 1 && (parts[parts.length - 1] + sep + tail).length < max - 6) tail = parts.pop() + sep + tail;
  return `${parts[0]}${sep}\u2026${sep}${tail}`;
}
const plural = (n, word) => `${Number(n).toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
const clock = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

// Update the page in place instead of replacing it, so buttons under the mouse,
// focused inputs and open <details> survive the refresh that happens every few hundred ms.
function setHTML(el, html) {
  if (el.__html === html) return;
  el.__html = html;
  const t = document.createElement("template");
  t.innerHTML = html;
  patch(el, t.content);
}
function patch(a, b) {
  const old = [...a.childNodes];
  const next = [...b.childNodes];
  next.forEach((y, i) => {
    const x = old[i];
    if (!x) return a.appendChild(y);
    if (x.nodeType !== y.nodeType || x.nodeName !== y.nodeName) return a.replaceChild(y, x);
    if (x.nodeType !== 1) {
      if (x.nodeValue !== y.nodeValue) x.nodeValue = y.nodeValue;
      return;
    }
    for (const at of [...x.attributes]) {
      if (!y.hasAttribute(at.name) && !(at.name === "open" && x.tagName === "DETAILS")) x.removeAttribute(at.name);
    }
    for (const at of [...y.attributes]) {
      if (x.getAttribute(at.name) !== at.value) x.setAttribute(at.name, at.value);
    }
    patch(x, y);
  });
  for (let i = old.length - 1; i >= next.length; i--) a.removeChild(old[i]);
}

async function post(url, body = {}) {
  try {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok && !data.error) data.error = `Request failed (${r.status})`;
    return data;
  } catch {
    return { ok: false, error: "offload isn't running. Start it again from the terminal." };
  }
}

// ----- data loop -----------------------------------------------------------------------
async function refresh() {
  try {
    const r = await fetch("/api/state", { cache: "no-store" });
    state = await r.json();
    $("#conn").hidden = true;
    render();
  } catch {
    $("#conn").hidden = false;
  }
}
async function loop() {
  await refresh();
  const busy = state && (state.jobs.some((j) => ACTIVE.includes(j.state)) || state.cards.some((c) => c.checking));
  setTimeout(loop, busy ? 400 : 1000);
}

// ----- rendering --------------------------------------------------------------------------
function render() {
  renderDemo();
  renderDrives();
  renderCards();
  renderHistory();
  watchForAlerts();
  const copying = state.jobs.find((j) => j.state === "copying");
  document.title = copying ? `${Math.floor(copying.percent)}% · offload` : "offload";
  $("#alertsBtn").hidden = !("Notification" in window) || Notification.permission !== "default";
}

function renderDemo() {
  const el = $("#demo");
  const d = state.demo;
  el.hidden = !d;
  if (!d) return;
  setHTML(el, `
    <strong>Demo mode</strong>
    <span>A fake SD card, so you can try offload without a card reader.</span>
    ${d.inserted
      ? `<button class="ghost small" data-demo="shoot">Shoot 3 more photos</button>
         <button class="ghost small" data-demo="eject">Eject card</button>`
      : `<button class="primary small" data-demo="insert">Plug in the demo card</button>`}
    <button class="ghost small" data-demo="reset">Reset demo</button>`);
}

function renderDrives() {
  const el = $("#drives");
  const ds = state.destinations;
  if (!ds.length) {
    setHTML(el, `<div class="setup"><div><b>Choose your backup drives</b>
      <p class="hint">Pick where copies go, for example D:\\Photos and E:\\Backup.</p></div>
      <button class="primary" data-open-settings>Set up</button></div>`);
    return;
  }
  setHTML(el, ds.map((d, i) => {
    const used = d.total ? Math.round(100 * (1 - d.free / d.total)) : 0;
    return `<button class="drive" data-open-dest="${i}" title="Open ${esc(d.path)}">
      <div class="drive-head"><span class="dot ${d.connected ? "" : "off"}"></span>${esc(d.name)}</div>
      <div class="drive-path">${esc(shortPath(d.path))}</div>
      ${d.connected
        ? `<div class="meter"><i style="width:${used}%"></i></div><div class="drive-foot num">${bytes(d.free)} free of ${bytes(d.total)}</div>`
        : `<div class="drive-foot">Not connected</div>`}
      ${d.warning ? `<div class="drive-warn">${esc(d.warning)}</div>` : ""}
    </button>`;
  }).join(""));
}

function renderCards() {
  const el = $("#cards");
  if (!state.cards.length) {
    let hint = "offload copies it to your backup drives, checks every file, and tells you when it's safe to format.";
    if (!state.destinations.length) hint = "First choose your backup drives above. Then plug in a card.";
    else if (state.demo && !state.demo.inserted) hint = "Click \u201cPlug in the demo card\u201d above to watch it work.";
    setHTML(el, `<div class="empty"><div class="sd-big"></div><h1>Plug in an SD card</h1><p>${hint}</p></div>`);
    return;
  }
  setHTML(el, state.cards.map(tile).join(""));
}

function tile(c) {
  const j = c.job;
  const st = c.status;
  const active = j && ACTIVE.includes(j.state);
  const where = c.simulated ? "Demo card" : c.root.replace(/\\$/, "");
  const camera = j && j.cameras && j.cameras.length ? j.cameras.map((n) => n.replace(/-/g, " ")).join(", ") : "";
  const size = c.total && !c.simulated ? `${bytes(c.total)} card` : "";
  const meta = [where, camera, size].filter(Boolean).join(" · ");
  let cls = "", body = "";

  if (!c.present && !active) {
    cls = "gone";
    body = `<p class="headline">Card removed</p>`;
  } else if (active && j.state === "copying") {
    cls = "busy";
    const right = [j.speed ? `${bytes(j.speed)}/s` : "", duration(j.eta)].filter(Boolean).join(" · ");
    body = `
      <p class="headline num">Copying and checking · ${Math.floor(j.percent)}%</p>
      <div class="bar"><i style="width:${j.percent}%"></i></div>
      <div class="progress-line num">
        <span>${j.files_done} of ${plural(j.files_total, "file")}${j.files_already ? ` <span class="right">(${j.files_already} already safe)</span>` : ""}</span>
        <span class="right">${right}</span>
      </div>
      <div class="current">${esc(j.current)}</div>
      <div class="tile-actions"><button class="ghost small" data-cancel="${esc(j.id)}">Stop</button></div>`;
  } else if (active) {
    cls = "busy";
    const progress = j.state === "scanning" && j.scan_total ? ` · ${j.scan_done} of ${j.scan_total}` : "";
    body = `
      <p class="headline num">${j.state === "queued" ? "Waiting for another card to finish" : "Reading the card" + progress}</p>
      <div class="bar indeterminate"><i></i></div>
      <p class="sub">Finding photos and videos and when they were taken.</p>`;
  } else if (!st) {
    cls = "busy";
    body = `<p class="headline">Checking what's already backed up</p><div class="bar indeterminate"><i></i></div>`;
  } else if (st.empty) {
    body = `<p class="headline">Nothing to copy</p><p class="sub">There are no photos or videos on this card.</p>`;
  } else if (st.safe) {
    cls = "safe";
    const tookText = j && j.state === "done" && j.files_total ? ` Copied in ${took(j)}.` : "";
    body = `
      <p class="headline"><span class="check">\u2713</span>Safe to format</p>
      <p class="sub"><b>${plural(st.total, "file")}</b> (${bytes(st.bytes)}) have ${st.min_copies} checked ${st.min_copies === 1 ? "copy" : "copies"} each.${tookText}</p>
      ${facts(st, j)}
      <div class="tile-actions">
        ${j && j.open_path ? `<button class="primary small" data-open-job="${esc(j.id)}">Open folder</button>` : ""}
        <button class="ghost small" data-check="${esc(c.id)}">Check again</button>
      </div>`;
  } else {
    const failed = j && j.state === "failed";
    cls = failed ? "bad" : "warn";
    let headline = st.backed_up ? `${plural(st.missing_count, "new file")} to copy` : "Not backed up yet";
    if (failed) headline = "Offload failed";
    else if (j && j.state === "cancelled") headline = "Stopped";
    else if (j && j.state === "partial") headline = "Not safe to format yet";
    const message = j && !active && j.state !== "done" ? esc(j.message)
      : `${plural(st.missing_count, "file")} (${bytes(st.missing_bytes)}) still need ${st.min_copies} checked copies.`;
    const canGo = state.destinations.length > 0;
    body = `
      <p class="headline">${headline}</p>
      <p class="sub">${message}</p>
      ${facts(st, j)}
      <div class="tile-actions">
        <input data-shoot="${esc(c.id)}" placeholder="Shoot name (optional)" aria-label="Shoot name" maxlength="60">
        <button class="primary small" data-offload="${esc(c.id)}" ${canGo ? "" : "disabled"}>Offload now</button>
        <button class="ghost small" data-check="${esc(c.id)}">Check again</button>
      </div>`;
  }

  const errors = j && j.error_count && !active
    ? `<details class="errors"><summary>${plural(j.error_count, "problem")}</summary><ul>${j.errors.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></details>`
    : "";
  return `<article class="tile ${cls}">
    <div class="sd" aria-hidden="true"></div>
    <div>
      <div class="tile-head"><span class="tile-title">${esc(c.label)}</span><span class="tile-meta">${esc(meta)}</span></div>
      ${body}${errors}
    </div>
  </article>`;
}

function facts(st, j) {
  const chips = [];
  if (j && !ACTIVE.includes(j.state)) {
    for (const d of j.dests) {
      if (!d.ok) chips.push(`<span class="chip warn">${esc(d.name)}: ${esc(d.error)}</span>`);
      else if (d.copied) chips.push(`<span class="chip ok">${esc(d.name)}: ${plural(d.copied, "file")} copied</span>`);
    }
  }
  if (st.skipped_count) chips.push(`<span class="chip" title="${esc(st.skipped.join("\n"))}">${plural(st.skipped_count, "camera system file")} skipped</span>`);
  return chips.length ? `<div class="facts">${chips.join("")}</div>` : "";
}

function renderHistory() {
  const done = state.jobs.filter((j) => !ACTIVE.includes(j.state) && j.finished);
  $("#historyWrap").hidden = !done.length;
  const label = { done: ["ok", "Safe to format"], partial: ["warn", "Not safe yet"], failed: ["bad", "Failed"], cancelled: ["", "Stopped"] };
  setHTML($("#history"), done.map((j) => {
    const [cls, text] = label[j.state] || ["", j.state];
    const what = j.files_total
      ? `${plural(j.files_done - j.files_failed, "file")} copied${j.files_already ? `, ${j.files_already} already safe` : ""}`
      : j.state === "done" ? "already backed up" : esc(j.message);
    return `<li>
      <span class="when num">${clock(j.finished)}</span>
      <span class="what">${esc(j.card_label)} <span>· ${what}</span></span>
      <span class="chip ${cls}">${text}</span>
      ${j.open_path ? `<button class="link small open" data-open-job="${esc(j.id)}">Open</button>` : "<span></span>"}
    </li>`;
  }).join(""));
}

function watchForAlerts() {
  for (const j of state.jobs) {
    const before = lastJobState.get(j.id);
    if (!firstLoad && before && ACTIVE.includes(before) && !ACTIVE.includes(j.state)) alertDone(j);
    lastJobState.set(j.id, j.state);
  }
  firstLoad = false;
}

function alertDone(j) {
  if (!("Notification" in window) || Notification.permission !== "granted") return;
  const title = j.state === "done" ? `${j.card_label}: safe to format` : j.state === "partial"
    ? `${j.card_label}: not safe to format yet` : `${j.card_label}: offload ${j.state === "failed" ? "failed" : "stopped"}`;
  new Notification(title, { body: j.message });
}

// ----- actions ----------------------------------------------------------------------------
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  const d = b.dataset;
  const label = b.textContent;
  if ("removeDest" in d) {
    b.closest(".dest-row").remove();
    return;
  }
  if (!(await act(b, d))) return;
  if (b.isConnected) { // the button may not be re-drawn, so put it back the way it was
    b.disabled = false;
    b.textContent = label;
  }
  refresh();
});

async function act(b, d) {
  if (d.demo) {
    b.disabled = true;
    if (d.demo === "insert") b.textContent = "Plugging in\u2026";
    await post(`/api/demo/${d.demo}`);
  } else if (d.offload) {
    const input = document.querySelector(`input[data-shoot="${CSS.escape(d.offload)}"]`);
    b.disabled = true;
    const res = await post("/api/offload", { card_id: d.offload, shoot: input ? input.value : "" });
    if (!res.ok) b.disabled = false;
  } else if (d.cancel) {
    b.disabled = true;
    await post("/api/cancel", { job_id: d.cancel });
  } else if (d.check) {
    b.disabled = true;
    await post("/api/check", { card_id: d.check });
  } else if (d.openJob) {
    await post("/api/open", { job_id: d.openJob });
  } else if (d.openDest !== undefined) {
    await post("/api/open", { dest: Number(d.openDest) });
  } else if ("openSettings" in d) {
    openSettings();
  } else {
    return false;
  }
  return true;
}

$("#settingsBtn").addEventListener("click", openSettings);
$("#alertsBtn").addEventListener("click", () => Notification.requestPermission().then(render));

// ----- settings ---------------------------------------------------------------------------
const form = $("#settingsForm");

function destRow(d) {
  return `<div class="dest-row">
    <input data-k="name" value="${esc(d.name)}" placeholder="Name" aria-label="Drive name">
    <input data-k="path" value="${esc(d.path)}" placeholder="D:\\Photos" spellcheck="false" aria-label="Folder">
    <button type="button" class="ghost small" data-remove-dest>Remove</button>
  </div>`;
}

function openSettings() {
  if (!state) return;
  const s = state.settings;
  const rows = s.destinations.length ? s.destinations : [{ name: "Photos", path: "" }, { name: "Backup", path: "" }];
  $("#destRows").innerHTML = rows.map(destRow).join("");
  form.auto_start.checked = s.auto_start;
  form.min_copies.value = s.min_copies;
  form.folder.value = s.folder;
  form.file.value = s.file;
  form.day_starts_at.value = s.day_starts_at;
  form.ntfy_topic.value = s.ntfy_topic;
  $("#configPath").textContent = s.config_path ? `Saved in ${s.config_path}` : "";
  $("#settingsError").textContent = "";
  $("#notifyResult").textContent = "";
  updatePreview();
  $("#settings").showModal();
}

function collect() {
  return {
    destinations: [...document.querySelectorAll(".dest-row")].map((r) => ({
      name: $("[data-k=name]", r).value.trim(),
      path: $("[data-k=path]", r).value.trim(),
    })),
    auto_start: form.auto_start.checked,
    min_copies: Number(form.min_copies.value),
    separate_drives: state.settings.separate_drives,
    folder: form.folder.value,
    file: form.file.value,
    day_starts_at: Number(form.day_starts_at.value),
    ntfy_topic: form.ntfy_topic.value.trim(),
  };
}

let previewTimer = 0;
function updatePreview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(async () => {
    const res = await post("/api/preview-name", { folder: form.folder.value, file: form.file.value, day_starts_at: form.day_starts_at.value, shoot: "Graduation" });
    $("#namePreview").textContent = res.ok ? res.path : res.error;
  }, 200);
}
["folder", "file", "day_starts_at"].forEach((n) => form[n].addEventListener("input", updatePreview));

$("#addDest").addEventListener("click", () => {
  const n = document.querySelectorAll(".dest-row").length + 1;
  $("#destRows").insertAdjacentHTML("beforeend", destRow({ name: `Drive ${n}`, path: "" }));
});
$("#cancelSettings").addEventListener("click", () => $("#settings").close());
$("#testNotify").addEventListener("click", async () => {
  $("#notifyResult").textContent = "Sending\u2026";
  const res = await post("/api/notify-test", { topic: form.ntfy_topic.value.trim() });
  $("#notifyResult").textContent = res.ok ? "Sent. Check your phone." : res.error;
});
form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const res = await post("/api/settings", collect());
  if (res.ok) {
    $("#settings").close();
    refresh();
  } else {
    $("#settingsError").textContent = res.error;
  }
});

loop();
