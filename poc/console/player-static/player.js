"use strict";
const $ = (id) => document.getElementById(id);
const views = { status: "Status", events: "My events", parties: "Parties", games: "Games I can join" };
let view = "status", timer = null, expiresAt = null, watchTimer = null, watchUrl = null;
// #102: the keys the game takes (the pod checks them again); no console key, no Enter, no letters
const PLAY_KEYS = new Set(["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Control", " ", "Alt", "Shift", ",", ".", "1", "2", "3", "4", "5", "6", "7", "8", "9"]);
let playTimer = null, playUrl = null, playPeer = null;
let lost = false;        // the banner says that a read failed: the next good one clears it, and nothing else on the banner
let deadLink = false;    // this tab's token is not the console's any more: every further try counts against the right one too

function token() {
  const m = location.hash.match(/^#t=([A-Za-z0-9_-]{20,})$/);
  if (m) { try { sessionStorage.setItem("player-token", m[1]); } catch (_) { window.__playerToken = m[1]; }
    history.replaceState(null, "", location.pathname); }
  try { return sessionStorage.getItem("player-token") || window.__playerToken || ""; }
  catch (_) { return window.__playerToken || ""; }
}
const DEAD = "This tab's link has ended, and it has stopped asking. Open the console's new link, here or in another tab (edge-mesh console url).";
async function ask(path, method = "GET", body) {   // every request of the page: with a dead link none leaves it, or it would lock the new one out
  if (deadLink) throw new Error(DEAD);
  const opts = { method, cache: "no-store", credentials: "omit", headers: { Authorization: "Bearer " + token() } };
  if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  const r = await fetch("/api/v1/" + path, opts);
  if (r.status === 401) {
    const d = await r.clone().json().catch(() => null);
    if (d && d.error === "token") { deadLink = true; banner(); }
  }
  return r;
}
async function api(method, path, body) {
  if (deadLink) { banner(DEAD); return { status: 401, data: { error: "token", message: DEAD } }; }
  const r = await ask(path, method, body);
  let data; try { data = await r.json(); } catch (_) { data = { message: "the player console returned no JSON" }; }
  if (r.status === 401 || r.status === 403 || (data && data.error === "locked") || r.status >= 500) { banner(data.message || "the API refused the request"); lost = true; }
  else if (r.ok && lost) banner("");
  return { status: r.status, data };
}
function banner(text) { lost = false; if (deadLink) text = DEAD;   // nothing covers it: this tab asks no more
  $("banner").textContent = text; $("banner").hidden = !text; }
function el(tag, text, cls) { const e = document.createElement(tag); if (text !== undefined && text !== null) e.textContent = String(text); if (cls) e.className = cls; return e; }
function table(rows) {
  if (!Array.isArray(rows) || !rows.length) return el("p", "nothing here", "muted");
  const cols = []; rows.slice(0, 50).forEach((r) => Object.keys(r || {}).forEach((k) => { if (!cols.includes(k) && cols.length < 10) cols.push(k); }));
  const t = el("table"), h = el("tr"); cols.forEach((c) => h.appendChild(el("th", c))); t.appendChild(h);
  rows.slice(0, 100).forEach((r) => { const tr = el("tr"); cols.forEach((c) => { let v = r[c]; if (v && typeof v === "object") v = JSON.stringify(v); tr.appendChild(el("td", v)); }); t.appendChild(tr); });
  const wrap = el("div", null, "scroll"); wrap.appendChild(t); return wrap;
}
function drawStatus(s) {
  expiresAt = s.expires_at;
  const seconds = Math.max(0, expiresAt - Math.floor(Date.now() / 1000));
  const time = `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
  $("summary").textContent = `${s.name} · ${time} left · Nebula ${s.node.nebula} · API ${s.node.api}`;
  const box = $("view"); box.appendChild(el("p", `Namespace: ${s.namespace}`));
  box.appendChild(el("p", `Lease expiry from your token: ${new Date(expiresAt * 1000).toISOString()} (${time} remaining). This is informational; revocation can end access sooner.`));
  box.appendChild(el("p", `Your local connectivity: Nebula ${s.node.nebula}; own namespace API ${s.node.api}; visible workloads ${s.workloads}. This does not report Kubernetes Node Ready.`));
  box.appendChild(el("p", s.node.note, "muted"));
}
function draw(rows) {
  const box = $("view"); box.replaceChildren(el("h2", views[view]));
  if (view === "status") return drawStatus(rows);
  if (view === "events") {
    const items = (rows.items || []).map((e) => ({ type: e.type, reason: e.reason, object: e.involvedObject && `${e.involvedObject.kind}/${e.involvedObject.name}`, message: e.message, time: e.lastTimestamp || e.eventTime }));
    return box.appendChild(table(items));
  }
  if (view === "games") {
    if (!Array.isArray(rows) || !rows.length) return box.appendChild(el("p", "nothing here", "muted"));
    rows.forEach((game) => {
      const card = el("article", null, "game");
      card.appendChild(el("h3", game.own ? "Your own game" : game.peer === "house" ? "The house match (broadcast on the public page)" : `Game with ${game.peer}`));
      card.appendChild(el("p", `${game.status} · ${game.ports || "no ports listed"}`, "muted"));
      const image = el("input"); image.type = "text"; image.placeholder = "localhost/emesh-doom:12.3.0-<12 hex>";
      image.setAttribute("aria-label", `Local Doom image for ${game.peer}`);
      const active = game.status.startsWith("active:");
      const start = el("button", "Watch"); start.disabled = Boolean(game.watching) || !active;
      if (game.watching) start.textContent = active ? "Spectator running" : "Stop orphaned spectator";
      start.addEventListener("click", async () => {
        const r = await api("POST", "actions/watch-start", { peer: game.peer, image: image.value.trim() });
        banner(r.data.message || `HTTP ${r.status}`); if (r.status === 202) { watching(game.peer, card); poll(); }
      });
      const stop = el("button", "Stop watching");
      stop.addEventListener("click", async () => {
        clearTimeout(watchTimer); watchTimer = null;
        const r = await api("POST", "actions/watch-stop", { peer: game.peer });
        banner(r.data.message || `HTTP ${r.status}`); if (r.status === 202) { stopImage(card); poll(); }
      });
      const play = el("button", game.playing ? "Playing" : "Play"); play.disabled = Boolean(game.playing) || !active;
      play.addEventListener("click", async () => {
        const r = await api("POST", "actions/play-start", { peer: game.peer, image: image.value.trim() });
        banner(r.data.message || `HTTP ${r.status}`); if (r.status === 202) poll();
      });
      const leave = el("button", "Leave the game");
      leave.addEventListener("click", async () => {
        stopPlaying();
        const r = await api("POST", "actions/play-stop", { peer: game.peer });
        banner(r.data.message || `HTTP ${r.status}`); if (r.status === 202) poll();
      });
      if (game.own) card.append(image, play, leave);
      else card.append(image, start, stop, play, leave);
      box.appendChild(card);
      if (game.watching && active) watching(game.peer, card);
      if (game.playing && active) playing(game.peer, card);
    });
    return;
  }
  box.appendChild(table(rows));
}
function stopImage(card) {
  if (watchUrl) URL.revokeObjectURL(watchUrl);
  watchUrl = null;
  const old = card && card.querySelector("img"); if (old) old.remove();
}
function watching(peer, card) {
  clearTimeout(watchTimer); stopImage(card);
  const img = el("img"); img.alt = `Live view of ${peer}'s game`; card.appendChild(img);
  const frame = async () => {
    if (view !== "games" || !card.isConnected) return;
    try {
      const r = await ask(`watch/${encodeURIComponent(peer)}/frame`);
      if (r.status === 401 || r.status === 403) { banner("player console access expired or was refused"); return; }
      if (r.status === 404) { stopImage(card); return; }
      if (r.ok) {
        const next = URL.createObjectURL(await r.blob());
        if (watchUrl) URL.revokeObjectURL(watchUrl);
        watchUrl = next; img.src = next;
      }
    } catch (_) { /* retry on the next frame */ }
    watchTimer = setTimeout(frame, 500);
  };
  frame();
}
function stopPlaying() {
  clearTimeout(playTimer); playTimer = null; playPeer = null;
  if (playUrl) URL.revokeObjectURL(playUrl);
  playUrl = null;
}
async function sendKeys(peer, down, up) {
  try {
    await ask(`play/${encodeURIComponent(peer)}/input`, "POST", { down, up });
  } catch (_) { /* a lost key: the next press sends again */ }
}
function playing(peer, card) {   // the game in the tab: frames from your own pod, your keys to it; click the picture to play
  const screen = el("div", null, "screen"); screen.tabIndex = 0;
  screen.setAttribute("aria-label", `Your game in ${peer}'s match: click, then arrows move, Control fires, space opens`);
  const img = el("img"); img.alt = `Your game in ${peer}'s match`;
  const state = el("p", "starting your game client…", "muted");
  screen.append(img, state, el("p", "Click the picture, then: arrows move and turn, Control fires, space opens doors, Alt strafes, Shift runs, 1-7 weapons, 8 and 9 greet robot-a and robot-b.", "muted"));
  card.appendChild(screen);
  const held = new Set();
  const key = (down) => (e) => {
    if (!PLAY_KEYS.has(e.key)) return;
    e.preventDefault();
    if (down && held.has(e.key)) return;   // the browser repeats a held key: the game needs one press
    if (down) held.add(e.key); else held.delete(e.key);
    sendKeys(peer, down ? [e.key] : [], down ? [] : [e.key]);
  };
  screen.addEventListener("keydown", key(true));
  screen.addEventListener("keyup", key(false));
  screen.addEventListener("blur", () => { if (held.size) sendKeys(peer, [], [...held]); held.clear(); });   // never a key stuck down
  if (playPeer === peer && playTimer) return;
  stopPlaying(); playPeer = peer;
  let wait = 100;   // 10 frames a second while it plays; while the client is not ready, ask less and less often (at most every 5 s)
  const frame = async () => {
    if (view !== "games" || playPeer !== peer) return;
    const shown = document.querySelector(".screen img"), said = document.querySelector(".screen p");
    try {
      const r = await ask(`play/${encodeURIComponent(peer)}/frame`);
      if (r.status === 401 || r.status === 403) { banner("player console access expired or was refused"); return; }
      if (r.ok && shown) {
        const next = URL.createObjectURL(await r.blob());
        if (playUrl) URL.revokeObjectURL(playUrl);
        playUrl = next; shown.src = next; wait = 100;
        if (said) said.textContent = "";
      } else {
        let why = "your game client is starting (or its image is not on this machine yet)";
        try { const d = await r.json(); if (d && d.message) why = d.message; } catch (_) { /* keep the default */ }
        if (said) said.textContent = why + " - Leave the game to stop it";
        wait = Math.min(5000, wait * 2);
      }
    } catch (_) { wait = Math.min(5000, wait * 2); }
    playTimer = setTimeout(frame, wait);
  };
  frame();
}
async function poll() {
  clearTimeout(timer);
  try {
    if (view === "games" && playPeer && document.querySelector(".screen")) return;   // playing: a redraw would take the keyboard away
    const r = await api("GET", view);
    if (view === "status" && r.status === 200) draw(r.data);
    else if (view !== "status" && r.status === 200) draw(r.data);
    else if (r.status !== 200) { const box = $("view"); box.replaceChildren(el("p", r.data.message || `HTTP ${r.status}`, "error")); }
  } catch (e) { banner("the player console did not answer: " + e.message); lost = true; }
  finally { if (!deadLink) timer = setTimeout(poll, 5000); }
}
async function showHostVerbs() {
  const r = await api("GET", "verbs"); if (r.status !== 200 || !Array.isArray(r.data)) return;
  const box = $("hostverbs");
  r.data.filter((v) => !v.allowed).forEach((v) => { const b = el("button", `${v.verb} — host only`); b.disabled = true; b.title = v.why || "not available to the player role"; box.appendChild(b); });
}
async function action(verb, peer, ports, nick) {
  const body = {};
  if (peer !== undefined && peer !== "") body.peer = peer;
  if (ports !== undefined && ports !== "") body.ports = ports;
  if (nick !== undefined && nick !== "") body.nick = nick;
  const r = await api("POST", "actions/" + verb, body);
  if (r.status !== 202) return banner((r.data && r.data.message) || `HTTP ${r.status}`);
  banner(r.data.message || "done"); poll();
}
document.addEventListener("DOMContentLoaded", () => {
  token();
  if (!token()) banner("No console token: run edge-mesh console and open the one-time link it prints.");
  $("tabs").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-view]"); if (!b) return;
    clearTimeout(watchTimer); watchTimer = null; stopImage($("view")); stopPlaying();
    view = b.dataset.view; $("tabs").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b))); poll();
  });
  $("invite").addEventListener("click", () => action("party-invite", $("peer").value.trim(), $("ports").value.trim()));
  $("accept").addEventListener("click", () => action("party-accept", $("peer").value.trim(), $("ports").value.trim()));
  $("leave").addEventListener("click", () => action("party-leave", $("peer").value.trim()));
  $("leaveall").addEventListener("click", () => action("party-leave", ""));
  $("housejoin").addEventListener("click", () => action("party-accept", "house", "", $("housenick").value.trim()));   // L8; #120: a nickname
  $("houseleave").addEventListener("click", () => action("party-leave", "house"));
  showHostVerbs(); poll();
});

