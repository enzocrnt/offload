// About: what offload is, how it keeps photos safe, and what's running on this computer.
import { $, esc, get, icon, onAction, post, setHTML } from "./util.js";
import { render as redraw } from "./shell.js";
import { copyText } from "./share.js";
import { toast } from "./toasts.js";

const REPO = "https://github.com/enzocrnt/offload";
let about = null;
let copiedAt = 0;

export async function enter() {
  if (about) return;
  try {
    about = await get("/api/about");
  } catch {
    return; // the sidebar already says offload isn't running
  }
  redraw();
}

const link = (href, name, text) => `<a class="about-link" href="${href}" target="_blank" rel="noopener noreferrer">
  <span><b>${name}</b><small>${text}</small></span>${icon("open")}</a>`;
const promise = (name, title, text) => `<div class="panel about-card"><span class="sec-icon">${icon(name)}</span><h2>${title}</h2><p>${text}</p></div>`;
const row = (name, value, extra = "") => `<div class="about-row"><dt>${name}</dt><dd>${value}</dd>${extra}</div>`;
const can = (yes, no) => (yes ? `<span class="chip ok">${icon("check")}On</span>` : `<span class="muted">${no}</span>`);

export function render() {
  const a = about;
  const justCopied = Date.now() - copiedAt < 2000;
  setHTML($("#page-about"), `
    <header class="page-head"><div class="page-head-left"><h1>About</h1></div></header>
    <section class="panel about-top">
      <img src="/static/brand/logo.svg" alt="" width="72" height="72">
      <div><svg class="about-word" role="img" aria-label="offload"><use href="#i-wordmark"/></svg>
        <p>Plug in the SD card and walk away. offload copies every photo and clip, checks each copy, and tells you when the card is safe to format.</p>
        <p class="muted num">${a ? `Version ${esc(a.version)}${a.demo ? " \u00b7 demo" : ""}` : "\u2026"} \u00b7 Free and open source (MIT)</p></div>
    </section>
    <div class="about-cards">
      ${promise("shield", "Every copy is checked", "Each file is read back from the drive and compared with the card. Only a match counts as a copy.")}
      ${promise("copy", "Nothing is overwritten", "A different file with the same name is kept. Stopping halfway leaves no half-copied files.")}
      ${promise("monitor", "It stays on your computer", "Photos only leave when you share a shoot to Google Drive. Other devices can't open this page.")}
    </div>
    <div class="about-split">
      <section class="panel about-info" aria-labelledby="h-info"><div class="panel-head"><h2 id="h-info">On this computer</h2>
        ${a ? `<button class="btn small outline" data-action="about-copy" title="For bug reports. Leaves out your folders.">${icon(justCopied ? "check" : "copy")}${justCopied ? "Copied" : "Copy details"}</button>` : ""}</div>
        ${a ? `<dl>${row("Version", esc(a.version))}${row("Python", esc(a.python))}${row("System", esc(a.system))}
          ${row("Checksum", esc(a.checksum))}
          ${row("Photo previews", can(a.previews.photos, "Off: needs Pillow"))}
          ${row("Video previews", can(a.previews.videos, "Off: needs ffmpeg"))}
          ${row("Settings file", `<span class="about-path" title="${esc(a.config_path || "")}">${esc(a.config_path || "Not saved yet")}</span>`)}
          ${row("History and logs", `<span class="about-path" title="${esc(a.data_folder)}">${esc(a.data_folder)}</span>`,
            `<button class="btn ghost small square" data-action="about-folder" title="Open the folder" aria-label="Open the folder">${icon("folder")}</button>`)}</dl>`
          : `<div class="empty-note"><p>Loading\u2026</p></div>`}
      </section>
      <section class="panel about-links" aria-labelledby="h-links"><div class="panel-head"><h2 id="h-links">Links</h2></div>
        ${link("https://enzocrnt.github.io/offload/", "Website", "What offload does, with an online demo")}
        ${link(REPO, "Source code", "enzocrnt/offload on GitHub")}
        ${link(`${REPO}/blob/main/CHANGELOG.md`, "What's new", "Changes in each version")}
        ${link(`${REPO}/issues`, "Report a problem", "Copy the details first and paste them in")}
      </section>
    </div>`);
}

onAction("about-copy", async () => {
  const p = about.previews;
  const text = [`offload ${about.version}`, `Python ${about.python}`, about.system, `Checksum ${about.checksum}`,
    `Photo previews ${p.photos ? "on" : "off"}, video previews ${p.videos ? "on" : "off"}`].join("\n");
  if (await copyText(text)) {
    copiedAt = Date.now();
    redraw();
    setTimeout(redraw, 2100);
  } else {
    toast("Couldn't copy the details.", "error");
  }
});
onAction("about-folder", async () => {
  const res = await post("/api/open", { data: true });
  if (!res.ok) toast(res.error || "Couldn't open the folder.", "error");
});
