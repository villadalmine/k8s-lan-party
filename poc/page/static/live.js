"use strict";
// The live page (docs/LIVE-PAGE.md): the house match's last frame of each view, about twice a second, while it is on the air. Viewing
// needs no cookie (/api/v1/live and /api/v1/live/frame?view=N, an <img> of this server; t= only defeats caches); the one input is driving a
// house robot (#122, below).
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

  // #122: drive a house robot (docs/LIVE-PAGE.md "Drive a robot"). A puzzle solved in this browser buys a session; the session lives in a
  // cookie this script cannot read (HttpOnly). Only the held set of keys from a fixed list is sent, again every second while held, and []
  // when let go; the page drops a set older than 1.5 s, so a closed tab never leaves a key held.
  const dsec = document.getElementById("drive"), dstate = document.getElementById("drivestate"),
        pick = document.getElementById("drivepick"), pad = document.getElementById("pad");
  const mapbtn = document.getElementById("mapbtn"), dmap = document.getElementById("drivemap");   // #174: the map, shown on demand
  if (mapbtn && dmap) mapbtn.addEventListener("click", () => {
    dmap.hidden = !dmap.hidden; mapbtn.setAttribute("aria-expanded", String(!dmap.hidden));
    mapbtn.textContent = dmap.hidden ? "See the map" : "Hide the map";
  });
  const dot = document.getElementById("mapdot");   // #177: where the robot I drive is on that map, as its own game says (only its driver is told)
  function place() {
    const at = mine && mine.at;
    if (!dot) return;
    dot.hidden = !at;
    if (at) { dot.style.left = at[0] / 10 + "%"; dot.style.top = at[1] / 10 + "%"; dot.style.transform = `rotate(${-at[2]}deg)`; }
  }
  const OVER = "Your drive ended (time up, a minute without a key, or the match went off the air).";
  function told() {   // what the page last said of my drive, never a guess
    const k = keys();
    dstate.textContent = `You drive ${mine.robot}: ${Math.max(0, mine.left)} s left. ` + (k.length ? "Keys: " + k.join(" ")
      : "No key: it stands still and waits for you (if it died, press Use). Click here first if your keys do nothing.");
  }
  setInterval(async () => {   // asked every second, keys held or not: a drive that ended (a minute with no key, a panic) is said at once (#209)
    if (!mine) return;
    try {
      const r = await fetch("/api/v1/live/drive", { cache: "no-store", credentials: "same-origin" }), s = await r.json();
      if (!mine || !r.ok) return;
      if (!s.session) return ended(OVER);
      mine = s.session; place(); told();
    } catch (_) { /* the next second asks again */ }
  }, 1000);
  const KEYMAP = {ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Control: "fire", " ": "use"};
  const held = new Set();
  let mine = null, alt = false, repeat = null, renewAt = 0, lastSent = "";
  function zeroBits(buf) { const b = new Uint8Array(buf); let n = 0; for (const x of b) { if (x === 0) { n += 8; continue; } return n + Math.clz32(x) - 24; } return n; }
  async function solve(challenge, bits) {
    const enc = new TextEncoder();
    for (let start = 0; start < 1e12; start += 4096) {
      const tries = [];
      for (let n = start; n < start + 4096; n++) tries.push(crypto.subtle.digest("SHA-256", enc.encode(challenge + ":" + n)));
      const res = await Promise.all(tries);
      for (let i = 0; i < res.length; i++) if (zeroBits(res[i]) >= bits) return String(start + i);
      dstate.textContent = `Solving the puzzle... ${start + 4096} tries`;
    }
    throw new Error("no nonce found");
  }
  async function post(path, body) {
    const r = await fetch(path, { method: "POST", cache: "no-store", credentials: "same-origin",
                                  headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    let j = null; try { j = await r.json(); } catch (_) { /* 204 */ }
    return { status: r.status, body: j };
  }
  function keys() {
    const k = new Set(held);
    if (alt) { if (k.delete("left")) k.add("strafe-left"); if (k.delete("right")) k.add("strafe-right"); }
    return [...k].sort();
  }
  let chain = Promise.resolve();
  function send(force) { chain = chain.then(() => sendNow(force)).catch(() => {}); return chain; }   // in order, one at a time
  async function sendNow(force) {
    if (!mine) return;
    const k = keys(), s = k.join(",");   // read when its turn comes: the latest held set, never an older one after a newer
    if (!force && s === lastSent) return;
    const r = await post("/api/v1/live/drive/keys", { hold: k });
    if (r.status === 429) { lastSent = ""; setTimeout(() => send(true), 300); return; }   // said again: a dropped [] must not hold a key
    lastSent = s;
    if (r.status === 401 || r.status === 403) return ended(OVER);
    if (r.status === 200 && Date.now() > renewAt && k.length) {
      renewAt = Date.now() + 60000;
      const n = await post("/api/v1/live/drive/renew", {});
      if (n.status === 200) mine = n.body.session;
    }
    if (r.status === 200) { mine = r.body.session; place(); told(); }
  }
  function ended(why) {
    mine = null; place(); held.clear(); alt = false; clearInterval(repeat); repeat = null;
    pad.hidden = true; dstate.textContent = why; dstate.className = "onair"; loadDrive();
  }
  function startPad() {
    const buttons = [["strafe-left", "Sidestep L"], ["up", "Forward"], ["strafe-right", "Sidestep R"], ["fire", "Fire"],
                     ["left", "Turn L"], ["down", "Back"], ["right", "Turn R"], ["use", "Use"]];
    pad.replaceChildren(...buttons.map(([k, label]) => {
      const b = document.createElement("button"); b.type = "button"; b.textContent = label;
      const on = (e) => { e.preventDefault(); held.add(k); b.className = "on"; send(); };
      const off = (e) => { e.preventDefault(); held.delete(k); b.className = ""; send(); };
      b.addEventListener("pointerdown", on); b.addEventListener("pointerup", off); b.addEventListener("pointerleave", off);
      b.addEventListener("pointercancel", off);
      return b;
    }));
    const stop = document.createElement("button"); stop.type = "button"; stop.textContent = "Let go of the robot";
    stop.addEventListener("click", async () => { await post("/api/v1/live/drive/release", {}); ended("You let go: the robot plays on its own again."); });
    pad.append(stop);
    pad.hidden = false;
    repeat = setInterval(() => { if (held.size) send(true); }, 1000);
  }
  async function take(robot) {
    pick.replaceChildren();
    dstate.textContent = "Asking for a puzzle...";
    try {
      const c = await (await fetch("/api/v1/challenge", { cache: "no-store", credentials: "omit" })).json();
      const nonce = await solve(c.challenge, c.difficulty);
      const r = await post("/api/v1/live/drive", { robot, challenge: c.challenge, nonce });
      if (r.status !== 201) return ended((r.body && r.body.message) || "The page did not give you the robot.");
      mine = r.body.session; renewAt = Date.now() + 60000; lastSent = "";
      dstate.textContent = `You drive ${mine.robot}: it stands still until you press a key. Click here first if your keys do nothing.`; dstate.className = "onair on";
      startPad();
    } catch (_) { ended("The page did not answer; try again."); }
  }
  async function loadDrive() {
    if (mine) return;
    try {
      const s = await (await fetch("/api/v1/live/drive", { cache: "no-store", credentials: "same-origin" })).json();
      dsec.hidden = !s.open;
      if (s.session) { mine = s.session; startPad(); return; }
      pick.replaceChildren(...s.robots.map(rb => {
        const b = document.createElement("button"); b.type = "button";
        const busy = s.busy.includes(rb);
        b.textContent = busy ? `${rb} (someone drives it)` : `Drive ${rb}`; b.disabled = busy;
        b.addEventListener("click", () => take(rb));
        return b;
      }));
    } catch (_) { dsec.hidden = true; }
  }
  document.addEventListener("keydown", (e) => {
    if (!mine) return;
    if (e.key === "Alt") { alt = true; e.preventDefault(); return send(); }
    const k = KEYMAP[e.key]; if (!k) return;
    e.preventDefault(); if (!held.has(k)) { held.add(k); send(); }
  });
  document.addEventListener("keyup", (e) => {
    if (!mine) return;
    if (e.key === "Alt") { alt = false; e.preventDefault(); return send(); }
    const k = KEYMAP[e.key]; if (!k) return;
    e.preventDefault(); held.delete(k); send();
  });
  window.addEventListener("blur", () => { if (mine && (held.size || alt)) { held.clear(); alt = false; send(); } });
  loadDrive();
  setInterval(loadDrive, 15000);
})();