// #210, #227: the talk with the agent that plays for this person, plus live takeover of doom-agent under a pod control lease
let agentShown = "", agentPod = false, agentDriving = false, agentFrameTimer = null, agentFrameUrl = null, agentKeyLine = Promise.resolve();
const AGENT_KEYMAP = { KeyW: "forward", ArrowUp: "forward", KeyS: "back", ArrowDown: "back", KeyA: "side-left", KeyD: "side-right",
  ArrowLeft: "left", ArrowRight: "right", KeyQ: "left", KeyE: "right", Space: "fire", KeyF: "use", Enter: "use",
  ShiftLeft: "run", ShiftRight: "run", Digit1: "weapon-1", Digit2: "weapon-2", Digit3: "weapon-3", Digit4: "weapon-4",
  Digit5: "weapon-5", Digit6: "weapon-6", Digit7: "weapon-7" };
const agentHeld = new Map();
function stopAgentFrames() {
  clearTimeout(agentFrameTimer); agentFrameTimer = null;
  if (agentFrameUrl) { URL.revokeObjectURL(agentFrameUrl); agentFrameUrl = null; }
}
function startAgentFrames() {
  if (agentFrameTimer) return;
  const tick = async () => {
    if (!agentPod || deadLink) { stopAgentFrames(); return; }
    let wait = 700;
    try {
      const r = await ask("agent/frame");
      if (r.status === 200) {
        const next = URL.createObjectURL(await r.blob());
        if (agentFrameUrl) URL.revokeObjectURL(agentFrameUrl);
        agentFrameUrl = next; $("agentimg").src = next; wait = 100;
      } else if (r.status === 404) { stopAgentFrames(); return; }
    } catch (_) { /* retry */ }
    agentFrameTimer = setTimeout(tick, wait);
  };
  tick();
}
function sendAgentKeys() {
  const hold = [...new Set(agentHeld.values())];
  agentKeyLine = agentKeyLine.then(() => ask("agent/keys", "POST", { hold })).catch(() => {});
}
async function agentPicture(name, into) {
  let r; try { r = await ask("agent/picture/" + name); } catch (_) { return; }
  if (!r.ok) return;
  const img = el("img"); img.alt = "the player's screen"; img.width = 320; img.src = URL.createObjectURL(await r.blob());
  img.addEventListener("load", () => URL.revokeObjectURL(img.src)); into.append(img);
}
async function pollAgent() {
  if (deadLink) return;
  let r; try { r = await api("GET", "agent"); } catch (_) { return; }
  if (r.status !== 200) return;
  agentPod = Boolean(r.data.pod);
  agentDriving = agentPod && r.data.controller === "human";
  $("agenttake").hidden = !agentPod;
  $("agenttake").textContent = agentDriving ? "Give back to the agent" : "Take over (I play)";
  $("agentscreen").hidden = !agentPod;
  $("agenthelp").textContent = agentDriving
    ? "You hold the control lease; the agent's orders are paused. Click the picture, then W A S D move, arrows/Q/E turn, Space fires, F uses/respawns, Shift runs, 1-7 weapons."
    : "Live view of doom-agent. Press Take over (I play) or write 'stop, I'll drive' to take the controls.";
  if (agentPod) startAgentFrames(); else { stopAgentFrames(); agentHeld.clear(); }
  $("agentstate").textContent = agentDriving
    ? "You hold the controls: the agent does nothing and spends zero tokens until you hand it back."
    : r.data.running ? "Your agent is playing: what you write reaches it in a second (say 'stop, I'll drive' or press Take over)."
    : agentPod ? "Your doom-agent pod is running: take over below, or run edge-mesh agent talk on this machine."
    : "No agent plays for you now. Start one on this machine: edge-mesh agent start, then edge-mesh agent talk (docs/AGENTS.md).";
  $("agentsend").disabled = $("agentphoto").disabled = !r.data.running;
  const now = JSON.stringify(r.data.talk); if (now === agentShown) return; agentShown = now;
  $("agenttalk").replaceChildren(...r.data.talk.slice(-20).map((m) => {
    const p = el("p", `${m.who === "you" ? "You" : "Agent"}: ${m.text}`); if (m.picture) agentPicture(m.picture, p); return p; }));
}
async function toAgent(text) { const r = await api("POST", "agent", { text }); banner(r.status === 202 ? "" : r.data.message || "not sent"); pollAgent(); return r.status === 202; }
$("agentform").addEventListener("submit", async (e) => { e.preventDefault(); const t = $("agenttext").value.trim(); if (t && await toAgent(t)) $("agenttext").value = ""; });
$("agentphoto").addEventListener("click", () => toAgent("/photo"));
$("agenttake").addEventListener("click", async () => {
  const next = agentDriving ? "agent" : "human";
  if (next === "agent" && agentHeld.size) { agentHeld.clear(); sendAgentKeys(); }
  const r = await api("POST", "agent/lease", { controller: next });
  banner(r.status === 200 ? "" : (r.data && r.data.message) || `HTTP ${r.status}`);
  pollAgent();
});
$("agentscreen").addEventListener("keydown", (e) => {
  const k = AGENT_KEYMAP[e.code];
  if (!agentDriving || !k || e.ctrlKey || e.metaKey || e.altKey) return;
  e.preventDefault();
  if (!agentHeld.has(e.code)) { agentHeld.set(e.code, k); sendAgentKeys(); }
});
$("agentscreen").addEventListener("keyup", (e) => {
  if (agentHeld.delete(e.code)) { e.preventDefault(); sendAgentKeys(); }
});
$("agentscreen").addEventListener("blur", () => {
  if (agentHeld.size) { agentHeld.clear(); sendAgentKeys(); }
});
setInterval(() => { if (agentDriving && agentHeld.size) sendAgentKeys(); }, 500);
setInterval(pollAgent, 1500); pollAgent();
window.addEventListener("hashchange", (e) => {   // the new link pasted into this same tab: begin again, with nothing of the old link in flight
  if (!/#t=[A-Za-z0-9_-]{20,}$/.test(e.newURL)) return;   // from the event, and back into the address: a request may have taken it already
  deadLink = true;   // no request until it goes, or it would take the link again
  history.replaceState(null, "", e.newURL); location.reload();
});
