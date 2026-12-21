// The dashboard: what's happening with the card that's plugged in.
import { $, setHTML, post, onAction } from "./util.js";

export function render(store) {
  renderDemo(store.state);
}

function renderDemo(s) {
  const el = $("#demoBar");
  const d = s.demo;
  el.hidden = !d;
  if (!d) return;
  setHTML(el, `
    <span class="tag">Demo</span>
    <span class="what">${d.inserted ? "The demo card is plugged in. Shoot more photos to see new files get copied."
      : "A pretend SD card, so you can try offload without a card reader."}</span>
    <span class="btns">${d.inserted
      ? `<button class="btn small outline" data-action="demo" data-demo="shoot">Shoot 3 more photos</button>
         <button class="btn small ghost" data-action="demo" data-demo="eject">Pull out the card</button>`
      : `<button class="btn small primary" data-action="demo" data-demo="insert">Plug in the demo card</button>`}
      <button class="btn small ghost" data-action="demo" data-demo="reset" title="Delete the demo card and its copies">Reset</button></span>`);
}

onAction("demo", async (el) => {
  await post(`/api/demo/${el.dataset.demo}`);
});
