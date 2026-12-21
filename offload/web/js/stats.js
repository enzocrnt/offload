// The row of numbers under the hero: photos, clips, speed and time.
import { $$, bytes, esc, icon, rate, reducedMotion, setHTML, stopwatch } from "./util.js";

/** A small line graph of the copy speed. */
function sparkline(points) {
  const data = (points || []).filter((v) => v >= 0);
  if (data.length < 2) return `<svg class="spark" viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true"><path class="line" d="M0 29H100"/></svg>`;
  const max = Math.max(...data) || 1;
  const step = 100 / (data.length - 1);
  const xy = data.map((v, i) => [(i * step).toFixed(2), (29 - (v / max) * 25).toFixed(2)]);
  const line = "M" + xy.map(([x, y]) => `${x} ${y}`).join("L");
  return `<svg class="spark" viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true">
    <defs><linearGradient id="sparkFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="currentColor" stop-opacity="0.35"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/></linearGradient></defs>
    <path class="area" d="${line}L100 30L0 30Z" fill="url(#sparkFill)"/><path class="line" d="${line}"/></svg>`;
}

function tile(cls, name, value, label, sub, extra = "") {
  return `<div class="stat ${cls}" data-key="${cls}">
    <span class="stat-icon">${icon(name)}</span>
    <span class="stat-text"><span class="stat-main">${value}<span class="stat-label">${label}</span></span>
    <span class="stat-sub num">${sub}</span></span>${extra}</div>`;
}
const count = (n) => `<b class="stat-value num" data-own data-count="${Number(n) || 0}"></b>`;
const text = (t) => `<b class="stat-value num">${esc(t)}</b>`;

/**
 * card: the card on show (may be null); last: the newest past offload, shown when no card is in.
 */
export function render(el, card, last) {
  const j = card && card.job;
  const st = card && card.status;
  const job = j || (!card && last) || null;
  const stats = (j && j.stats) || (st && st.stats) || (!card && last && last.stats) || null;
  const live = j && j.state === "copying";

  const photos = stats ? stats.photos : 0;
  const raw = stats && stats.raw ? ` \u00b7 ${stats.raw} RAW` : "";
  const speed = live ? j.speed : job && job.avg_speed;
  const history = job && job.speed_history;
  const elapsed = job && job.elapsed;
  const from = !card && last ? "Last offload" : "";

  setHTML(el, [
    tile("photos", "image", count(photos), photos === 1 ? "Photo" : "Photos", stats ? `${bytes(stats.photo_bytes)}${raw}` : "\u2013"),
    tile("clips", "play", count(stats ? stats.videos : 0), stats && stats.videos === 1 ? "Clip" : "Clips", stats ? bytes(stats.video_bytes) : "\u2013"),
    tile(`speed${live ? " live" : ""}`, "gauge", text(speed ? rate(speed) : "\u2013"), "", live ? "Copy speed" : speed ? "Average speed" : "Speed",
      `<span class="spark-wrap">${sparkline(history)}</span>`),
    tile("time", "timer", text(elapsed ? stopwatch(elapsed) : "00:00:00"), "", live ? "Copying for" : from || (elapsed ? "Took" : "Time")),
  ].join(""));
  countUp(el);
}

/** Numbers glide to their new value instead of jumping. */
function countUp(root) {
  for (const el of $$("[data-count]", root)) {
    const to = Number(el.dataset.count);
    const from = el.__shown ?? 0;
    if (from === to && el.textContent !== "") continue;
    el.__shown = to;
    cancelAnimationFrame(el.__raf);
    if (reducedMotion() || Math.abs(to - from) < 2) {
      el.textContent = to.toLocaleString();
      continue;
    }
    const start = performance.now();
    const ms = Math.min(900, 300 + Math.abs(to - from) * 12);
    const step = (now) => {
      const t = Math.min(1, (now - start) / ms);
      const eased = 1 - Math.pow(1 - t, 3);
      el.textContent = Math.round(from + (to - from) * eased).toLocaleString();
      if (t < 1) el.__raf = requestAnimationFrame(step);
    };
    el.__raf = requestAnimationFrame(step);
  }
}
