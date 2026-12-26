// When a card finishes: a chime and confetti when it's safe, a lower tone when it isn't,
// and a desktop notification if this tab is in the background.
import { $, reducedMotion } from "./util.js";
import { onJobFinished, store } from "./shell.js";

// ----- preferences kept in this browser -------------------------------------------------------
const PREFS = { sound: true, confetti: true };
export function pref(name) {
  const v = localStorage.getItem(`offload.${name}`);
  return v === null ? PREFS[name] : v === "1";
}
export function setPref(name, on) {
  localStorage.setItem(`offload.${name}`, on ? "1" : "0");
}

// ----- sound ----------------------------------------------------------------------------------------
let audio = null;
function chime(notes) {
  if (!pref("sound")) return;
  try {
    audio = audio || new AudioContext();
    if (audio.state === "suspended") audio.resume();
    const t0 = audio.currentTime + 0.02;
    notes.forEach(([freq, at, len], i) => {
      const osc = audio.createOscillator();
      const gain = audio.createGain();
      osc.type = i % 2 ? "triangle" : "sine";
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0, t0 + at);
      gain.gain.linearRampToValueAtTime(0.16, t0 + at + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0008, t0 + at + len);
      osc.connect(gain).connect(audio.destination);
      osc.start(t0 + at);
      osc.stop(t0 + at + len + 0.05);
    });
  } catch {
    /* no sound on this browser: fine */
  }
}
export const playSafe = () => chime([[659.25, 0, 0.5], [880, 0.12, 0.7], [1318.5, 0.24, 0.9]]);
export const playProblem = () => chime([[392, 0, 0.35], [311.1, 0.16, 0.6]]);

// ----- confetti -------------------------------------------------------------------------------------
export function confetti() {
  if (!pref("confetti") || reducedMotion()) return;
  const canvas = $("#confetti");
  const g = canvas.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  canvas.width = innerWidth * dpr;
  canvas.height = innerHeight * dpr;
  g.scale(dpr, dpr);
  const badge = $(".hero .badge");
  const box = badge ? badge.getBoundingClientRect() : { left: innerWidth / 2, top: innerHeight / 3, width: 0, height: 0 };
  const ox = box.left + box.width / 2;
  const oy = box.top + box.height / 2;
  const colors = ["#3b6cfc", "#5b86ff", "#22c55e", "#4ade80", "#f5f7ff", "#fbbf24", "#a78bfa"];
  const bits = Array.from({ length: 150 }, () => {
    const angle = -Math.PI / 2 + (Math.random() - 0.5) * Math.PI * 1.35;
    const speed = 6 + Math.random() * 9;
    return {
      x: ox, y: oy, vx: Math.cos(angle) * speed + 1.5, vy: Math.sin(angle) * speed,
      w: 5 + Math.random() * 6, h: 3 + Math.random() * 5, r: Math.random() * Math.PI, vr: (Math.random() - 0.5) * 0.35,
      color: colors[(Math.random() * colors.length) | 0], life: 0,
    };
  });
  canvas.classList.add("on");
  const start = performance.now();
  const frame = (now) => {
    g.clearRect(0, 0, innerWidth, innerHeight);
    let alive = 0;
    for (const b of bits) {
      b.life++;
      b.vy += 0.28;
      b.vx *= 0.985;
      b.vy *= 0.985;
      b.x += b.vx;
      b.y += b.vy;
      b.r += b.vr;
      if (b.y < innerHeight + 20) alive++;
      g.save();
      g.globalAlpha = Math.max(0, 1 - (now - start) / 2600);
      g.translate(b.x, b.y);
      g.rotate(b.r);
      g.fillStyle = b.color;
      g.fillRect(-b.w / 2, -b.h / 2, b.w, b.h * Math.abs(Math.cos(b.life / 6)));
      g.restore();
    }
    if (alive && now - start < 2600) requestAnimationFrame(frame);
    else {
      g.setTransform(1, 0, 0, 1, 0, 0);
      g.clearRect(0, 0, canvas.width, canvas.height);
      canvas.classList.remove("on");
    }
  };
  requestAnimationFrame(frame);
}

// ----- when a card finishes --------------------------------------------------------------------------
onJobFinished((j) => {
  const safe = j.state === "done";
  if (safe && j.files_total > 0) {
    playSafe();
    confetti();
  } else if (j.state === "partial" || j.state === "failed") {
    playProblem();
  }
  if (!store.state.desktop && document.visibilityState !== "visible" && "Notification" in window && Notification.permission === "granted") {
    const title = safe ? `${j.card_label} is safe to format` : j.state === "partial" ? `${j.card_label} isn't safe to format yet`
      : j.state === "failed" ? `Couldn't finish copying ${j.card_label}` : `Stopped copying ${j.card_label}`;
    new Notification(title, { body: j.message, icon: "/static/brand/logo.svg", tag: j.id });
  }
});

