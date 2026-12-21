// The browser tab shows progress: "45% · Copying EOS_DIGITAL" and a ring in the tab's icon,
// then a green check for a few seconds when the card is safe to format.
import { pct } from "./util.js";
import { onJobFinished, onRender } from "./shell.js";

const link = document.querySelector('link[rel="icon"]');
const plainIcon = link.href;
let iconKey = "";
let doneUntil = 0;

onJobFinished((j) => {
  if (j.state === "done" && j.files_total > 0) doneUntil = Date.now() + 12000;
});

function drawIcon(kind, percent) {
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d");
  g.lineCap = "round";
  if (kind === "done") {
    g.fillStyle = "#22c55e";
    g.beginPath();
    g.arc(32, 32, 30, 0, Math.PI * 2);
    g.fill();
    g.strokeStyle = "#fff";
    g.lineWidth = 8;
    g.lineJoin = "round";
    g.beginPath();
    g.moveTo(18, 33);
    g.lineTo(28, 43);
    g.lineTo(47, 22);
    g.stroke();
  } else {
    g.fillStyle = "#0d1430";
    g.beginPath();
    g.arc(32, 32, 30, 0, Math.PI * 2);
    g.fill();
    g.strokeStyle = "rgba(91,134,255,0.28)";
    g.lineWidth = 9;
    g.beginPath();
    g.arc(32, 32, 24, 0, Math.PI * 2);
    g.stroke();
    g.strokeStyle = "#5b86ff";
    g.beginPath();
    g.arc(32, 32, 24, -Math.PI / 2, -Math.PI / 2 + (Math.PI * 2 * Math.max(2, percent)) / 100);
    g.stroke();
  }
  return c.toDataURL("image/png");
}

onRender((store) => {
  const s = store.state;
  const copying = s && s.jobs.find((j) => j.state === "copying");
  document.title = copying ? `${pct(copying.percent)} \u00b7 Copying ${copying.card_label} \u2014 offload`
    : Date.now() < doneUntil ? "\u2713 Safe to format \u2014 offload" : "offload";
  const kind = copying ? "copy" : Date.now() < doneUntil ? "done" : "plain";
  const key = copying ? `copy:${Math.floor(copying.percent / 4)}` : kind;
  if (key === iconKey) return;
  iconKey = key;
  if (kind === "plain") {
    link.type = "image/svg+xml";
    link.href = plainIcon;
  } else {
    link.type = "image/png";
    link.href = drawIcon(kind, copying ? copying.percent : 100);
  }
});
