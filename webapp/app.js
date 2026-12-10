/* Ludo King Tournament — Telegram Mini App client */
(() => {
"use strict";
const tg = window.Telegram && window.Telegram.WebApp;
const CFG = window.CFG || { bot: "", app: "" };
try { tg && tg.ready(); tg && tg.expand(); tg && tg.disableVerticalSwipes && tg.disableVerticalSwipes(); tg && tg.setHeaderColor && tg.setHeaderColor("#f3f7ff"); tg && tg.setBackgroundColor && tg.setBackgroundColor("#eef4ff"); } catch (e) {}
const $ = id => document.getElementById(id);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const esc = s => String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const hap = k => { try { tg && tg.HapticFeedback && (k === "ok" ? tg.HapticFeedback.notificationOccurred("success") : tg.HapticFeedback.impactOccurred(k || "light")); } catch (e) {} };
const initData = (tg && tg.initData) || "";
const startParam = (tg && tg.initDataUnsafe && tg.initDataUnsafe.start_param) || new URLSearchParams(location.search).get("room") || "";

/* ---------------- state ---------------- */
let me = null, st = null, ws = null, skew = 0, retry = 0, busy = false;
const queue = []; let disp = {}; let shownOver = ""; let lastCur = null; let spin = 0;
const MODE = { classic: "Classic", quick: "Quick", onekill: "One Kill" };
const THEMES = {
  classic: { c: ["#e53935", "#2e9e4f", "#f6b800", "#1e6bff"], bg: "#ffffff", cell: "#ffffff", line: "#b9c6e6", frame: "#0b2a6f" },
  neon: { c: ["#ff2d75", "#2dff8a", "#ffe62d", "#2dc8ff"], bg: "#0a0a18", cell: "#14142c", line: "#3b3b7a", frame: "#7a3bff" },
  midnight: { c: ["#ef5350", "#66bb6a", "#ffca28", "#42a5f5"], bg: "#10162b", cell: "#1a2340", line: "#34406b", frame: "#05080f" },
  wood: { c: ["#c0392b", "#2e7d32", "#e0a800", "#1565c0"], bg: "#c8955a", cell: "#f1d9b0", line: "#8a5a2b", frame: "#5a3515" },
  candy: { c: ["#ff5c8a", "#5cd68a", "#ffd15c", "#5cb8ff"], bg: "#fff0f7", cell: "#ffffff", line: "#f3b6d2", frame: "#ff8fb8" },
  royal: { c: ["#d32f2f", "#2e7d32", "#ffb300", "#1565c0"], bg: "#1c1405", cell: "#2b1f08", line: "#a67c00", frame: "#ffc83d" },
};
const DICE = { classic: ["#ffffff", "#1d4ed8"], gold: ["#ffd54a", "#4a3200"], neon: ["#0b1a12", "#2dff8a"], ruby: ["#c62828", "#ffffff"], diamond: ["#bfeaff", "#0a4a7a"] };

/* ---------------- geometry (mirrors bot/board.py) ---------------- */
const START = [0, 13, 26, 39];
const RING = (() => { const c = []; for (let x = 1; x < 6; x++) c.push([x, 6]); for (let y = 5; y >= 0; y--) c.push([6, y]); c.push([7, 0], [8, 0]); for (let y = 1; y < 6; y++) c.push([8, y]); for (let x = 9; x < 15; x++) c.push([x, 6]); c.push([14, 7], [14, 8]); for (let x = 13; x > 8; x--) c.push([x, 8]); for (let y = 9; y < 15; y++) c.push([8, y]); c.push([7, 14], [6, 14]); for (let y = 13; y > 8; y--) c.push([6, y]); for (let x = 5; x >= 0; x--) c.push([x, 8]); c.push([0, 7], [0, 6]); return c; })();
const HOME = [[1, 2, 3, 4, 5].map(x => [x, 7]), [1, 2, 3, 4, 5].map(y => [7, y]), [13, 12, 11, 10, 9].map(x => [x, 7]), [13, 12, 11, 10, 9].map(y => [7, y])];
const YSPOT = [[[1, 1], [4, 1], [1, 4], [4, 4]], [[10, 1], [13, 1], [10, 4], [13, 4]], [[10, 10], [13, 10], [10, 13], [13, 13]], [[1, 10], [4, 10], [1, 13], [4, 13]]];
const YBOX = [[0, 0], [9, 0], [9, 9], [0, 9]];
const FIN = [[6.45, 7.5], [7.5, 6.45], [8.55, 7.5], [7.5, 8.55]];
const CORNER = [[12, 14], [88, 14], [88, 86], [12, 86]];
const ARROWS = [[0, 7, 0], [7, 0, 90], [14, 7, 180], [7, 14, 270]]; // x, y, rotation (deg)
function cellOf(color, pos, i) {
  if (pos === -1) { const [c, r] = YSPOT[color][i]; return [c + .5, r + .5, "y" + color + i]; }
  if (pos <= 50) { const [c, r] = RING[(START[color] + pos) % 52]; return [c + .5, r + .5, "r"]; }
  if (pos <= 55) { const [c, r] = HOME[color][pos - 51]; return [c + .5, r + .5, "h"]; }
  return [FIN[color][0], FIN[color][1], "f"];
}

/* ---------------- board ---------------- */
const SVGNS = "http://www.w3.org/2000/svg";
function el(tag, attrs, parent) { const e = document.createElementNS(SVGNS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (parent) parent.appendChild(e); return e; }
let theme = THEMES.classic, tokEls = {};
function star(svg, cx, cy, r, fill) { const pts = []; for (let i = 0; i < 10; i++) { const a = -Math.PI / 2 + i * Math.PI / 5, rr = i % 2 ? r * .45 : r; pts.push((cx + rr * Math.cos(a)).toFixed(3) + "," + (cy + rr * Math.sin(a)).toFixed(3)); } el("polygon", { points: pts.join(" "), fill, opacity: .85 }, svg); }
function drawBoard() {
  const svg = $("board"); svg.innerHTML = ""; tokEls = {};
  const T = theme, defs = el("defs", {}, svg);
  T.c.forEach((c, i) => {
    const g = el("radialGradient", { id: "g" + i, cx: ".35", cy: ".3", r: ".85" }, defs);
    el("stop", { offset: "0", "stop-color": "#fff" }, g); el("stop", { offset: ".32", "stop-color": c }, g); el("stop", { offset: "1", "stop-color": c, "stop-opacity": ".8" }, g);
    const q = el("linearGradient", { id: "q" + i, x1: "0", y1: "0", x2: "1", y2: "1" }, defs);
    el("stop", { offset: "0", "stop-color": c, "stop-opacity": ".82" }, q); el("stop", { offset: "1", "stop-color": c }, q);
  });
  const gl = el("linearGradient", { id: "gloss", x1: "0", y1: "0", x2: "0", y2: "1" }, defs);
  el("stop", { offset: "0", "stop-color": "#fff", "stop-opacity": ".38" }, gl); el("stop", { offset: ".5", "stop-color": "#fff", "stop-opacity": ".05" }, gl); el("stop", { offset: "1", "stop-color": "#fff", "stop-opacity": "0" }, gl);
  const fr = el("linearGradient", { id: "frame", x1: "0", y1: "0", x2: "1", y2: "1" }, defs);
  el("stop", { offset: "0", "stop-color": T.frame }, fr); el("stop", { offset: "1", "stop-color": T.frame, "stop-opacity": ".82" }, fr);
  el("rect", { x: 0, y: 0, width: 15, height: 15, fill: "url(#frame)" }, svg);
  el("rect", { x: .14, y: .14, width: 14.72, height: 14.72, fill: T.bg, rx: .2 }, svg);
  const act = st ? st.players.map(p => p.color) : [0, 1, 2, 3];
  for (let c = 0; c < 4; c++) {
    const [bx, by] = YBOX[c], on = act.includes(c);
    el("rect", { x: bx, y: by, width: 6, height: 6, fill: "url(#q" + c + ")", opacity: on ? 1 : .4 }, svg);
    el("rect", { x: bx + .7, y: by + .7, width: 4.6, height: 4.6, rx: .7, fill: T.cell, stroke: "#fff", "stroke-width": .06 }, svg);
    YSPOT[c].forEach(([x, y]) => { el("circle", { cx: x + .5, cy: y + .55, r: .62, fill: "#000", opacity: .08 }, svg); el("circle", { cx: x + .5, cy: y + .5, r: .62, fill: T.c[c], "fill-opacity": .22, stroke: T.c[c], "stroke-width": .09 }, svg); });
  }
  RING.forEach(([x, y], i) => {
    const si = START.indexOf(i);
    el("rect", { x, y, width: 1, height: 1, fill: si >= 0 ? T.c[si] : T.cell, stroke: T.line, "stroke-width": .05 }, svg);
    if (i % 13 === 8) star(svg, x + .5, y + .5, .34, T.line);
    if (si >= 0) star(svg, x + .5, y + .5, .3, "#fff");
  });
  HOME.forEach((col, c) => col.forEach(([x, y]) => { el("rect", { x, y, width: 1, height: 1, fill: T.c[c], "fill-opacity": .78, stroke: T.line, "stroke-width": .05 }, svg); }));
  [[[6, 6], [7.5, 7.5], [6, 9]], [[6, 6], [9, 6], [7.5, 7.5]], [[9, 6], [9, 9], [7.5, 7.5]], [[6, 9], [9, 9], [7.5, 7.5]]].forEach((p, c) => el("polygon", { points: p.map(a => a.join(",")).join(" "), fill: "url(#q" + c + ")", stroke: "#fff", "stroke-width": .06 }, svg));
  ARROWS.forEach(([x, y, r], c) => { const g = el("g", { transform: `translate(${x + .5} ${y + .5}) rotate(${r})` }, svg); el("path", { d: "M -.28 -.24 L .3 0 L -.28 .24 L -.12 0 Z", fill: T.c[c] }, g); });
  el("rect", { x: .14, y: .14, width: 14.72, height: 14.72, fill: "url(#gloss)", rx: .2, "pointer-events": "none" }, svg);
  el("g", { id: "toks" }, svg);
  if (st) st.players.forEach(p => { disp[p.color] = disp[p.color] || p.tokens.slice(); });
  buildTokens(); layout();
}
function buildTokens() {
  const g = $("toks"); if (!g || !st) return;
  st.players.forEach(p => { for (let i = 0; i < 4; i++) {
    const t = el("g", { class: "tok" }, g), k = p.color + "-" + i, c = theme.c[p.color];
    el("circle", { class: "ring", r: .5, cx: 0, cy: 0 }, t);
    const s = el("g", { transform: "translate(0 -.04) scale(.98)" }, t);
    el("ellipse", { cx: 0, cy: .36, rx: .31, ry: .1, fill: "#000", opacity: .28 }, s);
    el("ellipse", { cx: 0, cy: .31, rx: .3, ry: .11, fill: c, stroke: "#000", "stroke-opacity": .35, "stroke-width": .03 }, s);
    el("path", { d: "M -.22,.32 C -.2,.05 -.1,-.05 -.08,-.12 L .08,-.12 C .1,-.05 .2,.05 .22,.32 Z", fill: "url(#g" + p.color + ")", stroke: "#000", "stroke-opacity": .35, "stroke-width": .03 }, s);
    el("circle", { cx: 0, cy: -.22, r: .17, fill: "url(#g" + p.color + ")", stroke: "#000", "stroke-opacity": .4, "stroke-width": .03 }, s);
    el("circle", { cx: -.06, cy: -.28, r: .05, fill: "#fff", opacity: .75 }, s);
    const tx = el("text", { x: 0, y: .17, "text-anchor": "middle", "dominant-baseline": "central", fill: "#fff", "font-size": .2, "font-weight": 800, stroke: "#000", "stroke-opacity": .5, "stroke-width": .025, "paint-order": "stroke" }, s); tx.textContent = i + 1;
    t.addEventListener("click", () => onTok(p.color, i)); tokEls[k] = t; } });
}
function layout() {
  if (!st) return;
  const groups = {};
  st.players.forEach(p => (disp[p.color] || []).forEach((pos, i) => { const [x, y, kind] = cellOf(p.color, pos, i), key = kind[0] === "y" ? kind : x + "," + y; (groups[key] = groups[key] || []).push([p.color, i, x, y, kind]); }));
  Object.values(groups).forEach(arr => arr.forEach(([c, i, x, y, kind], k) => {
    const n = arr.length; let ox = 0, oy = 0, s = 1;
    if (n > 1) { const a = 2 * Math.PI * k / n; ox = .2 * Math.cos(a); oy = .2 * Math.sin(a); s = .72; }
    if (kind === "f") s = .5;
    const t = tokEls[c + "-" + i]; if (!t) return;
    t.style.transform = `translate(${x + ox}px,${y + oy}px) scale(${s})`;
  }));
  markMovable();
}
function markMovable() {
  const mine = st && me && st.status === "playing" && st.cur === me.uid && st.phase === "move" && !busy;
  const pl = st && st.players.find(p => p.uid === (me && me.uid));
  Object.entries(tokEls).forEach(([k, t]) => { const [c, i] = k.split("-").map(Number); t.classList.toggle("can", !!(mine && pl && pl.color === c && st.movable.includes(i))); });
}
function onTok(color, i) {
  if (!st || !me || busy) return;
  const pl = st.players.find(p => p.uid === me.uid);
  if (pl && pl.color === color && st.cur === me.uid && st.phase === "move" && st.movable.includes(i)) { hap("medium"); send({ t: "move", tok: i }); }
}

/* ---------------- dice ---------------- */
const PIPS = { 1: [5], 2: [1, 9], 3: [1, 5, 9], 4: [1, 3, 7, 9], 5: [1, 3, 5, 7, 9], 6: [1, 3, 4, 6, 7, 9] };
const ROT = { 1: [0, 0], 2: [0, -90], 3: [-90, 0], 4: [90, 0], 5: [0, 90], 6: [0, 180] };
function buildDice() {
  const c = $("cube"); c.innerHTML = "";
  for (let v = 1; v <= 6; v++) { const f = document.createElement("div"); f.className = "face f" + v; for (let k = 1; k <= 9; k++) { const i = document.createElement("i"); if (!PIPS[v].includes(k)) i.style.visibility = "hidden"; f.appendChild(i); } c.appendChild(f); }
  setDie(1, false);
}
function setDie(v, animate) {
  const c = $("cube"), [ax, ay] = ROT[v];
  if (animate) { spin++; c.style.transition = "transform 1s cubic-bezier(.2,.8,.25,1)"; c.style.transform = `rotateX(${ax - 720 * spin}deg) rotateY(${ay - 720 * spin}deg)`; }
  else { c.style.transition = "none"; c.style.transform = `rotateX(${ax}deg) rotateY(${ay}deg)`; spin = 0; }
}
function applySkins() {
  const d = DICE[(me && me.dice) || "classic"] || DICE.classic, s = $("diceScene").style;
  s.setProperty("--dface", d[0]); s.setProperty("--dpip", d[1]);
  theme = THEMES[(me && me.theme) || "classic"] || THEMES.classic;
}
function placeDice(uid) {
  const r = $("rollBtn"); let slot = null;
  if (uid != null && st && st.status !== "lobby") slot = document.querySelector(`.pc[data-uid="${uid}"] .dslot`);
  (slot || $("diceHold")).appendChild(r);
}

/* ---------------- networking ---------------- */
function wsUrl() { return (location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws"; }
function connect() {
  ws = new WebSocket(wsUrl());
  ws.onopen = () => { retry = 0; ws.send(JSON.stringify({ initData, room: /^[A-Za-z0-9]{5}$/.test(startParam) ? startParam.toUpperCase() : "" })); };
  ws.onmessage = ev => { let m; try { m = JSON.parse(ev.data); } catch (e) { return; } handle(m); };
  ws.onclose = () => { setTimeout(connect, Math.min(4000, 400 * ++retry)); };
}
function send(o) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(o)); else toast("Connecting…"); }
async function api(path, body) { const r = await fetch("/api/" + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ initData, ...(body || {}) }) }); return r.json(); }

