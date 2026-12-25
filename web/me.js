/* Bonrein · personal tracker. Screens: Home, Money, Invest, Plan (+ Pro = the IB suite).
   Money arrives from the server as integer paise and is only formatted here, never added up in floating point
   (totals come from the server). No inline handlers (strict CSP); every value from the server is escaped. */
"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const S = { status: null, hide: false, theme: localStorage.getItem("bonrein.me.theme") || "dark",  // black and gold, like the rest of Bonrein
            screen: "home", data: {}, accounts: [], cats: [], idle: 600, lastInput: Date.now() };
const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;

/* ------------------------------------------------------------------ server */
class Locked extends Error {}
async function req(method, url, body, isForm) {
  const opt = { method, credentials: "same-origin", headers: {} };
  if (method !== "GET") opt.headers["X-Bonrein"] = "1";
  if (body !== undefined) {
    if (isForm) opt.body = body;
    else { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  }
  const r = await fetch(url, opt);
  if (r.status === 401 && !url.includes("/login/") && !url.includes("/setup/")) { showGate(); throw new Locked("Locked"); }
  if (!r.ok) {
    let msg = r.status + " " + r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : (j.detail || []).map((d) => d.msg).join("; ") || msg; } catch {}
    throw new Error(msg);
  }
  const ct = r.headers.get("content-type") || "";
  return ct.includes("json") ? r.json() : r.text();
}
const get = (u) => req("GET", u);
const post = (u, b) => req("POST", u, b);

