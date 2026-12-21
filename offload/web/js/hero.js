// The big card at the top of the dashboard: one clear sentence about the card.
import { ACTIVE, bytes, debounce, esc, icon, joinPath, listOf, onAction, onInput, plural, post, rate, setHTML, timeLeft, took } from "./util.js";
import { refresh } from "./shell.js";

/** Where a card is in its journey, as one word the rest of the dashboard can use. */
export function phase(c) {
  if (!c) return "idle";
  const j = c.job;
  const active = j && ACTIVE.includes(j.state);
  if (!c.present && !active) return "removed";
  if (active) return j.state; // queued, scanning or copying
  const st = c.status;
  if (!st) return "checking";
  if (st.empty) return "empty";
  if (st.safe) return "safe";
  if (j && j.state === "failed") return "failed";
  if (j && j.state === "partial") return "partial";
  if (j && j.state === "cancelled") return "stopped";
  return "new";
}

const errors = new Map(); // card id -> the last problem an action ran into
const shootNames = new Map(); // card id -> the shoot name typed for it

const camera = `<svg class="hero-art" viewBox="0 0 240 170" aria-hidden="true"><g fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">
  <path d="M30 52h38l14-20h76l14 20h38a14 14 0 0 1 14 14v76a14 14 0 0 1-14 14H30a14 14 0 0 1-14-14V66a14 14 0 0 1 14-14z"/>
  <circle cx="120" cy="104" r="44"/><circle cx="120" cy="104" r="32"/><circle cx="120" cy="104" r="17"/>
  <path d="M103 93a21 21 0 0 1 13-8"/><rect x="180" y="66" width="24" height="13" rx="4"/><path d="M38 40h22"/></g></svg>`;

function ring(percent) {
  const p = Math.max(0, Math.min(100, percent || 0));
  return `<div class="badge ring" role="progressbar" aria-valuenow="${Math.floor(p)}" aria-valuemin="0" aria-valuemax="100">
    <svg viewBox="0 0 80 80"><circle class="track" cx="40" cy="40" r="34"/>
    <circle class="fill" cx="40" cy="40" r="34" pathLength="100" stroke-dasharray="100" stroke-dashoffset="${(100 - p).toFixed(2)}"/></svg>
    <b class="num">${Math.floor(p)}<small>%</small></b></div>`;
}
const badge = (cls, name) => `<div class="badge ${cls}">${icon(name)}</div>`;
const spinnerBadge = `<div class="badge wait"><span class="orbit"></span>${icon("sd")}</div>`;

function drivesText(s) {
  const on = s.destinations.filter((d) => d.enabled).map((d) => esc(d.name));
  return on.length ? listOf(on) : "your backup drives";
}

function shootInput(c) {
  return `<label class="shoot">
    ${icon("tag")}
    <input class="input" data-shoot-for="${esc(c.id)}" data-enter="offload" data-input="card-shoot" data-card="${esc(c.id)}" value="${esc(shootNames.get(c.id) || "")}"
      placeholder="Shoot name (optional)" maxlength="60" aria-label="Shoot name" autocomplete="off" spellcheck="false">
  </label>`;
}

function meta(c) {
  const j = c.job;
  const bits = [c.simulated ? "Demo card" : esc(c.root.replace(/[\\/]$/, ""))];
  if (j && j.cameras && j.cameras.length) bits.push(esc(j.cameras.map((n) => n.replace(/[-_]/g, " ")).join(", ")));
  if (c.total && !c.simulated) bits.push(`${bytes(c.total)} card`);
  return bits.join(" \u00b7 ");
}

export function render(el, s, c) {
  const ph = phase(c);
  // Only animate in when the mood changes (busy, safe, needs attention...), not for each
  // quick step like checking -> reading -> copying, which would make the text blink.
  const key = `${toneOf(ph)}:${c ? c.id : ""}`;
  if (el.dataset.key !== key) {
    el.dataset.key = key;
    el.__html = null;
    el.textContent = "";
    el.classList.remove("enter");
    void el.offsetWidth;
    el.classList.add("enter");
  }
  el.className = `hero ${toneOf(ph)} enter`;
  const [art, body] = c ? cardHero(s, c, ph) : idleHero(s);
  const problem = c && errors.get(c.id);
  setHTML(el, `${art}<div class="hero-body">${body}${problem ? `<p class="hero-error">${icon("alert")}${esc(problem)}</p>` : ""}</div>${camera}`);
}