function handle(m) {
  switch (m.t) {
    case "hello": me = m.me; applySkins(); renderMe(); if (/^t_/i.test(startParam)) setTimeout(openTours, 400); break;
    case "home": if (m.m) toast(m.m); st = null; queue.length = 0; busy = false; show("home"); break;
    case "err": toast(m.m || "Error"); if (m.home) show("home"); break;
    case "toast": toast(m.m); break;
    case "st": enqueue({ k: "st", st: m.st }); break;
    case "ev": enqueue(m); break;
    case "emoji": bubble(m.uid, m.e, true); Snd.p("pop"); break;
    case "chat": bubble(m.uid, m.x, false); Snd.p("pop"); break;
    case "rematch": send({ t: "join", room: m.code }); break;
    case "match": toast("🏆 Your tournament match is ready!"); Snd.p("turn"); hap("ok"); closeSheet(); send({ t: "join", room: m.code }); break;
    case "tlist": tours = m.items; if (tourOpen) renderTours(); break;
  }
}
function enqueue(m) { queue.push(m); if (!busy) drain(); }
async function drain() {
  busy = true;
  while (queue.length) {
    const m = queue.shift();
    try { if (m.k === "st") applyState(m.st); else await playEvent(m); } catch (e) { console.error(e); }
  }
  busy = false; markMovable(); updateUI();
}
async function playEvent(ev) {
  if (ev.k === "start") { applyState(ev.st); Snd.p("turn"); return; }
  if (ev.k === "dice") {
    st = ev.st; skew = st.ts - Date.now();
    placeDice(ev.uid);
    setDie(ev.v, true); Snd.p("roll"); hap("light");
    setStatusRaw(`${nameOf(ev.uid)} rolled a ${ev.v}`);
    await sleep(1000); Snd.p("land");
    if (ev.res === "nomove") setStatusRaw(`${nameOf(ev.uid)}: ${ev.v} — no moves available`);
    if (ev.res === "triple") { setStatusRaw("6️⃣6️⃣6️⃣ Three sixes — turn cancelled"); Snd.p("deny"); }
    syncDisp(); renderCards(); placeDice(ev.uid); updateUI(true);
    await sleep(ev.res === "moves" ? 150 : 850);
    return;
  }
  if (ev.k === "move") {
    let first = true;
    for (const pos of ev.path) { if (pos === -1) continue; disp[ev.color][ev.tok] = pos; layout(); Snd.p(first && ev.path[0] === -1 ? "out" : "step"); hap("light"); first = false; await sleep(190); }
    Snd.p("land");
    if (ev.cap && ev.cap.length) { Snd.p("capture"); hap("heavy"); for (const c of ev.cap) disp[c.color][c.tok] = -1; layout(); setStatusRaw("⚔️ Token captured!"); await sleep(750); }
    if (ev.fin) { Snd.p("home"); hap("ok"); await sleep(500); }
    applyState(ev.st); if (ev.won) await sleep(900);
    return;
  }
  if (ev.k === "over") { applyState(ev.st); return; }
}
function nameOf(uid) { const p = st && st.players.find(x => x.uid === uid); return p ? p.name.split(" ")[0] : "Player"; }
function syncDisp() { if (!st) return; st.players.forEach(p => disp[p.color] = p.tokens.slice()); layout(); }

