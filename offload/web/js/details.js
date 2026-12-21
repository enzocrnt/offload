// "Copy details": a checklist of what offload does with the card, one row per drive.
import { ACTIVE, bytes, esc, icon, joinPath, plural, setHTML } from "./util.js";
import { phase } from "./hero.js";

const mark = {
  done: `<span class="step-mark done">${icon("check")}</span>`,
  active: `<span class="step-mark active"><span class="spinner"></span></span>`,
  error: `<span class="step-mark error">${icon("x")}</span>`,
  warn: `<span class="step-mark warn">${icon("alert")}</span>`,
  wait: `<span class="step-mark wait"></span>`,
  off: `<span class="step-mark off"></span>`,
};

function row(key, state, title, detail = "", progress = null, note = "", barTone = null) {
  const tone = barTone ?? (state === "done" ? "good" : state === "active" ? "live" : "");
  const bar = progress === null ? "" : `<div class="bar thin ${tone}"><i style="width:${Math.min(100, progress).toFixed(1)}%"></i></div>`;
  return `<li class="step ${state}" data-key="${esc(key)}">${mark[state]}
    <div class="step-body"><div class="step-line"><span class="step-title">${title}</span><span class="step-detail num">${detail}</span></div>
    ${bar}${note ? `<div class="step-note">${note}</div>` : ""}</div></li>`;
}

/** Where the shoot's folder is on each drive: "Photos > 2026 > 2026-12-21_Lake trip". */
function savedTo(j) {
  if (!j.open_path) return "";
  const ok = j.dests.filter((d) => d.ok);
  const norm = (p) => String(p).replace(/[\\/]+$/, "");
  const base = ok.find((d) => j.open_path.toLowerCase().startsWith(norm(d.path).toLowerCase()));
  if (!base) return "";
  const rel = j.open_path.slice(norm(base.path).length).replace(/^[\\/]+/, "");
  const parts = rel ? rel.split(/[\\/]/) : [];
  const finished = !ACTIVE.includes(j.state);
  const rows = ok.map((d) => `<div class="saved-row" title="${esc(joinPath(d.path, parts.join("/")))}">
    ${icon("folder")}<span><b>${esc(d.name)}</b>${parts.map((x) => ` <i>\u203a</i> ${esc(x)}`).join("")}</span></div>`);
  return `<div class="saved-to"><h3>${finished ? "Saved to" : "Saving to"}</h3>${rows.join("")}</div>`;
}

const driveName = (d) => `${esc(d.name)}${d.drive ? ` <span class="muted">(${esc(d.drive)})</span>` : ""}`;

export function render(el, s, card) {
  const j = card && card.job;
  if (j && j.dests && j.dests.length) return setHTML(el, jobDetails(j, card));
  if (card) return setHTML(el, cardDetails(s, card));
  setHTML(el, drivesOverview(s));
}

function head(title, right, sub = "") {
  return `<div class="panel-head"><h2>${title}</h2><span class="head-right num">${right}</span></div>${sub ? `<p class="panel-sub">${sub}</p>` : ""}`;
}

