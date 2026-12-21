// The online demo: plays back a recording of offload instead of talking to a server.
// Loaded before the dashboard, it answers the dashboard's /api requests from data/recording.json.
(() => {
  const realFetch = window.fetch.bind(window);
  const data = realFetch("data/recording.json").then((r) => r.json());
  const NOT_HERE = "This online demo is a recording, so this doesn't work here. Install offload to use it with your own cards.";

  // Which recording is playing, and since when. "Plug in the card" plays insert (or reinsert
  // once it has been backed up), "Shoot 3 more photos" plays shoot, "Pull out the card" eject.
  let seg = "idle";
  let since = performance.now();
  let backedUp = false;
  const play = (name) => {
    seg = name;
    since = performance.now();
  };

  function frameNow(rec) {
    const s = rec.segments[seg];
    const t = (performance.now() - since) / 1000;
    let f = s.frames[0];
    for (const x of s.frames) {
      if (x.t <= t) f = x;
      else break;
    }
    // Recorded times would read "hours ago": move them so they happened just now.
    const shift = Date.now() / 1000 - (s.t0 + Math.min(t, s.frames[s.frames.length - 1].t));
    return { state: moveTimes(f.state, shift), history: moveTimes(f.history, shift) };
  }
  const isTime = (k, v) => typeof v === "number" && v > 1.5e9 && v < 2.5e9;
  function moveTimes(x, shift) {
    if (Array.isArray(x)) return x.map((v) => moveTimes(v, shift));
    if (x && typeof x === "object") {
      const out = {};
      for (const [k, v] of Object.entries(x)) out[k] = isTime(k, v) ? v + shift : moveTimes(v, shift);
      return out;
    }
    return x;
  }

  const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

  window.fetch = async (input, init = {}) => {
    const url = new URL(typeof input === "string" ? input : input.url, location.href);
    const at = url.pathname.indexOf("/api/");
    if (at < 0) return realFetch(input, init);
    const route = url.pathname.slice(at);
    const rec = await data;
    if ((init.method || "GET").toUpperCase() === "GET") {
      if (route === "/api/state") return json(frameNow(rec).state);
      if (route === "/api/history") return json(frameNow(rec).history);
      if (route === "/api/about") return json(rec.about);
      if (route === "/api/share/preview" && rec.share_preview) return json(rec.share_preview);
      if (route === "/api/qr" && rec.qr) return new Response(rec.qr, { headers: { "Content-Type": "image/svg+xml" } });
      return json({ error: NOT_HERE }, 400);
    }
    const card = !!frameNow(rec).state.cards.length;
    if (route === "/api/demo/insert" && !card) {
      play(backedUp ? "reinsert" : "insert");
      backedUp = true;
      return json({ ok: true });
    }
    if (route === "/api/share" && card && rec.segments.share && seg !== "share") {
      play("share");
      return json({ ok: true });
    }
    if (route === "/api/demo/shoot" && card) {
      play("shoot");
      return json({ ok: true });
    }
    if ((route === "/api/demo/eject" || route === "/api/eject") && card) {
      play("eject");
      return json({ ok: true });
    }
    if (route === "/api/demo/reset") {
      backedUp = false;
      play("idle");
      return json({ ok: true });
    }
    return json({ ok: false, error: NOT_HERE }, 400);
  };

  // A note that this is a recording, with a way to get the real thing.
  addEventListener("DOMContentLoaded", () => {
    const note = document.createElement("a");
    note.className = "online-demo-note";
    note.href = "../#install";
    note.innerHTML = "<b>Online demo</b><span>A recording. Get offload to use your own cards \u2192</span>";
    document.body.appendChild(note);
    const style = document.createElement("style");
    style.textContent = `.online-demo-note{position:fixed;left:50%;bottom:16px;transform:translateX(-50%);z-index:60;display:flex;gap:10px;align-items:center;
      padding:9px 16px;border-radius:999px;background:rgba(22,26,36,.94);border:1px solid rgba(59,108,252,.5);color:#cbd3e1;font:500 13px system-ui,sans-serif;
      text-decoration:none;box-shadow:0 12px 30px rgba(0,0,0,.45);backdrop-filter:blur(10px);white-space:nowrap}
      .online-demo-note b{color:#fff}.online-demo-note:hover{border-color:#3B6CFC;color:#fff}
      @media (max-width:640px){.online-demo-note span{display:none}}`;
    document.head.appendChild(style);
  });
})();