/* ---------------- state → UI ---------------- */
function applyState(s) {
  const prev = st; st = s; skew = s.ts - Date.now();
  if (s.status === "lobby") { show("lobby"); renderLobby(); return; }
  if (!prev || prev.code !== s.code || $("game").classList.contains("hidden") || !Object.keys(tokEls).length) { disp = {}; shownOver = shownOver === s.code ? shownOver : ""; show("game"); applySkins(); drawBoard(); buildEmojis(); }
  syncDisp(); renderCards(); updateUI();
  if (s.cur !== lastCur) { lastCur = s.cur; if (s.cur === (me && me.uid) && s.status === "playing") { Snd.p("turn"); hap("medium"); } }
  if (s.status === "finished" && shownOver !== s.code) { shownOver = s.code; showOver(); }
}
const lvlOf = x => Math.floor((x || 0) / 100) + 1;
function renderMe() {
  if (!me) return;
  $("meName").textContent = me.name + (me.premium ? " 💎" : ""); $("coins").textContent = me.coins;
  $("lvlTxt").textContent = "LV " + lvlOf(me.xp); $("xpFill").style.width = ((me.xp || 0) % 100) + "%";
  const u = tg && tg.initDataUnsafe && tg.initDataUnsafe.user, av = $("avatar");
  if (u && u.photo_url) { av.style.backgroundImage = `url(${u.photo_url})`; $("avatarTxt").textContent = ""; } else $("avatarTxt").textContent = (me.name || "?")[0].toUpperCase();
  $("dailyDot").classList.toggle("on", !!me.can_daily);
}
function renderLobby() {
  $("lbCode").textContent = st.code;
  const host = me && st.host === me.uid, box = $("lbPlayers"); box.innerHTML = "";
  for (let i = 0; i < 4; i++) {
    const p = st.players[i], d = document.createElement("div");
    if (!p) { d.className = "pl empty"; d.textContent = "＋ Waiting…"; }
    else { d.className = "pl"; d.innerHTML = `<div class="pa" style="${p.photo ? `background-image:url(${esc(p.photo)})` : ""}">${p.photo ? "" : p.bot ? "🤖" : esc((p.name[0] || "?").toUpperCase())}<i class="${p.online ? "on" : ""}"></i></div><div><div class="pn">${esc(p.name.split(" ")[0])}${p.premium ? " 💎" : ""}</div><small>${p.bot ? "Bot" : p.uid === st.host ? "Host 👑" : "Player"}</small></div>` + (host && p.uid !== me.uid ? `<button class="x" data-k="${p.uid}">✕</button>` : ""); }
    box.appendChild(d);
  }
  box.querySelectorAll(".x").forEach(b => b.onclick = () => send({ t: "kick", uid: Number(b.dataset.k) }));
  const seg = (id, val) => { const s = $(id); s.classList.toggle("ro", !host); s.querySelectorAll("button").forEach(b => b.classList.toggle("on", b.dataset.v === String(val))); };
  seg("segMode", st.mode); seg("segTimer", st.timer); seg("segBet", st.bet);
  $("lbBot").style.display = host ? "" : "none"; $("lbBot").disabled = !!st.bet || st.players.length >= 4;
  $("lbStart").style.display = host ? "" : "none"; $("lbStart").disabled = st.players.length < 2;
}
function panelHTML(p, right) {
  const c = theme.c[p.color], home = p.tokens.filter(t => t === 56).length;
  return `<div class="pc${right ? " r" : ""}${st.cur === p.uid && st.status === "playing" ? " cur" : ""}${p.online ? "" : " off"}" data-uid="${p.uid}" style="--pc:${c}"><div class="avwrap"><svg class="ring" viewBox="0 0 50 50"><circle class="trk" cx="25" cy="25" r="20"/><circle class="prg" cx="25" cy="25" r="20"/></svg><div class="av" style="${p.photo ? `background-image:url(${esc(p.photo)})` : ""}">${p.photo ? "" : p.bot ? "🤖" : esc((p.name[0] || "?").toUpperCase())}</div></div><div class="meta"><div class="n">${esc(p.name.split(" ")[0])}${p.premium ? " 💎" : ""}</div><div class="h">🏠 ${home}/4${p.rank ? " · #" + p.rank : ""}</div></div><div class="dslot"></div></div>`;
}
function renderCards() {
  if (!st) return;
  $("diceHold").appendChild($("rollBtn")); // keep dice alive while panels re-render
  const by = {}; st.players.forEach(p => by[p.color] = p);
  const row = (id, cols) => { $(id).innerHTML = cols.map((c, k) => by[c] ? panelHTML(by[c], k === 1) : "<div></div>").join(""); };
  row("rowTop", [0, 1]); row("rowBot", [3, 2]);
  $("gTitle").innerHTML = `Room <b>${st.code}</b> · ${MODE[st.mode] || st.mode}${st.pot ? " · 🪙" + st.pot : ""}`;
  placeDice(st.status === "playing" ? st.cur : null);
}
function setStatusRaw(t) { $("status").textContent = t; }
function updateUI(keepStatus) {
  if (!st || !me) return;
  const mine = st.status === "playing" && st.cur === me.uid;
  $("rollBtn").classList.toggle("go", mine && st.phase === "roll" && !busy);
  if (!keepStatus && st.status === "playing") setStatusRaw(mine ? (st.phase === "roll" ? "Your turn! Tap the dice 🎲" : "Pick a token 👆") : `${nameOf(st.cur)}'s turn…`);
  markMovable();
}
const CIRC = 125.7;
function tickRing() {
  document.querySelectorAll(".pc .prg").forEach(p => { p.style.strokeDashoffset = CIRC; });
  if (!st || st.status !== "playing" || !st.deadline) return;
  const rem = (st.deadline - (Date.now() + skew)) / 1000, f = Math.max(0, Math.min(1, rem / st.timer));
  const c = document.querySelector(`.pc[data-uid="${st.cur}"] .prg`);
  if (c) { c.style.strokeDashoffset = CIRC * (1 - f); c.style.stroke = rem < 6 ? "#ff3b5c" : ""; }
}
setInterval(tickRing, 200);
setInterval(() => {
  if (!st || st.status !== "playing" || !st.deadline) return;
  const rem = (st.deadline - (Date.now() + skew)) / 1000;
  if (me && st.cur === me.uid && rem > 0 && rem <= 5 && !busy) Snd.p("tick");
}, 1000);

