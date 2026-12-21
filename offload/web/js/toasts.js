// Little messages in the corner for each new line in the activity feed.
import { $, esc, icon } from "./util.js";
import { onActivity } from "./shell.js";

const toneIcon = { ok: "check", warn: "alert", error: "x", info: "info" };
export function toast(text, tone = "info") {
  const box = $("#toasts");
  const el = document.createElement("div");
  el.className = `toast ${tone}`;
  el.setAttribute("role", tone === "error" ? "alert" : "status");
  el.innerHTML = `<span class="t-icon">${icon(toneIcon[tone] || "info")}</span><span class="t-text">${esc(text)}</span>
    <button class="t-close" aria-label="Dismiss">${icon("x")}</button>`;
  const close = () => {
    el.classList.add("out");
    setTimeout(() => el.remove(), 250);
  };
  el.querySelector(".t-close").addEventListener("click", close);
  box.appendChild(el);
  while (box.children.length > 4) box.firstElementChild.remove();
  setTimeout(close, tone === "error" || tone === "warn" ? 9000 : 5000);
}
onActivity((line) => toast(line.text, line.level));