/* ------------------------------------------------------------------ formatting (paise in, text out) */
function groupIN(n) {                       // 12345678 -> "1,23,45,678"
  const s = String(n);
  if (s.length <= 3) return s;
  const head = s.slice(0, -3), tail = s.slice(-3);
  return head.replace(/\B(?=(\d{2})+(?!\d))/g, ",") + "," + tail;
}
function rs(paise, opts = {}) {
  if (paise == null) return "—";
  if (S.hide && !opts.show) return `<span class="amt" aria-label="hidden amount">₹ ••••••</span>`;
  const neg = paise < 0, a = Math.abs(Math.round(paise));
  const r = Math.floor(a / 100), p = String(a % 100).padStart(2, "0");
  const body = opts.whole ? `₹${groupIN(Math.round(a / 100))}` : `₹${groupIN(r)}.${p}`;
  return `<span class="amt">${neg ? "−" : ""}${body}</span>`;
}
function axisTicks(lo, hi) {                // round-number ticks (paise) whose labels all differ
  /* 1, 2, 2.5 or 5 x 10^k rupees, about 3-5 lines. When the span is under 0.1 lakh the short form
     (₹15.7 L) would repeat on every line, so the labels fall back to whole grouped rupees. */
  const span = Math.max((hi - lo) / 100, 1), raw = span / 4, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) * 100;
  const vals = []; for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-6; v += step) vals.push(Math.round(v));
  const short = (v, d) => { const a = Math.abs(v) / 100, s = v < 0 ? "−" : "";
    if (a >= 1e7) return `${s}₹${(a / 1e7).toFixed(d)} Cr`; if (a >= 1e5) return `${s}₹${(a / 1e5).toFixed(d)} L`;
    if (a >= 1e3) return `${s}₹${(a / 1e3).toFixed(d)} K`; return `${s}₹${a.toFixed(0)}`; };
  let labels = null;
  for (const d of [0, 1, 2]) { const ls = vals.map((v) => short(v, d)); if (new Set(ls).size === ls.length) { labels = ls; break; } }
  if (!labels) labels = vals.map((v) => `${v < 0 ? "−" : ""}₹${groupIN(Math.round(Math.abs(v) / 100))}`);
  return vals.map((v, i) => ({ v, label: labels[i] }));
}
function chg(paise, opts = {}) {            // arrows and signs, never colour alone
  if (paise == null) return "";
  if (S.hide) return `<span class="chg flat">${paise > 0 ? "▲ up" : paise < 0 ? "▼ down" : "■ no change"}</span>`;
  const cls = paise > 0 ? "up" : paise < 0 ? "down" : "flat";
  const arrow = paise > 0 ? "▲" : paise < 0 ? "▼" : "■";
  const sign = paise > 0 ? "+" : paise < 0 ? "−" : "";
  const a = Math.abs(paise);
  const txt = opts.whole ? `₹${groupIN(Math.round(a / 100))}` : `₹${groupIN(Math.floor(a / 100))}.${String(a % 100).padStart(2, "0")}`;
  return `<span class="chg ${cls}"><span aria-hidden="true">${arrow}</span> ${sign}${txt}${opts.pct != null ? ` (${sign}${Math.abs(opts.pct * 100).toFixed(1)}%)` : ""}</span>`;
}
function pctTxt(x) { const s = x > 0 ? "+" : x < 0 ? "−" : ""; return `${s}${Math.abs(x * 100).toFixed(1)}%`; }
const FRESH_CLS = { Live: "live", Delayed: "delayed", "End of day": "eod", Stale: "stale", "No data": "nodata", "Your entry": "own" };
function fresh(f) {
  if (!f) return "";
  const tip = [f.display, f.source ? "Source: " + f.source : "", f.note || ""].filter(Boolean).join(" · ");
  return `<span class="fresh ${FRESH_CLS[f.label] || "eod"}" title="${esc(tip)}">${esc(f.display || f.label)}</span>`;
}
// today's date on this device: toISOString() is UTC, which in India is still yesterday until 5:30 am
const localDay = (d = new Date()) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const dfmt = (s) => { try { return new Date(s.length <= 10 ? s + "T00:00:00" : s).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }); } catch { return s; } };
const mfmt = (s) => { try { return new Date(s + "T00:00:00").toLocaleDateString("en-IN", { month: "short", year: "numeric" }); } catch { return s; } };
function ago(when) {   // ISO text, or a Unix time in seconds (sessions) - a bare number is never read as milliseconds
  const t = typeof when === "number" ? (when < 1e12 ? when * 1000 : when) : new Date(when).getTime();
  const s = (Date.now() - t) / 1000;
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))} min ago`;
  if (s < 86400 * 2) return `${Math.round(s / 3600)} hours ago`;
  return `${Math.round(s / 86400)} days ago`;
}
/* Line icons from icons.svg (no emoji): ICON.warn, ICON.check, ... */
const ICON = new Proxy({}, { get: (_, n) => `<svg class="i" aria-hidden="true"><use href="/static/icons.svg#${String(n)}"/></svg>` });
function toast(html, ms = 3200) {
  const t = $("#toast"); t.innerHTML = html; t.classList.add("show");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove("show"), ms);
}
const skel = (h = 120) => `<div class="sk" style="height:${h}px"></div>`;

/* ------------------------------------------------------------------ theme, hide, lock, idle */
function applyTheme() { document.documentElement.dataset.theme = S.theme; }
$("#theme-btn").addEventListener("click", () => { S.theme = S.theme === "dark" ? "light" : "dark"; localStorage.setItem("bonrein.me.theme", S.theme); applyTheme(); render(); });
$("#hide-btn").addEventListener("click", toggleHide);
async function toggleHide() {
  S.hide = !S.hide;
  $("#hide-btn").setAttribute("aria-pressed", String(S.hide));
  $("#hide-btn").innerHTML = S.hide ? ICON["eye-off"] : ICON.eye;
  $("#hide-btn").title = S.hide ? "Show amounts (H)" : "Hide amounts (H)";
  render();
  try { await post("/api/me/prefs", { hide_amounts: S.hide }); } catch {}
}
$("#lock-btn").addEventListener("click", lockNow);
async function lockNow() { try { await post("/api/me/lock"); } catch {} S.data = {}; showGate(); }
["pointerdown", "keydown", "wheel", "touchstart"].forEach((e) => addEventListener(e, () => (S.lastInput = Date.now()), { passive: true }));
setInterval(() => { if (S.status?.unlocked && Date.now() - S.lastInput > S.idle * 1000) { lockNow(); toast("Locked after a quiet spell. Your data is safe."); } }, 15000);
addEventListener("keydown", (e) => {
  if (e.target.closest("input, textarea, select") || e.ctrlKey || e.metaKey || e.altKey || !S.status?.unlocked) return;
  if (e.key === "h" || e.key === "H") toggleHide();
  else if (e.key === "l" || e.key === "L") lockNow();
  else if (e.key === "n" || e.key === "N") { e.preventDefault(); location.hash = "#/money"; setTimeout(() => $("#qa-amt")?.focus(), 80); }
  else if ("1234".includes(e.key)) location.hash = "#/" + ["home", "money", "invest", "plan"][+e.key - 1];
});

/* ------------------------------------------------------------------ boot + routing */
async function boot() {
  applyTheme();
  try { S.status = await get("/api/me/status"); }
  catch (e) { $("#main").innerHTML = errorCard("Can't reach Bonrein", "The Bonrein server isn't answering. Start it with run.bat, then reload this page.", e); return; }
  S.idle = S.status.idle_lock_seconds || 600;
  if (!S.status.unlocked) return showGate();
  await enterApp();
}
async function enterApp() {
  $("#tabs").hidden = false; $("#hide-btn").hidden = false; $("#lock-btn").hidden = false;
  try { const p = await get("/api/me/prefs"); S.hide = !!p.hide_amounts; S.idle = p.idle_lock_seconds || S.idle; } catch {}
  $("#hide-btn").setAttribute("aria-pressed", String(S.hide)); $("#hide-btn").innerHTML = S.hide ? ICON["eye-off"] : ICON.eye;
  S.status.unlocked = true;
  flushQueue();
  route();
}
addEventListener("hashchange", () => S.status?.unlocked && route());
function route() {
  const s = (location.hash.replace(/^#\/?/, "") || "home").split("?")[0];
  S.screen = ["home", "money", "invest", "plan"].includes(s) ? s : "home";
  $$("#tabs a").forEach((a) => (a.dataset.s === S.screen ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  document.title = { home: "Home", money: "Money", invest: "Invest", plan: "Plan" }[S.screen] + " · Bonrein";
  load(S.screen);
}
function refreshLive(screen, url, put, key) {
  const before = key(screen === "home" ? S.data.home : S.data.holdings);
  get(url).then((d) => {
    if (S.screen !== screen || key(d) === before) return;      // moved on, or nothing changed: no redraw
    put(d); render();
  }).catch(() => {});                                            // the cached values stay, labelled with their age
}
async function load(screen, quiet) {
  const main = $("#main");
  if (!quiet) main.innerHTML = `<div class="screen">${skel(90)}<div class="grid" style="margin-top:18px"><div class="c8">${skel(300)}</div><div class="c4">${skel(300)}</div></div></div>`;
  try {
    // Home and Invest first show what is cached on this computer (instant, each value labelled with its age), then
    // ask the price feeds. Waiting for the feeds first left a blank skeleton for as long as Yahoo was slow.
    if (screen === "home") {
      S.data.home = await get("/api/me/home?offline=1");
      if (navigator.onLine) refreshLive(screen, "/api/me/home", (d) => (S.data.home = d), (d) => JSON.stringify(d.net_worth.items.map((i) => [i.value_paise, i.fresh.label])));
    }
    if (screen === "money") {
      const [b, a, t, s, c] = await Promise.all([get("/api/me/budget"), get("/api/me/accounts"), get("/api/me/transactions?limit=300"), get("/api/me/subscriptions"), get("/api/me/categories")]);
      Object.assign(S.data, { budget: b, txns: t, subs: s }); S.accounts = a; S.cats = c;
    }
    if (screen === "invest") {
      const [h, a, acc, pol] = await Promise.all([get("/api/me/holdings?offline=1"), get("/api/me/assets"), get("/api/me/accounts"), get("/api/me/policies")]);
      Object.assign(S.data, { holdings: h, assets: a, policies: pol }); S.accounts = acc;
      if (navigator.onLine) refreshLive(screen, "/api/me/holdings", (d) => (S.data.holdings = d), (d) => JSON.stringify(d));
      S.data.stress = S.data.stress || {};
    }
    if (screen === "plan") {
      const [g, j, p, d, l] = await Promise.all([get("/api/me/goals"), get("/api/me/journal"), get("/api/me/prefs"), get("/api/me/devices"), get("/api/me/access-log")]);
      Object.assign(S.data, { goals: g, journal: j, prefs: p, devices: d, log: l });
    }
    if (screen === S.screen) render();
  } catch (e) {
    if (e instanceof Locked) return;
    main.innerHTML = errorCard("This screen couldn't load", "Nothing was lost. Check that Bonrein is still running and try again.", e, true);
    $("#retry")?.addEventListener("click", () => load(screen));
  }
}
function render() {
  if (!S.status?.unlocked) return;
  const f = { home: renderHome, money: renderMoney, invest: renderInvest, plan: renderPlan }[S.screen];
  if (f && (S.screen !== "home" || S.data.home)) f();
}
function errorCard(title, body, e, retry) {
  return `<div class="card empty" role="alert"><div class="ill" aria-hidden="true">${ICON.warn}</div><b>${esc(title)}</b><p>${esc(body)}</p>
    <p><small>${esc(e?.message || "")}</small></p>${retry ? `<button id="retry" class="btn solid" type="button">Try again</button>` : ""}</div>`;
}

/* ------------------------------------------------------------------ charts (SVG, drawn here) */
function lineChart(el, pts, o = {}) {
  /* pts: [{x: "YYYY-MM-DD", y: paise}] ; o: {base, low, draw, label(x,y)} */
  if (!pts.length) { el.innerHTML = ""; return; }
  const W = el.clientWidth || 640, H = el.clientHeight || 260, R = 14, T = 14, B = 28;
  const xs = pts.map((p) => new Date(p.x + "T00:00:00").getTime()), ys = pts.map((p) => p.y);
  let y0 = Math.min(...ys, o.base ?? Infinity), y1 = Math.max(...ys, o.base ?? -Infinity);
  if (y0 === y1) { y0 -= Math.abs(y0) * 0.05 + 100; y1 += Math.abs(y1) * 0.05 + 100; }
  // the axis spans at least 2% of the value: fitted tightly, a Rs 108 dip on Rs 15.7 lakh filled the chart like a crash
  const minSpan = Math.abs((y0 + y1) / 2) * 0.02;
  if (y1 - y0 < minSpan) { const m = (y0 + y1) / 2; y0 = m - minSpan / 2; y1 = m + minSpan / 2; }
  const pad = (y1 - y0) * 0.08; y0 -= pad; y1 += pad;
  const ticks = axisTicks(y0, y1);
  const L = Math.max(56, 14 + 7 * Math.max(...ticks.map((t) => (S.hide ? 4 : t.label.length))));
  const x0 = Math.min(...xs), x1 = Math.max(...xs) === x0 ? x0 + 1 : Math.max(...xs);
  const X = (t) => L + (t - x0) / (x1 - x0) * (W - L - R), Y = (v) => T + (1 - (v - y0) / (y1 - y0)) * (H - T - B);
  const d = pts.map((p, i) => `${i ? "L" : "M"}${X(xs[i]).toFixed(1)},${Y(p.y).toFixed(1)}`).join("");
  // x labels sit on real recorded days: the midpoint of 20 and 23 Dec was labelled "22 Dec", a day with no point
  // and they print the recorded date string: new Date(t).toISOString() turned midnight IST into the previous UTC day,
  // so every label in India was one day early ("Today" showed as yesterday)
  const iMid = xs.reduce((b, x, k) => (Math.abs(x - (x0 + x1) / 2) < Math.abs(xs[b] - (x0 + x1) / 2) ? k : b), 0);
  const xt = [0, iMid, xs.length - 1].filter((k, i, a) => i !== 1 || (xs[k] !== xs[a[0]] && xs[k] !== xs[a[2]]));
  let len = 0; for (let i = 1; i < pts.length; i++) len += Math.hypot(X(xs[i]) - X(xs[i - 1]), Y(ys[i]) - Y(ys[i - 1]));
  const lowI = o.low ? ys.indexOf(Math.min(...ys)) : -1;
  el.setAttribute("viewBox", `0 0 ${W} ${H}`);
  el.innerHTML = `
    ${ticks.map(({ v, label }) => `<line class="grid-l" x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}"/><text x="${L - 8}" y="${Y(v) + 4}" text-anchor="end">${esc(S.hide ? "₹ ••" : label)}</text>`).join("")}
    ${xt.map((k, i) => `<text x="${X(xs[k])}" y="${H - 8}" text-anchor="${i === 0 ? "start" : i === xt.length - 1 ? "end" : "middle"}">${esc((x1 - x0 < 62 * 86400e3 ? dfmt : mfmt)(pts[k].x.slice(0, 10)))}</text>`).join("")}
    ${o.base != null ? `<line class="base" x1="${L}" x2="${W - R}" y1="${Y(o.base)}" y2="${Y(o.base)}"/>` : ""}
    <path class="area" d="${d}L${X(xs[xs.length - 1])},${H - B}L${X(xs[0])},${H - B}Z" opacity="${o.draw && !REDUCED ? 0 : 1}"><animate attributeName="opacity" from="0" to="1" begin="${o.draw && !REDUCED ? "0.9s" : "0s"}" dur="0.4s" fill="freeze"/></path>
    <path class="ln ${o.draw && !REDUCED ? "draw" : ""}" style="--len:${len.toFixed(0)}" d="${d}"/>
    ${lowI >= 0 ? `<circle class="low" cx="${X(xs[lowI])}" cy="${Y(ys[lowI])}" r="5"/>` : ""}
    <circle class="dot" cx="${X(xs[xs.length - 1])}" cy="${Y(ys[ys.length - 1])}" r="6"/>
    <line class="hair" x1="0" x2="0" y1="${T}" y2="${H - B}" visibility="hidden"/>
    <rect x="${L}" y="0" width="${W - L - R}" height="${H}" fill="transparent" class="hit"/>`;
  const hair = $(".hair", el), tip = o.tip;
  const move = (ev) => {
    const r = el.getBoundingClientRect(), px = (ev.touches ? ev.touches[0].clientX : ev.clientX) - r.left;
    const t = x0 + (px * W / r.width - L) / (W - L - R) * (x1 - x0);
    let i = 0, best = Infinity; xs.forEach((x, k) => { const dd = Math.abs(x - t); if (dd < best) { best = dd; i = k; } });
    hair.setAttribute("x1", X(xs[i])); hair.setAttribute("x2", X(xs[i])); hair.setAttribute("visibility", "visible");
    if (tip) tip.innerHTML = o.label ? o.label(pts[i], i) : `${dfmt(pts[i].x)}: ${rs(pts[i].y, { whole: true })}`;
  };
  const hit = $(".hit", el);
  hit.addEventListener("pointermove", move); hit.addEventListener("touchmove", move, { passive: true });
  hit.addEventListener("pointerleave", () => { hair.setAttribute("visibility", "hidden"); if (tip && o.rest) tip.innerHTML = o.rest; });
}

/* ------------------------------------------------------------------ HOME */
function renderHome() {
  // one point per day (the last visit that day): several visits in one day made a vertical spike labelled "Dec 2026" three times
  const days = Object.values(Object.fromEntries((S.data.home.history || []).map((p) => [p.at.slice(0, 10), { x: p.at.slice(0, 10), y: p.total_paise }])));
  const h = S.data.home, nw = h.net_worth;
  if (h.empty) return renderOnboarding();
  const since = h.since;
  const sinceTxt = since
    ? `${chg(since.change_paise, { whole: true })} <span class="quiet">since you last looked, ${esc(ago(since.since))}</span>`
    : `<span class="quiet">First look today. Next time you'll see what changed since now.</span>`;
  const movers = since && since.movers.length ? `<ul class="lst">${since.movers.map((m) => `<li><span class="nm">${esc(m.name)}</span><span class="v">${chg(m.change_paise)}</span></li>`).join("")}</ul>` : "";
  const impacts = h.goals.filter((g) => g.impact);
  const r = Math.abs(nw.total_paise) / 100;
  $("#main").innerHTML = `<div class="screen">
    <section class="hero" aria-label="Net worth">
      <div><div class="lbl">Net worth ${fresh({ label: nw.worst_freshness === "Your entry" ? "Your entry" : nw.worst_freshness, display: freshSummary(nw) })}</div>
        <div class="big" id="nw-big"><span class="mark-accent">${S.hide ? "₹ ••••••" : (nw.total_paise < 0 ? "−" : "") + "₹" + groupIN(Math.floor(r))}</span>${S.hide ? "" : `<span class="paise">.${String(Math.abs(nw.total_paise) % 100).padStart(2, "0")}</span>`}</div></div>
      <div class="since">${sinceTxt}<br><small>You own ${rs(nw.assets_paise, { whole: true })} · you owe ${rs(-nw.liabilities_paise, { whole: true })}</small></div>
    </section>
    ${nw.has_unpriced ? `<p class="note warn" role="note">Some holdings have no price right now and are counted at what you paid. They're marked "No price" below.</p>` : ""}
    <div class="grid">
      <section class="card c8" aria-label="Net worth over time"><div class="card-h"><h2>Your net worth over time</h2><small>${days.length} day${days.length === 1 ? "" : "s"} recorded</small></div>
        ${days.length >= 2 ? `<svg class="chart" id="nw-chart" role="img" aria-label="Line chart of net worth at each visit"></svg><div class="chart-tip" id="nw-tip"></div>`
          : `<div class="empty"><div class="ill" aria-hidden="true">${ICON.markets}</div><b>Your line starts today</b>Each day you open Bonrein adds a point. Come back tomorrow to see the first change.</div>`}
      </section>
      <section class="card c4" aria-label="Goals"><div class="card-h"><h2>Goals</h2><a href="#/plan">Plan →</a></div>
        ${impacts.length ? impacts.map((g) => `<p class="note"><b>${esc(g.impact.sentence)}</b><br><small>${chg(g.impact.change_paise, { whole: true })} of the money set aside for it</small></p>`).join("") : ""}
        ${h.goals.length ? `<ul class="lst">${h.goals.slice(0, 4).map(goalLine).join("")}</ul>` : `<div class="empty"><b>No goals yet</b>Add a house, a car or an emergency fund in <a href="#/plan">Plan</a> to see how each market move shifts it.</div>`}
        ${movers ? `<h3 style="margin-top:14px">Moved most since last look</h3>${movers}` : ""}
      </section>
      <section class="card c8" aria-label="Everything you own and owe">
        ${nw.groups.map((g) => `<div class="grp-h"><span>${esc(g.group)}</span><span class="num">${rs(g.value_paise)}</span></div>
          <ul class="lst">${g.items.map(itemLine).join("")}</ul>`).join("")}
      </section>
      <section class="card c4" aria-label="Subscriptions">
        <h2>Repeating charges</h2>
        ${h.subscriptions.count ? `<p><span class="num" style="font-size:22px;font-weight:800">${rs(h.subscriptions.yearly_paise, { whole: true })}</span> <span class="quiet">a year across ${h.subscriptions.count}${h.subscriptions.count > h.subscriptions.next.length ? ` · next ${h.subscriptions.next.length} below, all on Money` : ""}</span></p>
          <ul class="lst">${h.subscriptions.next.map((s) => `<li><span class="nm">${esc(s.merchant)}</span><span class="v">${rs(s.amount_paise)}</span><span class="sub">${esc(s.every)} · next about ${esc(dfmt(s.next))}</span></li>`).join("")}</ul>`
          : `<p class="quiet">None found yet. They appear after three charges from the same place.</p>`}
      </section>
    </div></div>`;
  if (days.length >= 2) {
    const pts = days;
    const tip = $("#nw-tip");
    const rest = `Today ${rs(nw.total_paise, { whole: true })}. Hover or drag across the chart to see each day.`;
    tip.innerHTML = rest;
    lineChart($("#nw-chart"), pts, { draw: !S.homeDrawn, tip, rest });     // draws in once; a live refresh just updates
    S.homeDrawn = true;
  }
}
const KIND_WORDS = { bank: "bank", cash: "cash", card: "credit card", demat: "shares (demat account)", gold: "gold", mf: "mutual funds", loan: "loan" };
function freshSummary(nw) {
  const labels = nw.items.map((i) => i.fresh.label);
  const c = (l) => labels.filter((x) => x === l).length;
  if (c("No data") || c("Stale")) return `${c("No data") + c("Stale")} item${c("No data") + c("Stale") > 1 ? "s" : ""} not current`;
  // the header agrees with the badges: when every market price says "Market closed", so does the summary
  const quoted = nw.items.filter((i) => ["Live", "Delayed"].includes(i.fresh.label));
  if (quoted.length && quoted.every((i) => /^market closed/i.test(i.fresh.display || ""))) return "Markets closed · last prices";
  if (c("Live")) return "Live prices";
  if (c("Delayed")) return "Prices delayed ~15 min";
  if (c("End of day")) return "End-of-day values";
  return "Your entries";
}
function itemLine(i) {
  // each piece is its own flex item: a bare " · " text node wrapped alone and hung at a line end on phones
  const gain = i.gain_paise != null ? `<span>${chg(i.gain_paise, { whole: true })} vs cost</span>` : "";
  return `<li><span class="nm">${esc(i.name)}</span><span class="v ${i.value_paise < 0 ? "neg" : ""}">${rs(i.value_paise)}</span>
    <span class="sub">${fresh(i.fresh)}${gain}${i.fresh.note ? `<span>${esc(i.fresh.note)}</span>` : ""}</span></li>`;
}
function goalLine(g) {
  const pct = Math.round(g.progress * 100);
  const when = g.months === 0 ? "Reached" : g.months == null ? "Not reachable at this pace" : `${mfmt(g.eta)} · ${g.months} month${g.months === 1 ? "" : "s"}`;
  const track = g.on_track === false ? ` · <b class="neg">${ICON.warn} ${g.months_late} month${g.months_late === 1 ? "" : "s"} late</b>` : g.on_track ? " · " + ICON.check + " on track" : "";
  return `<li><span class="nm">${esc(g.name)}</span><span class="v">${pct}%</span>
    <span class="sub" style="display:block;width:100%"><span class="bar" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100" aria-label="${esc(g.name)} progress"><i style="width:${pct}%"></i></span>
    ${esc(when)}${track}</span></li>`;
}
function renderOnboarding() {
  $("#main").innerHTML = `<div class="screen grid">
    <section class="card c7"><h1 style="font-size:28px;margin-bottom:6px">Let's put your money in one place</h1>
      <p class="quiet">Start with one account. A bank statement (CSV, Excel or PDF) or a mutual fund CAS fills it in for you. Nothing leaves this computer.</p>
      <form id="first-acc" class="row" autocomplete="off">
        <label class="f">Kind<select name="kind">${acctKinds()}</select></label>
        <label class="f" style="flex:1">Name<input name="name" required maxlength="60" placeholder="e.g. HDFC Savings"></label>
        <label class="f">Balance today (₹)<input name="opening" inputmode="decimal" placeholder="0" value="0"></label>
        <button class="btn primary" type="submit">Add account</button>
      </form>
      <p class="quiet" style="margin-top:14px"><small>You can import a statement into it next. Importing the same file twice never creates duplicates.</small></p>
    </section>
    <section class="card c5"><h2>What you'll see</h2><ul class="trust">
      <li>Your net worth, with how fresh each number is</li><li>What changed since you last looked</li>
      <li>Your goals and how each market move shifts them</li><li>Your portfolio replayed through 2008 and 2020</li></ul></section></div>`;
  $("#first-acc").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.target));
    try { await post("/api/me/accounts", f); toast("Account added. Import a statement into it on the Money screen."); location.hash = "#/money"; }
    catch (err) { toast(ICON.warn + " " + esc(err.message)); }
  });
}
const acctKinds = (sel) => [["bank", "Bank account"], ["cash", "Cash"], ["card", "Credit card"], ["loan", "Loan"], ["demat", "Demat / broker"], ["mf", "Mutual fund folio"],
  ["fd", "Fixed deposit"], ["ppf", "PPF"], ["epf", "EPF"], ["nps", "NPS"], ["gold", "Gold"], ["insurance", "Insurance"], ["other", "Other"]]
  .map(([v, n]) => `<option value="${v}" ${v === sel ? "selected" : ""}>${n}</option>`).join("");

/* ------------------------------------------------------------------ MONEY */
function renderMoney() {
  const b = S.data.budget, accs = S.accounts.filter((a) => !["demat", "mf"].includes(a.kind));
  const free = b.free_paise;
  const maxBar = Math.max(1, ...b.lines.map((l) => Math.max(l.usual_paise, l.spent_paise)));
  const today = localDay();
  $("#main").innerHTML = `<div class="screen">
    <section class="hero" aria-label="Money left to plan this month">
      <div><div class="lbl">Free to plan in ${esc(b.month)}</div>
        <div class="big"><span class="mark-accent">${S.hide ? "₹ ••••••" : (free < 0 ? "−" : "") + "₹" + groupIN(Math.round(Math.abs(free) / 100))}</span></div></div>
      <div class="since quiet">Expected income ${rs(b.expected_income_paise, { whole: true })} − usual spending ${rs(Math.max(b.usual_paise, b.spent_paise), { whole: true })}${b.premiums_due_paise ? ` − premiums due ${rs(b.premiums_due_paise, { whole: true })}` : ""}<br>
        <small>${b.days_left} day${b.days_left === 1 ? "" : "s"} left · based on ${b.months_of_history} full month${b.months_of_history === 1 ? "" : "s"} of history</small></div>
    </section>
    <section class="card c12" aria-label="Quick add" style="margin-bottom:18px">
      <form id="qa" autocomplete="off">
        <div class="pm seg" role="group" aria-label="Money in or out"><button type="button" data-s="-1" aria-pressed="true">Spent</button><button type="button" data-s="1" aria-pressed="false">Received</button></div>
        <input id="qa-amt" class="amt-in" name="amount" inputmode="decimal" placeholder="₹ 0" aria-label="Amount in rupees" required>
        <input class="desc" name="description" placeholder="What for? e.g. Groceries at DMart" maxlength="200" aria-label="Description" list="qa-desc">
        <select name="account_id" aria-label="Account">${accs.map((a) => `<option value="${a.id}">${esc(a.name)}</option>`).join("") || `<option value="">Add an account first</option>`}</select>
        <input type="date" name="date" value="${today}" max="${today}" aria-label="Date">
        <button class="btn primary" type="submit">Add <span class="kbd">Enter</span></button>
      </form>
      <datalist id="qa-desc">${[...new Set(S.data.txns.map((t) => t.description).filter(Boolean))].slice(0, 40).map((d) => `<option value="${esc(d)}">`).join("")}</datalist>
      <small class="quiet" id="qa-hint">Press <span class="kbd">N</span> anywhere to jump here. Works offline: entries wait on this device, encrypted, until Bonrein is reachable.</small>
    </section>
    <div class="grid">
      <section class="card c7" aria-label="This month by category"><div class="card-h"><h2>This month, planned forward</h2><small><span aria-hidden="true">▮</span> spent · <span aria-hidden="true">┆</span> usual</small></div>
        ${b.lines.length ? `<ul class="lst">${b.lines.map((l) => `<li><span class="nm">${esc(l.category)}</span><span class="v">${rs(l.spent_paise, { whole: true })} <small class="quiet">${l.usual_paise ? `of ${rs(l.usual_paise, { whole: true })}` : "new this month"}</small></span>
          <span class="sub" style="display:block;width:100%"><span class="bar ${l.over ? "over" : ""}" style="position:relative" role="img" aria-label="${esc(l.category)}: spent ${l.over ? "more than" : "within"} the usual"><i style="width:${(l.spent_paise / maxBar * 100).toFixed(1)}%"></i>
          ${l.usual_paise ? `<b style="position:absolute;top:-3px;bottom:-3px;width:2px;background:var(--ink);left:${(l.usual_paise / maxBar * 100).toFixed(1)}%"></b>` : ""}</span>
          ${l.over ? `<b class="neg">▲ ${rs(l.spent_paise - l.usual_paise, { whole: true })} over usual</b>` : l.left_paise ? `${rs(l.left_paise, { whole: true })} likely still to go` : "done for the month"}</span></li>`).join("")}</ul>`
          : `<div class="empty"><b>No spending yet</b>Import a statement or add a few entries above.</div>`}
        ${b.premiums_due?.length ? `<p class="note">Insurance premiums due before month end (already taken out of free to plan): ${b.premiums_due.map((p) => `${esc(p.name)} ${rs(p.amount_paise, { whole: true })} (${esc(dfmt(p.date))})`).join(" · ")}</p>` : ""}
        ${b.upcoming_subscriptions.length ? `<p class="note">Due before month end: ${b.upcoming_subscriptions.map((s) => `${esc(s.merchant)} ${rs(s.amount_paise, { whole: true })} (~${esc(dfmt(s.next))})`).join(" · ")}</p>` : ""}
      </section>
      <section class="card c5" aria-label="Accounts"><div class="card-h"><h2>Accounts</h2><button class="btn sm" type="button" id="add-acc">+ Account</button></div>
        <ul class="lst">${S.accounts.map((a) => `<li><span class="nm">${esc(a.name)}${a.mask ? ` <small>••${esc(a.mask)}</small>` : ""}</span>${["demat", "gold", "mf"].includes(a.kind) && !a.balance_paise
            ? `<span class="v"><a href="#/invest">Holdings on Invest →</a></span>`        // was ₹0.00 beside a ₹2 lakh gold bond
            : `<span class="v ${a.balance_paise < 0 ? "neg" : ""}">${rs(a.balance_paise)}</span>`}
          <span class="sub">${esc(KIND_WORDS[a.kind] || a.kind)} · <label class="btn sm" style="cursor:pointer">Import statement<input type="file" class="imp sr" data-a="${a.id}" accept=".csv,.xls,.xlsx,.pdf,.txt"></label></span></li>`).join("") || `<li class="quiet">No accounts yet.</li>`}</ul>
        <p class="quiet"><small>CSV, Excel and PDF statements from Indian banks and cards, and CAMS/KFintech CAS for mutual funds. Same file twice = no duplicates.</small></p>
      </section>
      <section class="card c12" aria-label="Transactions"><div class="card-h"><h2>Transactions</h2><input id="tq" type="search" placeholder="Search" aria-label="Search transactions" style="max-width:260px"></div>
        <div class="scroll"><table class="t"><thead><tr><th class="hide-s">Date</th><th>Description</th><th class="hide-s">Account</th><th>Category</th><th class="r">Amount</th><th><span class="sr">Delete</span></th></tr></thead>
        <tbody id="tbody"></tbody></table></div><button class="btn" type="button" id="tx-more" hidden style="margin-top:10px;width:100%">Show more</button></section>
      <section class="card c12" aria-label="Repeating charges"><h2>Repeating charges</h2>
        ${S.data.subs.length ? `<div class="scroll"><table class="t"><thead><tr><th>From</th><th class="hide-s">How often</th><th class="r">Each time</th><th class="r">A year</th><th class="hide-s">Next (about)</th></tr></thead><tbody>
          ${S.data.subs.map((s) => `<tr><td>${esc(s.merchant)}<small class="show-s quiet">${esc(s.every)} · next about ${esc(dfmt(s.next))}</small></td><td class="hide-s">${esc(s.every)}</td><td class="r">${rs(s.amount_paise)}</td><td class="r">${rs(s.yearly_paise, { whole: true })}</td><td class="hide-s">${esc(dfmt(s.next))}</td></tr>`).join("")}</tbody></table></div>`
          : `<p class="quiet">None found yet. A charge shows here after it repeats three times at a steady interval.</p>`}</section>
    </div></div>`;
  drawTxns();
  $("#tq").addEventListener("input", () => { S.txShow = 25; drawTxns(); });
  $("#tx-more").addEventListener("click", () => { S.txShow += 50; drawTxns(); });
  drawTxns();
  wireQuickAdd();
  $("#add-acc").addEventListener("click", addAccountDialog);
  $$(".imp").forEach((inp) => inp.addEventListener("change", () => importFile(inp)));
}
function drawTxns() {
  const q = ($("#tq")?.value || "").toLowerCase();
  const name = Object.fromEntries(S.accounts.map((a) => [a.id, a.name]));
  const all = S.data.txns.filter((t) => !q || (t.description || "").toLowerCase().includes(q) || (t.category || "").toLowerCase().includes(q));
  S.txShow = S.txShow || 25;
  const rows = all.slice(0, S.txShow);
  const more = $("#tx-more");
  if (more) { more.hidden = all.length <= S.txShow; more.textContent = `Show more (${all.length - S.txShow} left)`; }
  $("#tbody").innerHTML = rows.map((t) => `<tr data-id="${t.id}"><td class="num hide-s">${esc(dfmt(t.date))}</td><td>${esc(t.description)}<small class="show-s quiet num">${esc(dfmt(t.date))}</small></td><td class="hide-s quiet">${esc(name[t.account_id] || "")}</td>
    <td><select class="cat" aria-label="Category">${(S.cats.includes(t.category || "Other") ? S.cats : [...S.cats, t.category]).map((c) => `<option ${c === (t.category || "Other") ? "selected" : ""}>${esc(c)}</option>`).join("")}</select></td>
    <td class="r ${t.amount_paise < 0 ? "" : ""}">${t.amount_paise < 0 ? "−" : "+"}${rs(Math.abs(t.amount_paise))}</td>
    <td><button class="btn ghost sm del" type="button" aria-label="Delete this transaction" title="Delete">${ICON.x}</button></td></tr>`).join("")
    || `<tr><td colspan="6" class="quiet">${q ? "Nothing matches." : "No transactions yet."}</td></tr>`;
  $$("#tbody .cat").forEach((s) => s.addEventListener("change", async () => {
    const id = s.closest("tr").dataset.id;
    try { await req("PATCH", `/api/me/transactions/${id}`, { category: s.value }); const t = S.data.txns.find((x) => String(x.id) === id); if (t) t.category = s.value; toast("Category saved"); }
    catch (e) { toast(ICON.warn + " " + esc(e.message)); }
  }));
  $$("#tbody .del").forEach((b) => b.addEventListener("click", async () => {
    const tr = b.closest("tr"), id = tr.dataset.id;
    if (!confirm("Delete this transaction?")) return;
    try { await req("DELETE", `/api/me/transactions/${id}`); S.data.txns = S.data.txns.filter((x) => String(x.id) !== id); tr.remove(); toast("Deleted"); load("money", true); }
    catch (e) { toast(ICON.warn + " " + esc(e.message)); }
  }));
}
function wireQuickAdd() {
  const f = $("#qa");
  let sign = -1;
  $$(".pm button", f).forEach((b) => b.addEventListener("click", () => { sign = +b.dataset.s; $$(".pm button", f).forEach((x) => x.setAttribute("aria-pressed", String(x === b))); }));
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(f));
    const amt = String(d.amount).replace(/[₹,\s]/g, "");
    if (!/^\d+(\.\d{1,2})?$/.test(amt) || +amt === 0) { toast(ICON.warn + " Type an amount like 250 or 1,299.50"); $("#qa-amt").focus(); return; }
    if (!d.account_id) { toast(ICON.warn + " Add an account first"); return; }
    const body = { account_id: +d.account_id, date: d.date, amount: (sign < 0 ? "-" : "") + amt, description: d.description || "" };
    try {
      await post("/api/me/transactions", body);
      toast(`Added ${sign < 0 ? "−" : "+"}₹${esc(amt)}`);
    } catch (err) {
      if (err instanceof Locked) return;
      if (err instanceof TypeError || !navigator.onLine) { await enqueue(body); toast("Saved on this device. It will be added when Bonrein is reachable."); }
      else { toast(ICON.warn + " " + esc(err.message)); return; }
    }
    f.reset(); $("#qa [name=date]").value = localDay(); $("#qa-amt").focus();
    load("money", true);
  });
}
async function importFile(inp) {
  const file = inp.files[0]; if (!file) return;
  const fd = new FormData(); fd.append("file", file);
  toast(`Reading ${esc(file.name)}…`, 10000);
  try {
    let r;
    try { r = await req("POST", `/api/me/import/${inp.dataset.a}`, fd, true); }
    catch (e) {
      if (/password/i.test(e.message)) {
        const pw = prompt("This file is password-protected. Type its password (used once, never stored):");
        if (!pw) throw e;
        fd.append("password", pw); r = await req("POST", `/api/me/import/${inp.dataset.a}`, fd, true);
      } else throw e;
    }
    toast(`${r.added} added · ${r.skipped_duplicates} already there${r.holdings ? ` · ${r.holdings} funds` : ""}${r.warnings.length ? " · " + esc(r.warnings[0]) : ""}`, 6000);
    load(S.screen, true);
  } catch (e) { if (!(e instanceof Locked)) toast(ICON.warn + " " + esc(e.message), 6000); }
  inp.value = "";
}
function addAccountDialog() {
  const d = $("#dlg");
  d.innerHTML = `<form method="dialog" id="acc-f" class="grid" style="grid-template-columns:1fr;gap:12px"><h2>Add an account</h2>
    <label class="f">Kind<select name="kind">${acctKinds()}</select></label>
    <label class="f">Name<input name="name" required maxlength="60" placeholder="e.g. SBI Savings"></label>
    <label class="f">Bank or provider (optional)<input name="institution" maxlength="60"></label>
    <label class="f">Last 4 digits (optional)<input name="mask" maxlength="4" inputmode="numeric" pattern="\\d{0,4}" placeholder="1234"></label>
    <label class="f">Balance before the first transaction you'll add (₹)<input name="opening" value="0" inputmode="decimal"></label>
    <div class="row"><button class="btn primary" value="ok">Add</button><button class="btn ghost" value="cancel" formnovalidate>Cancel</button></div></form>`;
  d.showModal();
  $("#acc-f").addEventListener("submit", async (e) => {
    if (e.submitter?.value !== "ok") return;
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.target)); if (!f.mask) delete f.mask; if (!f.institution) delete f.institution;
    try { await post("/api/me/accounts", f); d.close(); toast("Account added"); load(S.screen, true); } catch (err) { toast(ICON.warn + " " + esc(err.message)); }
  });
}

/* offline queue: entries typed while the server is unreachable wait in IndexedDB, encrypted with a
   non-extractable AES-GCM key that only this browser profile can use. */
function idb() {
  return new Promise((ok, no) => {
    const r = indexedDB.open("bonrein-queue", 1);
    r.onupgradeneeded = () => { r.result.createObjectStore("keys"); r.result.createObjectStore("q", { autoIncrement: true }); };
    r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error);
  });
}
const tx = (db, store, mode, fn) => new Promise((ok, no) => { const t = db.transaction(store, mode); const res = fn(t.objectStore(store)); t.oncomplete = () => ok(res?.result ?? res); t.onerror = () => no(t.error); });
async function qkey(db) {
  let k = await tx(db, "keys", "readonly", (s) => s.get("k"));
  if (!k) { k = await crypto.subtle.generateKey({ name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]); await tx(db, "keys", "readwrite", (s) => s.put(k, "k")); }
  return k;
}
async function enqueue(obj) {
  const db = await idb(), k = await qkey(db), iv = crypto.getRandomValues(new Uint8Array(12));
  const data = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, k, new TextEncoder().encode(JSON.stringify(obj)));
  await tx(db, "q", "readwrite", (s) => s.add({ iv, data }));
}
async function flushQueue() {
  let db; try { db = await idb(); } catch { return; }
  const keys = await tx(db, "q", "readonly", (s) => s.getAllKeys());
  if (!keys?.length) return;
  const k = await qkey(db); let n = 0;
  for (const id of keys) {
    const row = await tx(db, "q", "readonly", (s) => s.get(id));
    try {
      const obj = JSON.parse(new TextDecoder().decode(await crypto.subtle.decrypt({ name: "AES-GCM", iv: row.iv }, k, row.data)));
      await post("/api/me/transactions", obj);
      await tx(db, "q", "readwrite", (s) => s.delete(id)); n++;
    } catch (e) { if (e instanceof TypeError || e instanceof Locked) break; }
  }
  if (n) { toast(`${n} entr${n === 1 ? "y" : "ies"} saved while offline ${n === 1 ? "was" : "were"} added`); if (S.screen === "money") load("money", true); }
}
addEventListener("online", () => { document.body.classList.remove("is-offline"); if (S.status?.unlocked) flushQueue(); });
addEventListener("offline", () => document.body.classList.add("is-offline"));
if (!navigator.onLine) document.body.classList.add("is-offline");
setInterval(() => S.status?.unlocked && flushQueue(), 30000);

/* ------------------------------------------------------------------ INVEST */
function renderInvest() {
  const hs = S.data.holdings, a = S.data.assets;
  const total = hs.reduce((s, h) => s + h.value_paise, 0);          // display only; server totals are the reference
  const cost = hs.reduce((s, h) => s + (h.cost_paise || 0), 0), withCost = hs.every((h) => h.cost_paise);
  const cls = {}; hs.forEach((h) => (cls[h.asset_class || "equity"] = (cls[h.asset_class || "equity"] || 0) + h.value_paise));
  const sc = S.data.stressName || "2008";
  const demats = S.accounts.filter((x) => ["demat", "mf", "gold"].includes(x.kind));
  $("#main").innerHTML = `<div class="screen">
    <section class="hero" aria-label="Investments"><div><div class="lbl">Investments</div>
      <div class="big"><span class="mark-accent">${S.hide ? "₹ ••••••" : "₹" + groupIN(Math.round(total / 100))}</span></div></div>
      <div class="since">${withCost && cost ? `${chg(total - cost, { whole: true, pct: (total - cost) / cost })} <span class="quiet">vs what you paid</span>` : `<span class="quiet">Add what you paid to see your gain.</span>`}</div></section>
    <div class="grid">
      <section class="card c8" aria-label="Stress replay"><div class="card-h"><h2>If a crash happened today: your net worth</h2>
        <div class="seg" role="group" aria-label="Scenario">${["2008", "2020"].map((k) => `<button type="button" data-sc="${k}" aria-pressed="${k === sc}">${k === "2008" ? "2008 crash" : "2020 Covid"}</button>`).join("")}</div></div>
        <div id="stress-sum" class="since" aria-live="polite">${skel(40)}</div>
        <svg class="chart" id="stress-chart" role="img" aria-label="Your portfolio value through the crash, week by week"></svg>
        <div class="row" style="justify-content:space-between"><div class="chart-tip" id="stress-tip"></div><button class="btn sm" type="button" id="replay">↻ Replay</button></div>
        <p class="quiet"><small id="stress-src"></small></p></section>
      <section class="card c4" aria-label="Investment mix"><h2>Investment mix</h2>
        ${total ? `<ul class="lst">${Object.entries(cls).sort((x, y) => y[1] - x[1]).map(([k, v]) => `<li><span class="nm">${esc({ equity: "Shares & equity funds", debt: "Debt funds", gold: "Gold" }[k] || k)}</span><span class="v">${(v / total * 100).toFixed(0)}%</span>
          <span class="sub" style="display:block;width:100%"><span class="bar"><i style="width:${(v / total * 100).toFixed(1)}%"></i></span></span></li>`).join("")}</ul>` : `<p class="quiet">Add a holding to see your mix.</p>`}</section>
      <section class="card c12" aria-label="Holdings"><div class="card-h"><h2>Holdings</h2><button class="btn sm" type="button" id="add-h" ${demats.length ? "" : "disabled title='Add a demat, mutual fund or gold account first'"}>+ Holding</button></div>
        ${hs.length ? `<div class="scroll"><table class="t"><thead><tr><th>Name</th><th class="r hide-s">Units</th><th class="r hide-s">Price</th><th class="hide-s">Freshness</th><th class="r">Value</th><th class="r hide-s">Gain</th><th><span class="sr">Remove</span></th></tr></thead><tbody>
          ${hs.map((h) => `<tr><td>${esc(h.name)}${h.symbol && h.symbol !== h.name ? `<br><small class="quiet">${esc(h.symbol)}</small>` : ""}<span class="show-s">${fresh(h.fresh)}</span></td><td class="r hide-s num">${esc(h.units)}</td>
            <td class="r num hide-s">${h.price ? (S.hide ? "••" : "₹" + esc(Number(h.price).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }))) : "—"}</td><td class="hide-s">${fresh(h.fresh)}</td>
            <td class="r">${rs(h.value_paise)}</td><td class="r hide-s">${h.gain_paise != null ? chg(h.gain_paise, { whole: true }) : "—"}</td>
            <td><button class="btn ghost sm rm-h" data-id="${esc(h.key.slice(1))}" type="button" aria-label="Remove ${esc(h.name)}">${ICON.x}</button></td></tr>`).join("")}</tbody></table></div>`
          : `<div class="empty"><div class="ill" aria-hidden="true">${ICON.pie}</div><b>No holdings yet</b>Import a mutual fund CAS on the Money screen, or add shares here.</div>`}</section>
      <section class="card c6" aria-label="Deposits and other assets"><div class="card-h"><h2>Deposits, PPF, EPF & other assets</h2><button class="btn sm" type="button" id="add-as">+ Asset</button></div>
        <ul class="lst">${a.assets.map((x) => `<li><span class="nm">${esc(x.name)}</span><span class="v">${rs(x.now_paise ?? x.value_paise)}</span><span class="sub">${esc(x.kind.toUpperCase())}${x.rate_pct ? ` · ${x.rate_pct}%` : ""}${x.maturity ? ` · matures ${esc(dfmt(x.maturity))}` : ""} · ${x.now_note ? `${rs(x.value_paise, { whole: true })} entered ${esc(dfmt(x.as_of))}, ${esc(x.now_note.replace(/ since .*/, ""))}` : `entered ${esc(dfmt(x.as_of))}`} <button class="btn ghost sm rm" data-t="assets" data-id="${x.id}" type="button" aria-label="Remove ${esc(x.name)}">${ICON.x}</button></span></li>`).join("") || `<li class="quiet">None yet.</li>`}</ul></section>
      <section class="card c6" aria-label="Loans"><div class="card-h"><h2>Loans</h2><button class="btn sm" type="button" id="add-li">+ Loan</button></div>
        <ul class="lst">${a.liabilities.map((x) => `<li><span class="nm">${esc(x.name)}</span><span class="v neg">${rs(-x.outstanding_paise)}</span><span class="sub">${x.rate_pct ? `${x.rate_pct}% · ` : ""}${x.emi_paise ? `EMI ${rs(x.emi_paise)} · ` : ""}entered ${esc(dfmt(x.as_of))} <button class="btn ghost sm rm" data-t="liabilities" data-id="${x.id}" type="button" aria-label="Remove ${esc(x.name)}">${ICON.x}</button></span></li>`).join("") || `<li class="quiet">None. Nice.</li>`}</ul></section>
      ${insuranceCard(S.data.policies)}
    </div></div>`;
  $$("[data-sc]").forEach((b) => b.addEventListener("click", () => { S.data.stressName = b.dataset.sc; $$("[data-sc]").forEach((x) => x.setAttribute("aria-pressed", String(x === b))); drawStress(true); }));
  $("#replay").addEventListener("click", () => drawStress(true));
  $("#add-h").addEventListener("click", () => holdingDialog(demats));
  $("#add-as").addEventListener("click", assetDialog);
  $("#add-li").addEventListener("click", loanDialog);
  $("#add-pol").addEventListener("click", policyDialog);
  $$(".rm-h").forEach((b) => b.addEventListener("click", async () => { if (!confirm("Remove this holding?")) return; try { await req("DELETE", `/api/me/holdings/${b.dataset.id}`); load("invest", true); } catch (e) { toast(ICON.warn + " " + esc(e.message)); } }));
  $$(".rm").forEach((b) => b.addEventListener("click", async () => { if (!confirm("Remove it?")) return; try { await req("DELETE", `/api/me/${b.dataset.t}/${b.dataset.id}`); load("invest", true); } catch (e) { toast(ICON.warn + " " + esc(e.message)); } }));
  drawStress(true);
}
async function drawStress(animate) {
  const name = S.data.stressName || "2008";
  let r = S.data.stress[name];
  try { if (!r) r = S.data.stress[name] = await get(`/api/me/stress/${name}?offline=${navigator.onLine ? 0 : 1}`); }
  catch (e) { if (!(e instanceof Locked)) $("#stress-sum").innerHTML = `<span class="note err">Couldn't replay: ${esc(e.message)}</span>`; return; }
  if (S.screen !== "invest" || !$("#stress-chart")) return;
  const start = r.points[0]?.value_paise || 0;
  const months = r.days_to_recover != null ? Math.round(r.days_to_recover / 30.4) : null;
  const sum = start <= 0 ? `<span class="quiet">Add investments or balances to replay them.</span>`
    : `Net worth at its lowest: ${chg(r.worst_paise, { whole: true, pct: r.worst_pct })} on ${esc(dfmt(r.low_date))}. ${months != null ? `Back to where it started after about <b>${months} months</b>.` : "It had not recovered by the end of the window."}
       <br><small class="quiet">${esc(r.story)} ${r.invest_start_paise ? `Your investments (${rs(r.invest_start_paise, { whole: true })} today) would fall ${pctTxt(r.invest_worst_pct)} (${rs(r.invest_worst_paise, { whole: true })}); ` : ""}the Nifty fell ${pctTxt(r.nifty_fall_pct)}. Deposits, cash and loans are held flat, which is why net worth falls less.</small>`;
  $("#stress-sum").innerHTML = sum;
  $("#stress-src").textContent = r.source;
  const tip = $("#stress-tip"), rest = "Hover or drag to see any week.";
  tip.textContent = rest;
  lineChart($("#stress-chart"), r.points.map((p) => ({ x: p.date, y: p.value_paise })), {
    base: start, low: true, draw: animate, tip, rest,
    label: (p) => `${dfmt(p.x)}: ${rs(p.y, { whole: true })} ${chg(p.y - start, { whole: true, pct: start ? (p.y - start) / start : 0 })}`,
  });
}
function formDialog(title, fields, onSubmit) {
  const d = $("#dlg");
  d.innerHTML = `<form method="dialog" class="grid" style="grid-template-columns:1fr;gap:12px" id="df"><h2>${esc(title)}</h2>${fields}
    <div class="row"><button class="btn primary" value="ok">Save</button><button class="btn ghost" value="cancel" formnovalidate>Cancel</button></div></form>`;
  d.showModal();
  $("#df").addEventListener("submit", async (e) => {
    if (e.submitter?.value !== "ok") return;
    e.preventDefault();
    const f = Object.fromEntries([...new FormData(e.target)].filter(([, v]) => v !== ""));
    try { await onSubmit(f); d.close(); load(S.screen, true); toast("Saved"); } catch (err) { if (!(err instanceof Locked)) toast(ICON.warn + " " + esc(err.message)); }
  });
}
function holdingDialog(accs) {
  formDialog("Add a holding", `
    <label class="f">Account<select name="account_id">${accs.map((a) => `<option value="${a.id}" data-k="${a.kind}">${esc(a.name)} (${esc(a.kind)})</option>`).join("")}</select></label>
    <label class="f">Type<select name="kind"><option value="demat">Share / ETF (NSE symbol, e.g. TCS.NS)</option><option value="mf">Mutual fund (AMFI code or ISIN)</option><option value="gold">Gold (grams)</option></select></label>
    <label class="f">Symbol / code<input name="symbol" required maxlength="40" placeholder="TCS.NS · 122639 · INF879O01027"></label>
    <label class="f">Name (optional)<input name="name" maxlength="120"></label>
    <label class="f">Units (grams for gold)<input name="units" required inputmode="decimal"></label>
    <label class="f">Total paid (₹, optional)<input name="cost" inputmode="decimal"></label>`,
    (f) => post("/api/me/holdings", { ...f, account_id: +f.account_id }));
}
function assetDialog() {
  formDialog("Add a deposit or asset", `
    <label class="f">Kind<select name="kind"><option value="fd">Fixed deposit</option><option value="ppf">PPF</option><option value="epf">EPF</option><option value="nps">NPS</option><option value="gold">Physical gold</option><option value="property">Property</option><option value="vehicle">Vehicle</option><option value="other">Other</option></select></label>
    <label class="f">Name<input name="name" required maxlength="60" placeholder="e.g. SBI FD 2027"></label>
    <label class="f">Value today (₹)<input name="value" required inputmode="decimal"></label>
    <label class="f">Interest rate % (FDs grow automatically)<input name="rate_pct" type="number" step="0.01" min="0" max="30"></label>
    <label class="f">Matures on<input name="maturity" type="date"></label>`,
    (f) => post("/api/me/assets", { ...f, rate_pct: f.rate_pct ? +f.rate_pct : null }));
}
const POL_KINDS = [["term", "Term life"], ["health", "Health"], ["life", "Life (endowment / money-back / ULIP)"], ["vehicle", "Vehicle"], ["home", "Home"], ["other", "Other"]];
const EVERY = { year: "a year", half: "every 6 months", quarter: "a quarter", month: "a month", single: "once (single premium)" };
function insuranceCard(P) {
  if (!P) return "";
  const dueTxt = (r) => r.ended ? "Ended" : r.due ? (r.days_to_due === 0 ? "Premium due today" : `Next premium ${esc(dfmt(r.due))} · in ${r.days_to_due} day${r.days_to_due === 1 ? "" : "s"}`) : (r.every === "single" ? "Paid once" : "");
  return `<section class="card c12" aria-label="Insurance"><div class="card-h"><h2>Insurance</h2><button class="btn sm" type="button" id="add-pol">+ Policy</button></div>
    ${P.policies.length ? `<div class="kpis">
        <div><div class="lbl">Life cover</div><div class="num">${rs(P.life_cover_paise, { whole: true })}</div></div>
        <div><div class="lbl">Health cover</div><div class="num">${rs(P.health_cover_paise, { whole: true })}</div></div>
        <div><div class="lbl">Premiums a year</div><div class="num">${rs(P.yearly_premium_paise, { whole: true })}</div></div></div>
      ${P.due_soon.length ? `<p class="note" role="status">Due soon: ${P.due_soon.map((r) => `<b>${esc(r.name)}</b> ${rs(r.premium_paise, { whole: true })} on ${esc(dfmt(r.due))}`).join(" · ")}</p>` : ""}
      <ul class="lst">${P.policies.map((r) => `<li${r.ended ? ' class="quiet"' : ""}><span class="nm">${esc(r.name)}${r.insurer ? ` <small class="quiet">${esc(r.insurer)}</small>` : ""}</span><span class="v">${rs(r.cover_paise, { whole: true })} <small class="quiet">cover</small></span>
        <span class="sub"><span>${esc(r.kind_name)} · ${rs(r.premium_paise, { whole: true })} ${esc(EVERY[r.every] || r.every)} · ${dueTxt(r)}${r.ends ? ` · ends ${esc(dfmt(r.ends))}` : ""}${r.value_paise ? ` · cash value ${rs(r.value_paise, { whole: true })} (in net worth)` : ""}</span>
        <button class="btn ghost sm rm" data-t="policies" data-id="${r.id}" type="button" aria-label="Remove ${esc(r.name)}">${ICON.x}</button></span></li>`).join("")}</ul>
      ${P.facts.map((f) => `<p class="quiet"><small>${esc(f)}</small></p>`).join("")}
      <p class="quiet"><small>${esc(P.source)} Cover is not counted in net worth; only a cash or surrender value you enter is.</small></p>`
    : `<div class="empty"><div class="ill" aria-hidden="true">${ICON.shield}</div><b>No policies yet</b>Add term, health or vehicle cover to see renewals coming up and what you pay each year.</div>`}</section>`;
}
function policyDialog() {
  const today = localDay();
  formDialog("Add an insurance policy", `
    <label class="f">Kind<select name="kind">${POL_KINDS.map(([v, n]) => `<option value="${v}">${n}</option>`).join("")}</select></label>
    <label class="f">Name<input name="name" required maxlength="60" placeholder="e.g. Family health cover"></label>
    <label class="f">Insurer<input name="insurer" maxlength="60" placeholder="e.g. Star Health"></label>
    <label class="f">Cover / sum assured (₹)<input name="cover" required inputmode="decimal"></label>
    <label class="f">Premium (₹)<input name="premium" required inputmode="decimal"></label>
    <label class="f">Paid<select name="every">${Object.entries(EVERY).map(([v, n]) => `<option value="${v}">${n}</option>`).join("")}</select></label>
    <label class="f">Next premium due<input name="next_due" type="date" min="${today}"></label>
    <label class="f">Policy ends<input name="ends" type="date"></label>
    <label class="f">Cash / surrender value today (₹, only endowment or ULIP)<input name="value" inputmode="decimal"></label>`,
    (f) => post("/api/me/policies", f));
}
function loanDialog() {
  formDialog("Add a loan", `
    <label class="f">Kind<select name="kind"><option value="loan">Loan</option><option value="card">Card dues</option><option value="other">Other</option></select></label>
    <label class="f">Name<input name="name" required maxlength="60" placeholder="e.g. Home loan"></label>
    <label class="f">Outstanding today (₹)<input name="outstanding" required inputmode="decimal"></label>
    <label class="f">Interest rate %<input name="rate_pct" type="number" step="0.01" min="0" max="60"></label>
    <label class="f">EMI (₹)<input name="emi" inputmode="decimal"></label>`,
    (f) => post("/api/me/liabilities", { ...f, rate_pct: f.rate_pct ? +f.rate_pct : null }));
}