/* ---------------- emoji / chat bubbles ---------------- */
const EM = ["😀", "😂", "😎", "😍", "😡", "😭", "👏", "🔥", "😈", "🎉", "🙏", "💀", "🤯", "🥳", "👍", "😴"];
const QUICK = ["Well played! 👏", "Hurry up ⏰", "Oops 😅", "Great game 🔥", "GG 🤝", "Lucky! 🍀"];
function buildEmojis() {
  $("emojis").innerHTML = ""; $("quick").innerHTML = "";
  EM.forEach(e => { const b = document.createElement("button"); b.textContent = e; b.onclick = () => send({ t: "emoji", e }); $("emojis").appendChild(b); });
  QUICK.forEach(q => { const b = document.createElement("button"); b.textContent = q; b.onclick = () => send({ t: "chat", x: q }); $("quick").appendChild(b); });
}
function bubble(uid, text, isEmoji) {
  if (!st) return; const p = st.players.find(x => x.uid === uid); if (!p) return;
  const b = document.createElement("div"); b.className = "bubble" + (isEmoji ? " em" : ""); b.textContent = text;
  const [x, y] = CORNER[p.color]; b.style.left = x + "%"; b.style.top = y + "%"; b.style.transform = "translate(-50%,-50%)";
  $("bubbles").appendChild(b); setTimeout(() => b.remove(), 2500);
}