function toneOf(ph) {
  return { safe: "safe", copying: "busy", scanning: "busy", queued: "busy", checking: "busy", new: "warn",
    partial: "warn", failed: "bad", stopped: "", removed: "", empty: "", idle: "idle" }[ph] || "";
}

function idleHero(s) {
  if (!s.destinations.length) {
    return [badge("blue", "drive"), `
      <p class="eyebrow">Welcome to offload</p>
      <h2 class="hero-title">Choose where your photos go</h2>
      <p class="hero-sub">Pick a folder for your photos, like one in Pictures or on an external drive. offload copies every card
        there, checks each copy, and only then tells you it's safe to format.</p>
      <div class="hero-actions"><button class="btn primary" data-action="setup">${icon("folder-plus")}Choose a folder</button></div>`];
  }
  const target = s.destinations.find((d) => d.enabled);
  const where = target && s.next_folder ? joinPath(target.path, s.next_folder) : "";
  const auto = s.settings.auto_start;
  return [`<div class="badge idle"><span class="radar"></span><span class="radar r2"></span>${icon("sd")}</div>`, `
    <p class="eyebrow">Ready</p>
    <h2 class="hero-title">Plug in an SD card</h2>
    <p class="hero-sub">${auto ? "offload starts copying it to" : "offload is ready to copy it to"} ${drivesText(s)},
      checks every file, and tells you when it's safe to format.</p>
    <div class="next-shoot">
      <label class="shoot">${icon("tag")}
        <input class="input" data-input="next-shoot" value="${esc(s.next_shoot)}" placeholder="Name the next shoot (optional)"
          maxlength="60" aria-label="Name for the next shoot" autocomplete="off" spellcheck="false">
      </label>
      ${where ? `<span class="goes-to" title="Goes to ${esc(where)}">${icon("folder")}<span><b>${esc(target.name)}</b>${
        s.next_folder.split("/").map((p) => ` <i>›</i> ${esc(p)}`).join("")}</span></span>` : ""}
    </div>`];
}

