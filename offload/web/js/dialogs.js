// Small pop-up questions: "Eject anyway?" and "New shoot name?".
import { $, esc, icon } from "./util.js";

function open({ title, body = "", input = null, ok = "OK", cancel = "Cancel", tone = "primary", iconName = "" }) {
  const dlg = $("#confirm");
  dlg.innerHTML = `<form method="dialog" class="dlg">
    ${iconName ? `<div class="dlg-icon ${tone}">${icon(iconName)}</div>` : ""}
    <h2>${esc(title)}</h2>
    ${body ? `<p class="dlg-body">${body}</p>` : ""}
    ${input ? `<input class="input dlg-input" name="value" value="${esc(input.value || "")}" placeholder="${esc(input.placeholder || "")}"
      maxlength="${input.maxlength || 200}" autocomplete="off" spellcheck="false" aria-label="${esc(input.label || title)}">
      <p class="dlg-error" role="alert"></p>` : ""}
    <div class="dlg-buttons">
      <button type="button" class="btn ghost" data-close>${esc(cancel)}</button>
      <button class="btn ${tone === "danger" ? "danger" : "primary"}" value="ok">${esc(ok)}</button>
    </div></form>`;
  // Cancel is a plain button, so pressing Enter in the text field means OK, not Cancel.
  $("[data-close]", dlg).addEventListener("click", () => dlg.close("cancel"));
  dlg.returnValue = "";
  dlg.showModal();
  const field = $(".dlg-input", dlg);
  if (field) {
    field.focus();
    field.select();
  } else {
    $(".dlg-buttons .btn:last-child", dlg).focus();
  }
  return { dlg, field };
}

/** Ask a yes/no question. Resolves true for yes. */
export function confirmBox(options) {
  const { dlg } = open(options);
  return new Promise((resolve) => {
    dlg.addEventListener("close", () => resolve(dlg.returnValue === "ok"), { once: true });
  });
}

/**
 * Ask for a line of text. `check(value)` may return a problem to show, or a promise of one;
 * the dialog stays open until it returns nothing. Resolves to the text, or null if cancelled.
 */
export function promptBox(options) {
  const { dlg, field } = open({ ...options, input: options.input || {} });
  const form = $("form", dlg);
  const error = $(".dlg-error", dlg);
  return new Promise((resolve) => {
    let settled = false;
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const button = $(".dlg-buttons .btn:last-child", dlg);
      button.disabled = true;
      const problem = options.check ? await options.check(field.value.trim()) : null;
      button.disabled = false;
      if (problem) {
        error.textContent = problem;
        field.focus();
        return;
      }
      settled = true;
      resolve(field.value.trim());
      dlg.close("ok");
    });
    dlg.addEventListener("close", () => { if (!settled) resolve(null); }, { once: true });
  });
}