/* ------------------------------------------------------------------ PLAN */
function renderPlan() {
  const g = S.data.goals, j = S.data.journal, p = S.data.prefs;
  const top = g.find((x) => x.months != null && x.months > 0);
  $("#main").innerHTML = `<div class="screen">
    <section class="hero" aria-label="Next goal">${top ? `<div><div class="lbl">Months to ${esc(top.name)}</div><div class="big"><span class="mark-accent">${top.months}</span></div></div>
      <div class="since">${esc(mfmt(top.eta))} at ${rs(top.monthly_paise, { whole: true })} a month and ${top.rate_pct}% a year<br><small class="quiet">${top.on_track === false ? `${ICON.warn} ${top.months_late} months after your target date` : top.on_track ? ICON.check + " before your target date" : "No target date set"}</small></div>`
      : `<div><div class="lbl">Plan</div><div class="big">Goals</div></div><div class="since quiet">Add a goal to see when you'll get there.</div>`}</section>
    <div class="grid">
      <section class="card c7" aria-label="Goals"><div class="card-h"><h2>Goals</h2><button class="btn sm" type="button" id="add-g">+ Goal</button></div>
        ${g.length ? `<ul class="lst">${g.map((x) => goalLine(x).replace("</li>", `<span class="sub">Saved ${rs(x.saved_paise, { whole: true })} of ${rs(x.target_paise, { whole: true })} · ${rs(x.monthly_paise, { whole: true })}/month · ${x.rate_pct}% a year assumed${x.funded_by ? " · moves with your investments" : ""} <button class="btn ghost sm rm" data-t="goals" data-id="${x.id}" type="button" aria-label="Remove ${esc(x.name)}">${ICON.x}</button></span></li>`)).join("")}</ul>`
          : `<div class="empty"><div class="ill" aria-hidden="true">${ICON.flag}</div><b>What are you saving for?</b>A house, a car, an emergency fund. Bonrein tells you when you'll get there and how each market move shifts it.</div>`}
      </section>
      <section class="card c5" aria-label="Decision journal"><div class="card-h"><h2>Decision journal</h2></div>
        <p class="quiet"><small>Write down your call before you know the answer. After the period ends, Bonrein checks the price and scores you next to the model.</small></p>
        <form id="jf" class="row" autocomplete="off"><label class="f" style="flex:1">Stock<input name="ticker" required placeholder="RELIANCE.NS" maxlength="24"></label>
          <label class="f">I think it goes<select name="decision"><option value="up">▲ Up</option><option value="down">▼ Down</option></select></label>
          <label class="f">Within<select name="horizon_days"><option value="7">1 week</option><option value="30" selected>1 month</option><option value="90">3 months</option></select></label>
          <label class="f" style="flex-basis:100%">Why (optional)<input name="reason" maxlength="400"></label><button class="btn solid" type="submit">Log it</button></form>
        ${j.scored ? `<p class="note"><b>You: ${j.you_right} right out of ${j.scored}</b>${j.model_scored ? ` · Model: ${j.model_right} out of ${j.model_scored}` : ""}</p>` : ""}
        <ul class="lst">${j.entries.slice(0, 8).map((e) => `<li><span class="nm">${e.decision === "up" ? "▲" : "▼"} ${esc(e.ticker)}</span><span class="v">${e.status === "scored" ? (e.you_right ? ICON.check + " right" : ICON.x + " wrong") : esc(e.status === "waiting" ? "waiting" : "no price")}</span>
          <span class="sub">${esc(dfmt(e.created))} → ${esc(dfmt(e.due))}${e.status === "scored" ? ` · moved ${pctTxt(e.move_pct)}` : ""}${e.reason ? ` · “${esc(e.reason)}”` : ""}</span></li>`).join("") || `<li class="quiet">No calls yet.</li>`}</ul>
      </section>
      <section class="card c12" aria-label="Income tax estimate"><div class="card-h"><h2>Income tax this year (estimate)</h2><small id="tax-year"></small></div>
        <form id="taxf" class="row" autocomplete="off">
          <label class="f">Yearly salary (₹)<input name="salary" inputmode="decimal"></label>
          <label class="f">Other income (₹)<input name="other_income" inputmode="decimal"></label>
          <label class="f">80C: PPF, ELSS, EPF, LIC (₹)<input name="c80" inputmode="decimal"></label>
          <label class="f">80D: health insurance (₹)<input name="d80" inputmode="decimal"></label>
          <label class="f">NPS 80CCD(1B) (₹)<input name="nps" inputmode="decimal"></label>
          <button class="btn solid" type="submit">Work it out</button></form>
        <div id="tax-out" aria-live="polite"></div></section>
      <section class="card c12" aria-label="Privacy and security"><h2>Privacy & security</h2>
        <div class="grid" style="margin-top:6px">
          <div class="c4"><h3>On this screen</h3><p><label><input type="checkbox" id="pv-hide" ${S.hide ? "checked" : ""}> Hide amounts <span class="kbd">H</span></label></p>
            <p><label class="f">Lock after no activity<select id="pv-idle">${[60, 300, 600, 900, 1800, 3600].map((s) => `<option value="${s}" ${s === p.idle_lock_seconds ? "selected" : ""}>${s / 60} min</option>`).join("")}</select></label></p></div>
          <div class="c4"><h3>Your data</h3><p class="quiet"><small>Everything is encrypted (AES-256) in one file on this computer. The key is in Windows Credential Manager. Nothing is sent anywhere.</small></p>
            <div class="row"><a class="btn" href="/api/me/export" download>${ICON.download} Export everything</a><button class="btn danger" type="button" id="pv-del">Delete everything</button></div></div>
          <div class="c4"><h3>Sign-in</h3><ul class="lst">${S.data.devices.map((d) => `<li><span class="nm">${esc(d.device || "Device")} ${d.this_device ? "<small>(this one)</small>" : ""}</span><span class="v">${d.this_device ? "" : `<button class="btn ghost sm out" data-id="${esc(d.id)}" type="button">Sign out</button>`}</span><span class="sub">${esc(d.method)} · last seen ${esc(ago(d.last_seen))}</span></li>`).join("")}</ul>
            <div class="row"><button class="btn sm" type="button" id="add-pk">+ Passkey</button>${S.status.methods?.totp ? "" : `<button class="btn sm" type="button" id="add-totp">+ Authenticator app</button>`}</div></div>
        </div>
        <details style="margin-top:12px"><summary>Access log (last ${S.data.log.length}, kept one year)</summary><div class="scroll"><table class="t"><tbody>${S.data.log.slice(0, 60).map((l) => `<tr><td class="num">${esc(l.at.replace("T", " ").slice(0, 16))}</td><td>${esc(l.action)}</td><td>${esc(l.what)}</td><td class="quiet">${esc(l.device)}</td></tr>`).join("")}</tbody></table></div></details>
      </section>
    </div></div>`;
  $("#add-g").addEventListener("click", goalDialog);
  wireTax();
  $$(".rm").forEach((b) => b.addEventListener("click", async () => { if (!confirm("Remove it?")) return; try { await req("DELETE", `/api/me/${b.dataset.t}/${b.dataset.id}`); load("plan", true); } catch (e) { toast(ICON.warn + " " + esc(e.message)); } }));
  $("#jf").addEventListener("submit", async (e) => {
    e.preventDefault(); const f = Object.fromEntries(new FormData(e.target));
    try { await post("/api/me/journal", { ...f, horizon_days: +f.horizon_days }); toast("Logged. Bonrein will score it when the time is up."); load("plan", true); } catch (err) { toast(ICON.warn + " " + esc(err.message)); }
  });
  $("#pv-hide").addEventListener("change", toggleHide);
  $("#pv-idle").addEventListener("change", async (e) => { try { await post("/api/me/prefs", { idle_lock_seconds: +e.target.value }); S.idle = +e.target.value; toast("Saved"); } catch (err) { toast(ICON.warn + " " + esc(err.message)); } });
  $("#pv-del").addEventListener("click", deleteEverything);
  $$(".out").forEach((b) => b.addEventListener("click", async () => { try { await req("DELETE", `/api/me/devices/${b.dataset.id}`); load("plan", true); } catch (e) { toast(ICON.warn + " " + esc(e.message)); } }));
  $("#add-pk").addEventListener("click", async () => { try { await registerPasskey(); toast("Passkey added"); load("plan", true); } catch (e) { toast(ICON.warn + " " + esc(e.message)); } });
  $("#add-totp")?.addEventListener("click", () => totpDialog());
}
function wireTax() {
  const f = $("#taxf"), out = $("#tax-out");
  const show = (t) => {
    $("#tax-year").textContent = t.year === `FY ${t.fy}` ? `FY ${t.fy} rules` : `Estimating FY ${t.fy} with ${t.year} rules (the latest loaded)`;
    const col = (r, name) => `<div class="c6"><h3>${name}${t.lower === r.regime ? " · lower" : ""}</h3>
      <p><span class="num" style="font-size:26px;font-weight:800">${rs(r.tax_paise, { whole: true })}</span> <span class="quiet">tax incl. 4% cess</span></p>
      <small class="quiet">Taxable ${rs(r.taxable_paise, { whole: true })} after ${rs(r.deductions_paise, { whole: true })} of deductions</small></div>`;
    out.innerHTML = `<div class="grid" style="margin-top:12px">${col(t.new, "New regime")}${col(t.old, "Old regime")}</div>
      <p class="note"><b>The ${t.lower} regime is lower by ${rs(t.saving_paise, { whole: true })}.</b>${t.c80_room_paise && t.lower === "old" ? ` You have ${rs(t.c80_room_paise, { whole: true })} of 80C room left.` : ""}</p>
      ${t.from_vault.projected ? `<p class="note warn">Salary is a full-year projection: ${t.from_vault.salary_months} month${t.from_vault.salary_months === 1 ? "" : "s"} seen so far (${rs(t.from_vault.salary_seen_paise, { whole: true })}) × 12 ÷ ${t.from_vault.salary_months}. Type your real yearly salary if you know it.</p>` : ""}
      <p class="quiet"><small>${t.notes.map(esc).join(" ")} Pre-filled from: ${esc(t.from_vault.source)}. Change any box and work it out again.</small></p>`;
  };
  const run = async (body) => { try { const t = await post("/api/me/tax", body); show(t);
      for (const [k, p] of [["salary", t.inputs.salary_paise], ["other_income", t.inputs.other_income_paise], ["c80", t.inputs.c80_paise]])
        if (!f.elements[k].value && p) f.elements[k].value = (p / 100).toFixed(0);
    } catch (e) { if (!(e instanceof Locked)) out.innerHTML = `<p class="note err">${esc(e.message)}</p>`; } };
  f.addEventListener("submit", (e) => { e.preventDefault(); run(Object.fromEntries([...new FormData(f)].filter(([, v]) => v))); });
  run({});
}
function goalDialog() {
  formDialog("Add a goal", `
    <label class="f">Name<input name="name" required maxlength="60" placeholder="e.g. House down payment"></label>
    <label class="f">Amount needed (₹)<input name="target" required inputmode="decimal" placeholder="10,00,000"></label>
    <label class="f">By (optional)<input name="target_date" type="date"></label>
    <label class="f">Already saved (₹)<input name="saved" inputmode="decimal" value="0"></label>
    <label class="f">Adding each month (₹)<input name="monthly" inputmode="decimal" value="0"></label>
    <label class="f">Kept in<select name="funded_by"><option value="">Savings / deposits (6.5% a year assumed)</option><option value="investments">Investments (10% a year assumed, moves with the market)</option></select></label>
    <label class="f">Your own yearly return % (optional)<input name="return_pct" type="number" step="0.1" min="0" max="20"></label>`,
    (f) => post("/api/me/goals", { ...f, funded_by: f.funded_by || null, return_pct: f.return_pct ? +f.return_pct : null }));
}
function deleteEverything() {
  const d = $("#dlg");
  d.innerHTML = `<form method="dialog" id="delf"><h2>Delete everything?</h2>
    <p>This erases every account, transaction, goal and setting on this computer, and the encryption key. It can't be undone. <a href="/api/me/export" download>Export first</a> if you might want it back.</p>
    <label class="f">Type DELETE to confirm<input name="confirm" autocomplete="off" required></label>
    <div class="row" style="margin-top:12px"><button class="btn danger" value="ok">Delete everything</button><button class="btn ghost" value="cancel" formnovalidate>Keep my data</button></div></form>`;
  d.showModal();
  $("#delf").addEventListener("submit", async (e) => {
    if (e.submitter?.value !== "ok") return;
    e.preventDefault();
    try { const r = await post("/api/me/delete-everything", { confirm: new FormData(e.target).get("confirm") }); d.close(); S.data = {}; toast(esc(r.message), 6000); S.status = await get("/api/me/status"); showGate(); }
    catch (err) { toast(ICON.warn + " " + esc(err.message)); }
  });
}

/* ------------------------------------------------------------------ GATE: first run, preview, sign-in */
async function showGate() {
  S.status = S.status || {};
  S.status.unlocked = false;
  $("#tabs").hidden = true; $("#hide-btn").hidden = true; $("#lock-btn").hidden = true;
  try { S.status = await get("/api/me/status"); } catch {}
  const setUp = S.status.set_up;
  $("#main").innerHTML = `<div class="gate screen">
    <section class="card" id="try" aria-label="Try with a statement">${tryCard()}</section>
    <section class="card" aria-label="${setUp ? "Unlock" : "Set up"}">${setUp ? unlockCard() : setupCard()}</section></div>`;
  wireTry();
  setUp ? wireUnlock() : wireSetup();
}
function tryCard() {
  return `<h1>See your money in two minutes</h1>
    <p class="quiet">Drop one bank or card statement (CSV, Excel or PDF) or a mutual fund CAS. Bonrein reads it on this computer and shows you where the money went. Nothing is saved until you set up your private vault.</p>
    <label class="drop" id="drop" tabindex="0"><span class="ill" aria-hidden="true">${ICON.upload}</span><b>Drop a statement here</b><span class="quiet">or click to choose a file</span>
      <input type="file" id="try-file" class="sr" accept=".csv,.xls,.xlsx,.pdf,.txt"></label>
    <p class="quiet"><small>No sign-up, no account, no upload: it never leaves this machine.</small></p>`;
}
function wireTry() {
  const drop = $("#drop"), inp = $("#try-file");
  inp.addEventListener("change", () => inp.files[0] && preview(inp.files[0]));
  drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); inp.click(); } });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); const f = e.dataTransfer.files[0]; if (f) preview(f); });
}
async function preview(file, password) {
  const box = $("#try");
  box.innerHTML = `<h2>Reading ${esc(file.name)}…</h2>${skel(220)}`;
  const fd = new FormData(); fd.append("file", file); if (password) fd.append("password", password);
  try {
    const p = await req("POST", "/api/me/preview", fd, true);
    const maxC = Math.max(1, ...p.categories.map((c) => c.paise));
    const net = p.in_paise - p.out_paise;
    box.innerHTML = `<div class="card-h"><h2>${esc(p.source)}</h2><button class="btn ghost sm" type="button" id="try-again">Try another file</button></div>
      <p class="quiet">${p.count} transactions${p.first ? `, ${esc(dfmt(p.first))} to ${esc(dfmt(p.last))}` : ""}. <b>Not saved.</b></p>
      ${p.warnings.map((w) => `<p class="note warn">${esc(w)}</p>`).join("")}
      <div class="hero" style="margin:8px 0 14px"><div><div class="lbl">Money in minus money out</div><div class="big">${chg(net, { whole: true })}</div></div>
        <div class="since quiet">In ${rs(p.in_paise, { whole: true, show: true })} · out ${rs(p.out_paise, { whole: true, show: true })}</div></div>
      ${p.categories.length ? `<h3>Where it went</h3><ul class="lst">${p.categories.slice(0, 7).map((c) => `<li><span class="nm">${esc(c.category)}</span><span class="v">${rs(c.paise, { whole: true, show: true })}</span>
        <span class="sub" style="display:block;width:100%"><span class="bar"><i style="width:${(c.paise / maxC * 100).toFixed(1)}%"></i></span></span></li>`).join("")}</ul>` : ""}
      ${p.subscriptions.length ? `<p class="note"><b>${p.subscriptions.length} repeating charge${p.subscriptions.length > 1 ? "s" : ""}</b> (${rs(p.subscriptions.reduce((s, x) => s + x.yearly_paise, 0), { whole: true, show: true })} a year): ${p.subscriptions.slice(0, 4).map((s) => esc(s.merchant)).join(", ")}</p>` : ""}
      ${p.holdings.length ? `<h3>Funds in this statement</h3><ul class="lst">${p.holdings.slice(0, 8).map((h) => `<li><span class="nm">${esc(h.scheme)}</span><span class="v">${rs(h.value_paise, { whole: true, show: true })}</span></li>`).join("")}</ul>` : ""}
      <p style="margin-top:14px"><b>Want to keep this?</b> Set up your private vault <span class="hide-s">on the right</span><span class="show-s-inline">below</span>, then import the same file. It takes under a minute.</p>`;
    $("#try-again").addEventListener("click", () => { box.innerHTML = tryCard(); wireTry(); });
  } catch (e) {
    if (/password/i.test(e.message) && !password) {
      box.innerHTML = `<h2>This file is locked</h2><p class="quiet">Statements and CAS files are often password-protected (usually your PAN or date of birth). The password is used once to read it and never stored.</p>
        <form id="pwf" class="row"><input type="password" name="pw" required autocomplete="off" aria-label="File password" style="flex:1"><button class="btn solid">Open</button></form>`;
      $("#pwf").addEventListener("submit", (ev) => { ev.preventDefault(); preview(file, new FormData(ev.target).get("pw")); });
      return;
    }
    box.innerHTML = `<h2>Couldn't read that file</h2><p class="note err">${esc(e.message)}</p><button class="btn" type="button" id="try-again">Try another file</button>`;
    $("#try-again").addEventListener("click", () => { box.innerHTML = tryCard(); wireTry(); });
  }
}
function setupCard() {
  return `<h2>Make it yours, privately</h2>
    <p class="quiet">Your data stays on this computer in an encrypted vault. Unlock it with your fingerprint, face or PIN (a passkey), or a code from an authenticator app. No password to forget, no account anywhere.</p>
    <div class="row" style="margin:16px 0"><button class="btn primary" type="button" id="su-pk">Use a passkey</button><button class="btn" type="button" id="su-totp">Use an authenticator app</button></div>
    <div id="su-out" aria-live="polite"></div>
    <ul class="trust"><li>AES-256 encryption at rest, key in Windows Credential Manager</li><li>Never asks for bank passwords or OTPs, never reads SMS</li>
      <li>One tap to hide amounts, export everything or delete everything</li><li>No trackers, no ads, nothing sent anywhere</li></ul>`;
}
function wireSetup() {
  $("#su-pk").addEventListener("click", async () => {
    if (!window.PublicKeyCredential) { $("#su-out").innerHTML = `<p class="note warn">This browser doesn't support passkeys. Use an authenticator app instead.</p>`; return; }
    try { await registerPasskey(); toast("Vault ready"); await enterApp(); }
    catch (e) { $("#su-out").innerHTML = `<p class="note err">${esc(e.name === "NotAllowedError" ? "Passkey setup was cancelled. Try again, or use an authenticator app." : e.message)}</p>`; }
  });
  $("#su-totp").addEventListener("click", () => totpInline($("#su-out")));
}
async function totpInline(box, after) {
  try {
    const t = await post("/api/me/setup/totp/begin");
    box.innerHTML = `<p>Scan this with Google Authenticator, Microsoft Authenticator or similar:</p>
      ${t.qr_svg ? `<div class="qr" role="img" aria-label="QR code for your authenticator app">${t.qr_svg}</div>` : ""}
      <p class="quiet"><small>Can't scan? Type this key: <code>${esc(t.secret.replace(/(.{4})/g, "$1 ").trim())}</code></small></p>
      <form id="tc" autocomplete="off"><label class="f">Then type the 6-digit code it shows<input class="code-in" name="code" inputmode="numeric" pattern="\\d{6}" maxlength="6" required autocomplete="one-time-code"></label>
      <button class="btn primary" style="margin-top:10px;width:100%">Confirm</button></form>`;
    $("#tc [name=code]").focus();
    $("#tc").addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await post("/api/me/setup/totp/confirm", { code: new FormData(e.target).get("code") }); toast("Authenticator app added"); if (after) after(); else await enterApp(); }
      catch (err) { toast(ICON.warn + " " + esc(err.message), 5000); }
    });
  } catch (e) { box.innerHTML = `<p class="note err">${esc(e.message)}</p>`; }
}
function totpDialog() {
  const d = $("#dlg"); d.innerHTML = `<h2>Add an authenticator app</h2><div id="td"></div><button class="btn ghost" type="button" id="tdc">Close</button>`;
  d.showModal(); $("#tdc").addEventListener("click", () => d.close());
  totpInline($("#td"), () => { d.close(); S.status.methods = { ...(S.status.methods || {}), totp: true }; load("plan", true); });
}
function unlockCard() {
  const m = S.status.methods || {};
  return `<h2>Unlock your vault</h2><p class="quiet">Locked to keep your numbers private.</p>
    ${m.passkeys ? `<button class="btn primary" type="button" id="ul-pk" style="width:100%;margin:12px 0">Unlock with passkey</button>` : ""}
    ${m.totp ? `<form id="ul-t" autocomplete="off"><label class="f">${m.passkeys ? "Or type" : "Type"} the code from your authenticator app<input class="code-in" name="code" inputmode="numeric" pattern="\\d{6}" maxlength="6" required autocomplete="one-time-code"></label>
      <button class="btn ${m.passkeys ? "" : "primary"}" style="margin-top:10px;width:100%">Unlock</button></form>` : ""}
    <div id="ul-out" aria-live="polite"></div>`;
}
function wireUnlock() {
  $("#ul-pk")?.addEventListener("click", async () => {
    try { await loginPasskey(); await enterApp(); }
    catch (e) { $("#ul-out").innerHTML = `<p class="note err">${esc(e.name === "NotAllowedError" ? "Cancelled. Try again." : e.message)}</p>`; }
  });
  const f = $("#ul-t");
  if (f) {
    if (!S.status.methods?.passkeys) $("[name=code]", f).focus();
    f.addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await post("/api/me/login/totp", { code: new FormData(f).get("code") }); await enterApp(); }
      catch (err) { $("#ul-out").innerHTML = `<p class="note err">${esc(err.message)}</p>`; $("[name=code]", f).select(); }
    });
  }
}