/* ---------------- screens, sheets, toast ---------------- */
function show(name) {
  ["home", "lobby", "game"].forEach(s => $(s).classList.toggle("hidden", s !== name));
  document.body.classList.toggle("ingame", name === "game"); document.body.classList.toggle("inlobby", name === "lobby");
  if (name !== "game") $("diceHold").appendChild($("rollBtn"));
  if (name === "home") { $("over").classList.add("hidden"); setNav("home"); api("me").then(m => { if (m && m.uid) { me = m; renderMe(); } }).catch(() => {}); }
}
function setNav(n) { document.querySelectorAll("#nav button").forEach(b => b.classList.toggle("on", b.dataset.n === n)); }
let tt; function toast(t) { const e = $("toast"); e.textContent = t; e.classList.add("show"); clearTimeout(tt); tt = setTimeout(() => e.classList.remove("show"), 2600); }
function sheet(html) { $("sheetContent").innerHTML = html; $("sheet").classList.remove("hidden"); }
function closeSheet() { tourOpen = false; $("sheet").classList.add("hidden"); setNav("home"); }
$("sheetClose").onclick = closeSheet; $("sheet").onclick = e => { if (e.target.id === "sheet") closeSheet(); };

function showOver() {
  const w = st.players.slice().sort((a, b) => a.rank - b.rank), iWon = w[0] && w[0].uid === me.uid;
  const med = ["🥇", "🥈", "🥉", "4️⃣"];
  const rows = w.map((p, i) => `<div class="li"><span class="rank">${med[i]}</span><div class="gr"><b>${p.bot ? "🤖 " : ""}${esc(p.name)}${p.premium ? " 💎" : ""}</b></div>${st.payouts && st.payouts[p.uid] ? `<b>+${st.payouts[p.uid]} 🪙</b>` : ""}</div>`).join("");
  $("over").innerHTML = `<div class="overbox"><div class="big">${iWon ? "🏆" : "🎲"}</div><h2>${iWon ? "YOU WIN!" : "GAME OVER"}</h2><div style="margin:12px 0 0;text-align:left">${rows}</div><div class="btns"><button class="btn primary sm" id="ovRe">Rematch</button><button class="btn glassb sm" id="ovHome">Home</button></div></div>`;
  $("over").classList.remove("hidden");
  $("ovRe").onclick = () => { $("over").classList.add("hidden"); send({ t: "rematch" }); };
  $("ovHome").onclick = () => send({ t: "leave" });
  Snd.p(iWon ? "win" : "lose"); if (iWon) { confetti(); hap("ok"); }
}
function confetti() { const cs = ["#2f6bff", "#38bdf8", "#ffc83d", "#e53935", "#fff"]; for (let i = 0; i < 70; i++) { const c = document.createElement("div"); c.className = "confetti"; c.style.left = Math.random() * 100 + "vw"; c.style.background = cs[i % cs.length]; c.style.animationDuration = 2 + Math.random() * 2.5 + "s"; c.style.animationDelay = Math.random() * .6 + "s"; document.body.appendChild(c); setTimeout(() => c.remove(), 5500); } }