function jobDetails(j, card) {
  const active = ACTIVE.includes(j.state);
  const copying = j.state === "copying";
  const finished = !active;
  const ok = j.dests.filter((d) => d.ok);
  const total = ok.reduce((n, d) => n + d.total, 0);
  const verified = ok.reduce((n, d) => n + d.verified, 0);
  const allVerified = total > 0 && verified >= total;
  const good = j.state === "done";

  const rows = j.dests.map((d) => {
    if (!d.ok) return row(`d-${d.name}`, "error", `Copying to ${driveName(d)}`, "Skipped", null, esc(d.error));
    if (finished) {
      if (d.failed) return row(`d-${d.name}`, "warn", `Copied to ${driveName(d)}`, `${d.failed} failed`, 100);
      const detail = d.total ? `${plural(d.copied, "file")} \u00b7 ${bytes(d.total)}` : "Already there";
      return row(`d-${d.name}`, good || j.state === "partial" ? "done" : "wait", `Copied to ${driveName(d)}`, detail, d.total ? 100 : null);
    }
    const p = d.total ? (100 * d.written) / d.total : 0;
    const state = !copying ? "wait" : d.total && d.written >= d.total ? "done" : "active";
    return row(`d-${d.name}`, state, `Copying to ${driveName(d)}`, d.total ? `${bytes(d.written)} of ${bytes(d.total)}` : "", d.total ? p : null);
  });

  const vp = total ? (100 * verified) / total : 0;
  const verifyState = finished ? (good || j.state === "partial" ? "done" : "wait") : copying ? (allVerified ? "done" : "active") : "wait";
  rows.push(row("verify", verifyState, "Verifying checksums", finished ? "Every copy matches" : total ? `${Math.floor(vp)}%` : "", copying && total ? vp : null,
    copying ? "Each copy is read back and compared with the card." : ""));

  const finalState = finished ? (good ? "done" : j.state === "partial" ? "warn" : j.state === "failed" ? "error" : "wait") : copying && allVerified ? "active" : "wait";
  const finalText = good ? "Safe to format" : j.state === "partial" ? "Not safe yet" : j.state === "failed" ? "Didn't finish" : j.state === "cancelled" ? "Stopped" : "";
  rows.push(row("final", finalState, finished ? "Finished" : "Finalizing\u2026", finalText));

  const percent = j.state === "scanning" ? "" : `${Math.floor(j.percent)}%`;
  const facts = [];
  if (j.files_total) facts.push(plural(j.files_total, "file"), bytes(j.bytes_total));
  if (j.files_already) facts.push(`${j.files_already} already backed up`);
  if (j.state === "scanning") facts.push(j.scan_total ? `Reading the card \u00b7 ${j.scan_done} of ${j.scan_total}` : "Reading the card");
  const errors = j.error_count && finished ? `<details class="problems"><summary>${icon("alert")}${plural(j.error_count, "problem")}</summary>
    <ul>${j.errors.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></details>` : "";
  return `${head("Copy details", percent, facts.join(" \u00b7 "))}
    <div class="overall"><div class="bar ${good ? "good" : copying ? "live" : j.state === "scanning" || j.state === "queued" ? "wait" : ""}"><i style="width:${j.percent}%"></i></div></div>
    <ul class="steps">${rows.join("")}</ul>${errors}${j.state === "scanning" || j.state === "queued" ? "" : savedTo(j)}`;
}

function cardDetails(s, card) {
  const st = card.status;
  const ph = phase(card);
  const drives = s.destinations.filter((d) => d.enabled);
  const safe = ph === "safe";
  const rows = drives.map((d) => {
    const state = safe ? "done" : d.connected ? "wait" : "warn";
    const detail = safe ? "Backed up" : d.connected ? `${bytes(d.free)} free` : "Not connected";
    return row(`d-${d.name}`, state, `${safe ? "On" : "Copy to"} ${driveName(d)}`, detail);
  });
  rows.push(row("verify", safe ? "done" : "wait", "Verifying checksums", safe ? "Every copy matches" : ""));
  rows.push(row("final", safe ? "done" : "wait", safe ? "Safe to format" : "Finalizing", ""));
  const sub = st ? `${plural(st.total, "file")} \u00b7 ${bytes(st.bytes)}${st.backed_up && !safe ? ` \u00b7 ${st.backed_up} already backed up` : ""}` : "";
  return `${head("Copy details", safe ? "100%" : "", sub)}
    <div class="overall"><div class="bar ${safe ? "good" : ph === "checking" ? "wait" : ""}"><i style="width:${safe ? 100 : 0}%"></i></div></div>
    <ul class="steps">${rows.join("")}</ul>`;
}

function drivesOverview(s) {
  if (!s.destinations.length) {
    return `${head("Backup drives", "")}<div class="empty-note">${icon("drive")}<p>No backup drives yet. <a href="#/settings">Choose them in Settings</a>.</p></div>`;
  }
  const rows = s.destinations.map((d) => {
    const state = !d.enabled ? "off" : d.connected ? (d.warning ? "warn" : "done") : "warn";
    const detail = !d.enabled ? "Turned off" : d.connected ? `${bytes(d.free)} free` : "Not connected";
    const used = d.total ? (100 * (d.total - d.free)) / d.total : null;
    return row(`d-${d.name}`, state, driveName(d), detail, d.enabled && d.connected ? used : null, esc(d.warning || ""), "space");
  });
  const ready = s.destinations.filter((d) => d.enabled && d.connected).length;
  const need = s.settings.min_copies;
  const sub = ready >= need ? `Ready: each card gets ${need} checked ${need === 1 ? "copy" : "copies"}.`
    : `${ready} of ${need} drives ready. Connect or turn on another drive.`;
  return `${head("Backup drives", "", sub)}<ul class="steps">${rows.join("")}</ul>`;
}
