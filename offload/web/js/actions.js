// The buttons under the photo: eject the card, open its folder, rename the shoot.
import { toast } from "./toasts.js";
import { ACTIVE, esc, icon, onAction, plural, post, setHTML } from "./util.js";
import { confirmBox, promptBox } from "./dialogs.js";
import { setProblem } from "./hero.js";
import { store } from "./shell.js";
import { shareBlock } from "./share.js";

let note = null; // {text, tone, until}: a short line under the buttons after an action

export function render(el, s, card, last) {
  const j = card && card.job;
  const active = j && ACTIVE.includes(j.state);
  const buttons = [];
  if (card && card.present && card.ejectable) {
    const safe = card.status && card.status.safe;
    buttons.push(`<button class="btn ${safe ? "primary" : "outline"}" data-action="eject" data-card="${esc(card.id)}"
      ${active || card.ejecting ? "disabled" : ""} title="${active ? "Wait for the copy to finish" : "Eject the card so it can be pulled out"}">
      ${card.ejecting ? `<span class="spinner"></span>Ejecting\u2026` : `Eject card${icon("eject")}`}</button>`);
  }
  const folderJob = j && j.open_path ? j : !card && last && last.open_path ? last : null;
  if (folderJob) {
    buttons.push(`<button class="btn outline" data-action="open-job" data-job="${esc(folderJob.id)}">${icon("folder")}View files</button>`);
  }
  let shareCard = "";
  const shareJob = folderJob && ["done", "partial"].includes(folderJob.state) && folderJob.files_total > 0 ? folderJob : null;
  if (shareJob) {
    const block = shareBlock(s, shareJob.id);
    shareCard = block.button ? `<div class="share-line">${block.button}</div>` : block.card;
  }
  const renamable = j && ["done", "partial"].includes(j.state) && j.files_total > 0;
  if (renamable) {
    buttons.push(`<button class="btn outline square" data-action="rename" data-job="${esc(j.id)}" data-shoot="${esc(j.shoot)}"
      title="Rename the shoot" aria-label="Rename the shoot">${icon("pencil")}</button>`);
  }
  if (card && card.present && !active) {
    buttons.push(`<button class="btn ghost square" data-action="check" data-card="${esc(card.id)}" title="Check the card again"
      aria-label="Check the card again">${icon("refresh")}</button>`);
  }
  if (note && Date.now() > note.until) note = null;
  setHTML(el, `${buttons.length ? `<div class="actions">${buttons.join("")}</div>` : ""}${shareCard}${
    note ? `<p class="action-note ${note.tone}">${icon(note.tone === "bad" ? "alert" : "check")}${esc(note.text)}</p>` : ""}`);
}

function tell(text, tone = "ok") {
  note = { text, tone, until: Date.now() + 6000 };
}

onAction("eject", async (el) => {
  const id = el.dataset.card;
  const card = store.state && store.state.cards.find((c) => c.id === id);
  if (card && !(card.status && card.status.safe)) {
    const missing = card.status ? card.status.missing_count : 0;
    const ok = await confirmBox({
      title: `Eject ${card.label} anyway?`, iconName: "alert", tone: "danger", ok: "Eject anyway", cancel: "Keep it in",
      body: missing ? `${plural(missing, "file")} on it ${missing === 1 ? "isn't" : "aren't"} backed up yet. Don't format this card until they are.`
        : "offload hasn't finished checking this card. Don't format it until it says it's safe.",
    });
    if (!ok) return;
  }
  setProblem(id, null);
  const res = await post("/api/eject", { card_id: id });
  if (!res.ok) setProblem(id, res.error || "Couldn't eject the card.");
});

onAction("open-job", async (el) => {
  const res = await post("/api/open", { job_id: el.dataset.job });
  if (!res.ok) toast(res.error || "Couldn't open the folder.", "error"); // also used on the Logs page
});

onAction("rename", async (el) => {
  const job = el.dataset.job;
  let result = null;
  const name = await promptBox({
    title: "Rename this shoot", iconName: "pencil", ok: "Rename",
    body: "The shoot's folders are renamed on every backup drive. Files keep their names unless they include the shoot name.",
    input: { value: el.dataset.shoot, placeholder: "Shoot name, like Graduation", maxlength: 60, label: "Shoot name" },
    check: async (value) => {
      const res = await post("/api/rename", { job_id: job, shoot: value });
      if (!res.ok) return res.error || "Couldn't rename the shoot.";
      result = res;
      return null;
    },
  });
  if (name === null || !result) return;
  if (!result.moved) tell("Renamed.");  // a move shows up as a toast from the activity feed
});