/* ---------------- actions ---------------- */
function inviteLink(code) { return `https://t.me/${CFG.bot}${CFG.app ? "/" + CFG.app : ""}?startapp=${code}`; }
const FULL = "width:100%;justify-content:center;margin-top:12px";
$("btnBots").onclick = () => {
  sheet(`<h3>Play vs Bots</h3><div class="row"><label>Opponents</label><div class="seg" id="sBots"><button data-v="1" class="on">1</button><button data-v="2">2</button><button data-v="3">3</button></div></div><div class="row"><label>Mode</label><div class="seg" id="sMode"><button data-v="classic" class="on">Classic</button><button data-v="quick">Quick</button><button data-v="onekill">One Kill</button></div></div><button class="btn primary" id="sGo" style="${FULL}">Start match</button>`);
  ["sBots", "sMode"].forEach(id => $(id).querySelectorAll("button").forEach(b => b.onclick = () => { $(id).querySelectorAll("button").forEach(x => x.classList.remove("on")); b.classList.add("on"); }));
  $("sGo").onclick = () => { const bots = Number($("sBots").querySelector(".on").dataset.v), mode = $("sMode").querySelector(".on").dataset.v; closeSheet(); send({ t: "create", bots, solo: true, mode }); };
};
$("btnCreate").onclick = () => send({ t: "create" });
$("btnJoin").onclick = () => { sheet(`<h3>Join Room</h3><input id="jc" class="code" maxlength="5" placeholder="ABCDE" autocomplete="off"><button class="btn primary" id="jg" style="${FULL}">Join</button>`); $("jg").onclick = () => { const c = $("jc").value.trim().toUpperCase(); if (c.length === 5) { closeSheet(); send({ t: "join", room: c }); } else toast("Enter the 5-letter code"); }; };
$("lbShare").onclick = () => { const l = inviteLink(st.code), text = "🎲 Let's play Ludo! Room: " + st.code; const u = "https://t.me/share/url?url=" + encodeURIComponent(l) + "&text=" + encodeURIComponent(text); tg && tg.openTelegramLink ? tg.openTelegramLink(u) : window.open(u, "_blank"); };
$("lbCopy").onclick = async () => { try { await navigator.clipboard.writeText(inviteLink(st.code)); toast("Link copied ✅"); } catch (e) { toast(inviteLink(st.code)); } };
$("lbBack").onclick = () => send({ t: "leave" });
$("lbBot").onclick = () => send({ t: "bot" }); $("lbStart").onclick = () => send({ t: "start" });
[["segMode", "mode"], ["segTimer", "timer"], ["segBet", "bet"]].forEach(([id, key]) => $(id).querySelectorAll("button").forEach(b => b.onclick = () => { const v = key === "mode" ? b.dataset.v : Number(b.dataset.v); send({ t: "settings", [key]: v }); Snd.p("pop"); }));
$("rollBtn").onclick = () => { if ($("rollBtn").classList.contains("go")) { hap("medium"); send({ t: "roll" }); } };
$("gBack").onclick = () => { const ok = () => send({ t: "leave" }); if (tg && tg.showConfirm) tg.showConfirm("Leave the game? A bot will take your place.", y => y && ok()); else if (confirm("Leave the game?")) ok(); };

