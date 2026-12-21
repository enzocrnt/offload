// Little messages in the corner for each new line in the activity feed.
import { $, esc, icon } from "./util.js";
import { onActivity } from "./shell.js";

const toneIcon = { ok: "check", warn: "alert", error: "x", info: "info" };
export function toast(text, tone = "info") {
  const box = $("#toasts");
  // The same message again while it's still showing: count it instead of stacking copies.
  const same = [...box.children].find((t) => !t.classList.contains("out") && t.dataset.text === text);
  if (same) {
    const n = Number(same.dataset.count || 1) + 1;
    same.dataset.count = String(n);
    same.querySelector(".t-text").textContent = `${text} (\u00d7${n})`;
    clearTimeout(same._timer);
    same._timer = setTimeout(same._close, tone === "error" || tone === "warn" ? 9000 : 5000);
    return;
  }
  const el = document.createElement("div");
  el.dataset.text = text;
  el.className = `toast ${tone}`;
  el.setAttribute("role", tone === "error" ? "alert" : "status");
  el.innerHTML = `<span class="t-icon">${icon(toneIcon[tone] || "info")}</span><span class="t-text">${esc(text)}</span>
    <button class="t-close" aria-label="Dismiss">${icon("x")}</button>`;
  const close = () => {
    el.classList.add("out");
    setTimeout(() => el.remove(), 250);
  };
  el._close = close;
  el.querySelector(".t-close").addEventListener("click", close);
  box.appendChild(el);
  while (box.children.length > 4) box.firstElementChild.remove();
  el._timer = setTimeout(close, tone === "error" || tone === "warn" ? 9000 : 5000);
}
onActivity((line) => toast(line.text, line.level));