function cardHero(s, c, ph) {
  const j = c.job;
  const st = c.status;
  const label = esc(c.label);
  const eyebrow = `<p class="eyebrow">${meta(c)}</p>`;
  const noDrives = !s.destinations.some((d) => d.enabled);
  const goButton = (text) => noDrives
    ? `<button class="btn primary" data-action="setup">${icon("folder-plus")}Choose where photos go</button>`
    : `<button class="btn primary" data-action="offload" data-card="${esc(c.id)}">${icon("copy")}${text}</button>`;
  const checkAgain = `<button class="btn ghost" data-action="check" data-card="${esc(c.id)}">${icon("refresh")}Check again</button>`;

  switch (ph) {
    case "checking":
      return [spinnerBadge, `${eyebrow}<h2 class="hero-title">Checking ${label}</h2>
        <p class="hero-sub">Seeing which photos and videos are already backed up\u2026</p>`];
    case "queued":
      return [spinnerBadge, `${eyebrow}<h2 class="hero-title">${label} is next</h2>
        <p class="hero-sub">Another card is being copied first. This one starts right after.</p>
        <div class="hero-actions"><button class="btn ghost" data-action="stop" data-job="${esc(j.id)}">${icon("x")}Don't copy it</button></div>`];
    case "scanning": {
      const progress = j.scan_total ? ` \u00b7 <span class="num">${j.scan_done} of ${j.scan_total}</span>` : "";
      return [spinnerBadge, `${eyebrow}<h2 class="hero-title">Reading ${label}</h2>
        <p class="hero-sub">Finding photos and videos and when they were taken${progress}</p>`];
    }
    case "copying": {
      const bits = [`<span class="num">${bytes(j.bytes_done)} of ${bytes(j.bytes_total)}</span>`];
      if (j.speed) bits.push(`<span class="num">${rate(j.speed)}</span>`);
      if (j.eta != null) bits.push(timeLeft(j.eta));
      const shoot = j.shoot ? ` <span class="tag-pill">${icon("tag")}${esc(j.shoot)}</span>` : "";
      return [ring(j.percent), `${eyebrow}<h2 class="hero-title">Copying ${label}${shoot}</h2>
        <p class="hero-sub">${bits.join(" \u00b7 ")}</p>
        <p class="hero-file" title="${esc(j.current)}">${j.current ? esc(j.current) : "&nbsp;"}</p>
        <div class="hero-actions"><button class="btn outline small" data-action="stop" data-job="${esc(j.id)}">${icon("stop")}Stop</button>
        <span class="hero-note">Stopping is safe: finished files are kept, half-copied ones aren't.</span></div>`];
    }
    case "safe": {
      const fresh = j && j.state === "done" && j.files_total > 0;
      const facts = [`<span class="chip ok">${icon("check")}${plural(st.total, "file")} \u00b7 ${bytes(st.bytes)}</span>`,
        `<span class="chip ok">${icon("shield")}${st.min_copies} checked ${st.min_copies === 1 ? "copy" : "copies"} each</span>`];
      if (fresh && j.elapsed) facts.push(`<span class="chip">${icon("timer")}Copied in ${took(j.elapsed)}</span>`);
      return [`<div class="badge safe"><span class="glow"></span>${icon("check")}</div>`, `${eyebrow}
        <h2 class="hero-title">${label} is safe to format</h2>
        <p class="hero-sub">${fresh ? "All files have been copied and verified." : "Everything on it is already backed up and verified."}</p>
        <div class="facts">${facts.join("")}</div>`];
    }
    case "new": {
      const title = st.backed_up ? `${label} has ${plural(st.missing_count, "new file")}` : `${label} isn't backed up yet`;
      return [badge("amber", "sd"), `${eyebrow}<h2 class="hero-title">${title}</h2>
        <p class="hero-sub"><span class="num">${plural(st.missing_count, "file")} (${bytes(st.missing_bytes)})</span> to copy to ${drivesText(s)}.</p>
        <div class="hero-actions">${noDrives ? "" : shootInput(c)}${goButton("Offload now")}${checkAgain}</div>`];
    }
    case "partial":
      return [badge("amber", "alert"), `${eyebrow}<h2 class="hero-title">${label} isn't safe to format yet</h2>
        <p class="hero-sub">${esc(j.message)}</p>
        <div class="hero-actions">${goButton("Try again")}${checkAgain}</div>`];
    case "failed":
      return [badge("red", "x"), `${eyebrow}<h2 class="hero-title">Couldn't finish copying ${label}</h2>
        <p class="hero-sub">${esc(j.message)}</p>
        <div class="hero-actions">${goButton("Try again")}${checkAgain}</div>`];
    case "stopped":
      return [badge("gray", "stop"), `${eyebrow}<h2 class="hero-title">Stopped copying ${label}</h2>
        <p class="hero-sub">${esc(j.message)} ${st.missing_count ? `${plural(st.missing_count, "file")} still need copying.` : ""}</p>
        <div class="hero-actions">${goButton("Continue")}${checkAgain}</div>`];
    case "empty":
      return [badge("gray", "sd"), `${eyebrow}<h2 class="hero-title">Nothing to copy on ${label}</h2>
        <p class="hero-sub">There are no photos or videos on this card.</p>`];
    case "removed": {
      const safe = st && st.safe;
      return [badge("gray", "eject"), `<h2 class="hero-title">${label} ${c.ejected ? "was ejected" : "was removed"}</h2>
        <p class="hero-sub">${safe ? "It's backed up, so it's safe to format in your camera."
          : st && !st.empty ? "Some files on it weren't backed up yet. Plug it back in to finish." : "You can plug in the next card."}</p>`];
    }
    default:
      return [spinnerBadge, `${eyebrow}<h2 class="hero-title">${label}</h2>`];
  }
}

// ----- what the buttons do --------------------------------------------------------------------
onAction("offload", async (el) => {
  const id = el.dataset.card;
  const input = document.querySelector(`[data-shoot-for="${CSS.escape(id)}"]`);
  errors.delete(id);
  const res = await post("/api/offload", { card_id: id, shoot: input ? input.value.trim() : "" });
  if (!res.ok) errors.set(id, res.error || "Couldn't start copying this card.");
});
onAction("stop", async (el) => {
  await post("/api/cancel", { job_id: el.dataset.job });
});
onAction("check", async (el) => {
  errors.delete(el.dataset.card);
  await post("/api/check", { card_id: el.dataset.card });
});

const saveNextShoot = debounce(async (value) => {
  await post("/api/next-shoot", { shoot: value });
  refresh();
}, 350);
onInput("next-shoot", (el) => saveNextShoot(el.value.trim()));
onInput("card-shoot", (el) => shootNames.set(el.dataset.card, el.value));

/** Show a problem under the hero's buttons, for the card it's about. */
export function setProblem(cardId, text) {
  if (text) errors.set(cardId, text);
  else errors.delete(cardId);
}