function soundButtons() { ["btnSound", "gSound"].forEach(id => { $(id).classList.toggle("off", !Snd.S.sfx); $(id).onclick = () => { Snd.setSfx(!Snd.S.sfx); soundButtons(); }; }); ["btnMusic", "gMusic"].forEach(id => { $(id).classList.toggle("off", !Snd.S.music); $(id).onclick = () => { Snd.setMusic(!Snd.S.music); soundButtons(); }; }); }

async function claimDaily() {
  const r = await api("daily"); if (r.me) { me = r.me; renderMe(); }
  if (r.ok) { Snd.p("coin"); hap("ok"); toast(`🎁 +${r.amount} coins · 🔥 ${r.streak}-day streak`); } else toast("Daily bonus already claimed 🌙");
}
async function openTop() {
  const r = await api("top"), med = ["🥇", "🥈", "🥉"];
  sheet(`<h3>Leaderboard</h3>` + (r.rows.length ? r.rows.map((u, i) => `<div class="li"><span class="rank">${med[i] || i + 1}</span><div class="gr"><b>${esc(u.name)}${u.premium ? " 💎" : ""}</b><small>${u.wins}W / ${u.games}G</small></div><b>${u.elo}</b></div>`).join("") : "<div class='hint'>No players yet — play the first game!</div>"));
}
function openRules() {
  sheet(`<h3>How to play</h3><div class="li"><div class="ic">🚪</div><div class="gr"><b>Roll a 6 to leave the yard</b><small>Every 6 gives an extra turn · three 6s in a row cancel the turn</small></div></div><div class="li"><div class="ic">⚔️</div><div class="gr"><b>Capture</b><small>Land on an opponent's token to send it back to the yard (extra turn). Stars and colored start squares are safe.</small></div></div><div class="li"><div class="ic">🏁</div><div class="gr"><b>Reach home</b><small>Finish with an exact roll to get an extra turn</small></div></div><div class="li"><div class="ic">🎮</div><div class="gr"><b>Modes</b><small>Classic: full ranking · Quick: first home wins · One Kill: first capture wins</small></div></div><div class="li"><div class="ic">🪙</div><div class="gr"><b>Coins</b><small>Virtual game currency only — no cash value.</small></div></div>`);
}
async function openProfile() {
  const p = await api("me"); me = p; renderMe();
  const wr = p.games ? Math.round(p.wins * 100 / p.games) : 0;
  sheet(`<h3>${esc(p.name)}${p.premium ? " 💎" : ""}</h3><div class="stats"><div class="stat"><b>#${p.rank || "–"}</b><span>Rank</span></div><div class="stat"><b>${p.elo}</b><span>ELO</span></div><div class="stat"><b>${p.wins}</b><span>Wins</span></div><div class="stat"><b>${wr}%</b><span>Win rate</span></div><div class="stat"><b>${p.xp}</b><span>XP · LV ${lvlOf(p.xp)}</span></div><div class="stat"><b>${p.streak}🔥</b><span>Streak</span></div></div><div class="li"><div class="ic">🪙</div><div class="gr"><b>${p.coins} coins</b><small>${p.games} games played</small></div></div><div class="row" style="gap:10px"><button class="btn glassb sm" id="pRules">How to play</button><button class="btn glassb sm" id="pTop">Leaderboard</button></div><div class="row" style="gap:10px"><button class="btn glassb sm" id="pHome">Add to Home Screen</button><button class="btn glassb sm" id="pFull">Fullscreen</button></div>`);
  $("pRules").onclick = openRules; $("pTop").onclick = openTop;
  $("pHome").onclick = () => { try { if (tg && tg.addToHomeScreen) { tg.addToHomeScreen(); } else toast("Update Telegram to use this"); } catch (e) { toast("Not supported on this device"); } };
  $("pFull").onclick = () => { try { if (!tg || !tg.requestFullscreen) return toast("Update Telegram to use this"); if (tg.isFullscreen) tg.exitFullscreen(); else tg.requestFullscreen(); closeSheet(); } catch (e) { toast("Not supported on this device"); } };
}
async function openShop() {
  const [cat, prof] = await Promise.all([api("catalog"), api("me")]); me = prof; renderMe();
  const owned = id => { const it = cat.items.find(x => x.id === id); return (it.price === 0 && !it.premium) || me.owned.includes(id) || (it.premium && me.premium); };
  const eq = id => (id.startsWith("theme") && me.theme === id.split(":")[1]) || (id.startsWith("dice") && me.dice === id.split(":")[1]);
  const item = it => `<div class="li"><div class="ic">${it.icon}</div><div class="gr"><b>${esc(it.name)}${it.premium ? " 💎" : ""}</b><small>${it.premium ? "Telegram Premium" : it.price ? it.price + " 🪙" : "Free"}</small></div>${eq(it.id) ? "<b>✅</b>" : `<button data-i="${it.id}" data-a="${owned(it.id) ? "equip" : "buy"}" class="${owned(it.id) ? "sec" : ""}">${owned(it.id) ? "Equip" : "Buy"}</button>`}</div>`;
  sheet(`<h3>Shop · 🪙 ${me.coins}</h3><div class="sub2">Coin packs · Telegram Stars</div>` + cat.packs.map((p, i) => `<div class="li"><div class="ic">🪙</div><div class="gr"><b>${p.coins} coins</b><small>⭐ ${p.stars} Stars</small></div><button data-p="${i}">Buy</button></div>`).join("") + `<div class="sub2">Board themes</div>` + cat.items.filter(i => i.kind === "theme").map(item).join("") + `<div class="sub2">Dice skins</div>` + cat.items.filter(i => i.kind === "dice").map(item).join(""));
  $("sheetContent").querySelectorAll("button[data-i]").forEach(b => b.onclick = async () => { const r = await api("shop", { act: b.dataset.a, item: b.dataset.i }); toast(r.msg); if (r.me) { me = r.me; applySkins(); renderMe(); Snd.p(r.ok ? "coin" : "deny"); } openShop(); });
  $("sheetContent").querySelectorAll("button[data-p]").forEach(b => b.onclick = async () => { const r = await api("invoice", { pack: Number(b.dataset.p) }); if (r.ok && tg && tg.openInvoice) tg.openInvoice(r.link, s => { if (s === "paid") { toast("Payment received ✅"); setTimeout(openShop, 1200); } }); else toast("Invoices open inside the Telegram app"); });
}