/* WebAuthn: the server speaks base64url JSON; the browser wants ArrayBuffers. */
const b64u = {
  dec: (s) => { s = s.replace(/-/g, "+").replace(/_/g, "/"); const b = atob(s + "===".slice((s.length + 3) % 4)); return Uint8Array.from(b, (c) => c.charCodeAt(0)).buffer; },
  enc: (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""),
};
async function registerPasskey() {
  const o = await post("/api/me/setup/passkey/options");
  o.challenge = b64u.dec(o.challenge); o.user.id = b64u.dec(o.user.id);
  (o.excludeCredentials || []).forEach((c) => (c.id = b64u.dec(c.id)));
  const c = await navigator.credentials.create({ publicKey: o });
  await post("/api/me/setup/passkey/verify", { id: c.id, rawId: b64u.enc(c.rawId), type: c.type,
    response: { clientDataJSON: b64u.enc(c.response.clientDataJSON), attestationObject: b64u.enc(c.response.attestationObject),
                transports: c.response.getTransports ? c.response.getTransports() : [] }, clientExtensionResults: c.getClientExtensionResults() });
}
async function loginPasskey() {
  const o = await post("/api/me/login/passkey/options");
  o.challenge = b64u.dec(o.challenge);
  (o.allowCredentials || []).forEach((c) => (c.id = b64u.dec(c.id)));
  const c = await navigator.credentials.get({ publicKey: o });
  await post("/api/me/login/passkey", { id: c.id, rawId: b64u.enc(c.rawId), type: c.type,
    response: { clientDataJSON: b64u.enc(c.response.clientDataJSON), authenticatorData: b64u.enc(c.response.authenticatorData),
                signature: b64u.enc(c.response.signature), userHandle: c.response.userHandle ? b64u.enc(c.response.userHandle) : null },
    clientExtensionResults: c.getClientExtensionResults() });
}

boot();
