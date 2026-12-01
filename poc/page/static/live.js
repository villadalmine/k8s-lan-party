"use strict";
// The live page (docs/LIVE-PAGE.md): the house match's last frame of each view, about twice a second, while it is on the air. No input,
// no cookie: the page only reads /api/v1/live and /api/v1/live/frame?view=N (an <img> of this server; t= only defeats caches).
(function () {
  // #120: one picture per view (one spectator per player of the house), each named by the player's in-game name. Only text nodes and
  // <img> of this server are made: nothing the server sends is read as HTML.
  const grid = document.getElementById("views"), state = document.getElementById("state");
  const shown = new Map();   // view -> {fig, img, timer, wait}
  let live = false;
  function say(text, on) { state.textContent = text; state.className = on ? "onair on" : "onair"; }
  function next(v) {
    const s = shown.get(v);
    if (!s) return;
    s.timer = null;
    if (live) s.img.src = "/api/v1/live/frame?view=" + v + "&t=" + Date.now();
  }
  function add(v, name) {
    const fig = document.createElement("figure"), img = document.createElement("img"), cap = document.createElement("figcaption");
    img.width = 320; img.height = 200;
    img.alt = "The house match through " + name + "'s eyes: a first-person view of a small FreeDM deathmatch map";
    cap.textContent = name;
    fig.append(img, cap);
    const s = {fig, img, cap, timer: null, wait: 500};
    img.addEventListener("load", () => { s.wait = 500; s.timer = setTimeout(() => next(v), s.wait); });
    img.addEventListener("error", () => { s.wait = Math.min(8000, s.wait * 2); s.timer = setTimeout(() => next(v), s.wait); });
    shown.set(v, s);
    return s;
  }
  function layout(views) {
    const want = new Set(views.map(x => x.view));
    for (const [v, s] of shown) if (!want.has(v)) { clearTimeout(s.timer); s.fig.remove(); shown.delete(v); }
    for (const x of views) {
      const s = shown.get(x.view) || add(x.view, x.name || "the house");
      s.cap.textContent = x.name || "the house";
      if (!s.fig.isConnected) grid.append(s.fig);
      if (!s.timer && live) next(x.view);
    }
  }
  async function check() {
    try {
      const r = await fetch("/api/v1/live", { cache: "no-store", credentials: "omit" });
      const s = await r.json();
      live = Boolean(s.live);
      if (live) {
        const since = s.since ? new Date(s.since * 1000).toLocaleTimeString() : "";
        say(`On the air${since ? " since " + since : ""} - ${s.players} in the match, ${s.viewers} watching`, true);
      } else {
        say("The house match is not on the air right now. This page checks again by itself.", false);
      }
      layout(live ? (s.views && s.views.length ? s.views : [{view: 0, name: ""}]) : []);
    } catch (_) { say("The page did not answer; trying again.", false); }
    setTimeout(check, live ? 10000 : 15000);
  }
  check();

  // The panel (#119): the host's own numbers, as its puller last sent them, each group next to the idea it shows. Only text nodes are
  // written (no HTML from the server); a value the host did not send is "not live", never a guess.
  const panel = document.getElementById("panel"), pstate = document.getElementById("panelstate");
  function el(tag, text, cls) { const e = document.createElement(tag); if (text !== undefined) e.textContent = text; if (cls) e.className = cls; return e; }
  function value(v) { return v === true ? "yes" : v === false ? "no" : typeof v === "number" ? v.toLocaleString() : "-"; }
  async function loadPanel() {
    try {
      const r = await fetch("/api/v1/panel", { cache: "no-store", credentials: "omit" });
      const p = await r.json();
      pstate.textContent = p.live ? `The host reported at ${new Date(p.at * 1000).toLocaleTimeString()}.`
        : "The host is not reporting right now (its cluster is down, or it does not publish its panel): nothing below is live.";
      const fields = p.live ? p.fields : {};
      panel.replaceChildren(...p.groups.map(g => {
        const s = el("section"), dl = el("dl");
        s.append(el("h3", g.title));
        for (const f of g.fields) {
          const has = Object.prototype.hasOwnProperty.call(fields, f.id);
          dl.append(el("dt", has ? value(fields[f.id]) : "-", has ? "" : "off"), el("dd", has ? f.label : f.label + " (not live)", has ? "" : "off"));
        }
        s.append(dl);
        for (const l of g.learn) {
          if (!l.concept) continue;
          const d = el("details"), sum = el("summary", "What this is: " + l.id);
          d.append(sum, el("p", l.concept), el("p", "Like: " + l.analogy), el("p", "For real: " + l.real_world));
          s.append(d);
        }
        return s;
      }));
    } catch (_) { pstate.textContent = "The page did not answer; trying again."; }
    setTimeout(loadPanel, 30000);
  }
  loadPanel();
})();