/* ---------------- tournaments ---------------- */
let tours = [], tourOpen = false, tSize = 4, tEntry = 0;
function openTours() { tourOpen = true; renderTours(); send({ t: "tlist" }); }
function renderTours() {
  const li = tours.map(t => `<div class="li"><div class="ic">${t.status === "done" ? "🏁" : "🏆"}</div><div class="gr"><b>#${t.id} · ${t.size} players</b><small>${t.entry ? "🪙 " + t.entry + " · Prize " + t.prize : "Free entry"} · ${t.status === "open" ? t.players.length + "/" + t.size : t.status === "running" ? esc(t.stage) : t.champion ? "👑 " + esc(t.champion) : ""}</small><small>${t.players.map(esc).join(", ")}</small></div>${t.status === "open" ? (t.joined ? `<button class="sec" data-l="${t.id}">Leave</button>` : `<button data-j="${t.id}">Join</button>`) : ""}</div>`).join("") || `<div class="hint">No tournaments yet — create one!</div>`;
  const seg = (id, vals, cur, fmt) => `<div class="seg" id="${id}">${vals.map(v => `<button data-v="${v}" class="${v === cur ? "on" : ""}">${fmt(v)}</button>`).join("")}</div>`;
  sheet(`<h3>Tournaments</h3>${li}<div class="sub2">Create new</div><div class="row"><label>Players</label>${seg("tSz", [4, 8], tSize, v => v)}</div><div class="row"><label>Entry 🪙</label>${seg("tEn", [0, 50, 100, 250, 500, 1000], tEntry, v => v || "Free")}</div><button class="btn primary" id="tNew" style="${FULL}">Create tournament</button><div class="hint">Virtual coins only · 10% of the pool is burned · the champion takes the rest</div>`);
  const c = $("sheetContent");
  c.querySelectorAll("[data-j]").forEach(b => b.onclick = () => send({ t: "tjoin", id: b.dataset.j }));
  c.querySelectorAll("[data-l]").forEach(b => b.onclick = () => send({ t: "tleave", id: b.dataset.l }));
  c.querySelectorAll("#tSz button").forEach(b => b.onclick = () => { tSize = Number(b.dataset.v); renderTours(); });
  c.querySelectorAll("#tEn button").forEach(b => b.onclick = () => { tEntry = Number(b.dataset.v); renderTours(); });
  $("tNew").onclick = () => send({ t: "tcreate", size: tSize, entry: tEntry });
}
$("btnTour").onclick = openTours;
$("btnProfile").onclick = openProfile;
document.querySelectorAll("#nav button").forEach(b => b.onclick = () => {
  const n = b.dataset.n; Snd.p("pop"); hap("light");
  if (n === "home") { closeSheet(); return; }
  setNav(n);
  if (n === "tour") openTours(); else if (n === "daily") claimDaily().then(() => setNav("home")); else if (n === "shop") openShop(); else if (n === "top") openTop();
});

/* ---------------- boot ---------------- */
buildDice(); soundButtons(); applySkins(); connect();
document.addEventListener("visibilitychange", () => { if (!document.hidden && ws && ws.readyState !== 1) connect(); });
window.__ludo = { get st() { return st; }, get me() { return me; }, send };
})();
