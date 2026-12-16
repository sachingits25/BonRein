/* Bonrein home page (animated landing) and Bookmarks page. Loaded after ib.js and uses its helpers ($, S, apiGet, ...). */

const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;
const GROUP_ICON = { Home: "⌂", Company: "🏢", Valuation: "∑", Markets: "📈", Deals: "🤝", "Credit & derivatives": "🏦", Tools: "🛠" };
const GROUP_BLURB = {
  Home: "Indices, currencies, commodities and your watchlist at a glance.",
  Company: "Tearsheets, statements, ratios, DuPont and who owns the stock.",
  Valuation: "Comps, precedents, DCF, LBO, mergers, DDM, SOTP, IPO pricing.",
  Markets: "Forecasts with honest backtests, risk, VaR and portfolio optimisation.",
  Deals: "Pipeline board, due diligence, one-click pitch books and analyst notes.",
  "Credit & derivatives": "Bonds, Black-Scholes, synthetic ratings and capital structure.",
  Tools: "Excel upload, scenarios, scheduled reports, profiles.",
};
let homeAnim = null;  // stop function for the canvas animation

function showPage(name) {
  S.page = name || null;
  const shell = $("#ib-shell"), view = $("#page-view");
  if (homeAnim) { homeAnim(); homeAnim = null; }
  $$("#ib-nav a").forEach((a) => a.classList.toggle("on", a.dataset.id === name));
  document.body.classList.toggle("on-home", name === "home");
  if (!name) { view.hidden = true; view.innerHTML = ""; shell.hidden = false; return; }
  S.tool = null;
  shell.hidden = true; view.hidden = false;
  const back = S.restore && S.restore.tool === name ? S.restore : null;
  S.restore = null;
  if (name === "home") renderHome(); else renderBookmarks();
  scrollTo({ top: 0, behavior: "instant" });
  if (back) restoreScroll(window, back.scroll);
}

/* ------------------------------------------------------------------ home */
function renderHome() {
  document.title = "Bonrein · Investment banking suite";
  const groups = {};
  S.tools.forEach((x) => (groups[x.group] = groups[x.group] || []).push(x));
  const n = S.tools.length;
  $("#page-view").innerHTML = `
  <section class="home">
    <div class="hero">
      <canvas id="home-bg" aria-hidden="true"></canvas>
      <div class="hero-glow" aria-hidden="true"></div>
      <div class="hero-in">
        <div class="kicker"><span class="pulse"></span>Investment banking suite · USA &amp; India · live data, no API keys</div>
        <h1 class="h-title" aria-label="Bonrein">${[..."BONREIN"].map((c, i) => `<span style="--i:${i}">${c}</span>`).join("")}</h1>
        <p class="h-type"><span id="type-txt"></span><span class="caret">|</span></p>
        <div class="h-cta">
          <a class="cta gold" href="#/dashboard">Enter dashboard <span>→</span></a>
          <a class="world-btn big" href="/world" title="The live 3D market globe"><span class="globe-ic">🌐</span><span class="wv-txt">World View</span></a>
          <a class="cta glass" href="#/bookmarks">🔖 Bookmarks</a>
        </div>
        <div class="h-stats">
          <div><b data-count="${n}">0</b><span>tools</span></div>
          <div><b data-count="1000" data-suffix="+">0</b><span>companies</span></div>
          <div><b data-count="2">0</b><span>markets</span></div>
          <div><b data-count="0" data-prefix="₹">₹0</b><span>API keys needed</span></div>
        </div>
      </div>
      <a class="scroll-cue" href="#home-more" aria-label="Scroll down"><span></span></a>
    </div>
    <div class="tape" aria-label="Market indices"><div class="tape-in" id="home-tape"><span class="muted">Loading markets…</span></div></div>
    <div class="home-body" id="home-more">
      <div class="home-row">
        <div class="hcard reveal" id="continue-card"><h3>Pick up where you left off</h3><div class="muted">Nothing yet. Open any tool and it will be remembered here.</div></div>
        <div class="hcard reveal" id="recent-bm"><h3>Recent bookmarks</h3><div class="muted">Loading…</div></div>
      </div>
      <h2 class="home-h2 reveal">Everything a deal team needs, in one place</h2>
      <div class="home-groups">
        ${Object.entries(groups).map(([g, ts], i) => `
          <div class="gcard reveal" style="--d:${i * 70}ms" data-go="${ts[0].id}" role="link" tabindex="0">
            <div class="g-ic">${GROUP_ICON[g] || "◆"}</div>
            <div class="g-name">${esc(g)} <small>${ts.length} tool${ts.length > 1 ? "s" : ""}</small></div>
            <p>${esc(GROUP_BLURB[g] || "")}</p>
            <div class="g-tools">${ts.map((t) => `<a href="#/${t.id}" title="${esc(t.desc)}">${esc(t.name)}</a>`).join("")}</div>
            <i class="glare"></i>
          </div>`).join("")}
      </div>
      <p class="home-foot">For educational and analytical use only. Not investment advice. Data: Yahoo Finance (free, may be delayed) or your own uploads.</p>
    </div>
  </section>`;
  homeAnim = startHeroCanvas($("#home-bg"));
  typeLoop($("#type-txt"), ["Value any company in seconds.", "Build a pitch book in one click.", "Track every deal from pitch to close.",
    "See two markets on a live 3D globe.", "Export everything to Excel, PDF and PowerPoint."]);
  $$(".h-stats b").forEach((b, i) => setTimeout(() => countUp(b), 900 + i * 120));
  revealOnScroll();
  tiltCards();
  loadTape();
  fillContinue();
  loadRecentBookmarks();
}

function typeLoop(el, phrases) {
  if (REDUCED) { el.textContent = phrases[0]; return; }
  let p = 0, i = 0, del = false;
  const step = () => {
    if (!document.body.contains(el)) return;
    const s = phrases[p];
    i += del ? -1 : 1;
    el.textContent = s.slice(0, i);
    let wait = del ? 28 : 55;
    if (!del && i === s.length) { del = true; wait = 1800; }
    else if (del && i === 0) { del = false; p = (p + 1) % phrases.length; wait = 350; }
    setTimeout(step, wait);
  };
  setTimeout(step, 1100);
}

function countUp(el) {
  const to = +el.dataset.count, pre = el.dataset.prefix || "", suf = el.dataset.suffix || "";
  const fmt = (v) => pre + Math.round(v).toLocaleString("en-IN") + suf;
  if (REDUCED || !to) { el.textContent = fmt(to); return; }
  const t0 = performance.now(), dur = 1400;
  const f = (t) => { const k = Math.min(1, (t - t0) / dur); el.textContent = fmt(to * (1 - Math.pow(1 - k, 3))); if (k < 1) requestAnimationFrame(f); };
  requestAnimationFrame(f);
}

function revealOnScroll() {
  const els = $$("#page-view .reveal");
  if (REDUCED || !("IntersectionObserver" in window)) { els.forEach((e) => e.classList.add("in")); return; }
  const io = new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } }), { threshold: 0.12 });
  els.forEach((e) => io.observe(e));
}

function tiltCards() {
  $$("#page-view .gcard").forEach((c) => {
    const go = (e) => { if (!e.target.closest("a")) location.hash = "#/" + c.dataset.go; };
    c.addEventListener("click", go);
    c.addEventListener("keydown", (e) => { if (e.key === "Enter") go(e); });
    if (REDUCED) return;
    c.addEventListener("mousemove", (e) => {
      const r = c.getBoundingClientRect(), x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
      c.style.setProperty("--rx", ((0.5 - y) * 10).toFixed(2) + "deg");
      c.style.setProperty("--ry", ((x - 0.5) * 12).toFixed(2) + "deg");
      c.style.setProperty("--mx", (x * 100).toFixed(1) + "%");
      c.style.setProperty("--my", (y * 100).toFixed(1) + "%");
    });
    c.addEventListener("mouseleave", () => { c.style.setProperty("--rx", "0deg"); c.style.setProperty("--ry", "0deg"); });
  });
}

async function loadTape() {
  const el = $("#home-tape");
  try {
    const d = await apiGet("/api/live");
    const rows = [...(d.indices?.IN || []), ...(d.indices?.US || [])].filter((x) => x.price);
    if (!rows.length) throw new Error("no data");
    const item = (x) => `<span class="ti"><b>${esc(x.name)}</b> ${x.price.toLocaleString("en-IN", { maximumFractionDigits: 2 })}
      <em class="${x.chg >= 0 ? "up" : "down"}">${x.chg >= 0 ? "▲" : "▼"} ${(Math.abs(x.chg) * 100).toFixed(2)}%</em></span>`;
    const one = rows.map(item).join("");
    el.innerHTML = one + one;  // two copies make the loop seamless
    el.classList.add("run");
  } catch { el.innerHTML = `<span class="muted">Market data unavailable right now (try the Offline switch for demo data).</span>`; }
}

function fillContinue() {
  const c = $("#continue-card"), w = WHERE.get("lasttool"), g = WHERE.get("world");
  const links = [];
  if (w && w.tool && S.byId[w.tool]) {
    const t = S.byId[w.tool];
    links.push(`<a class="cont" href="${esc(w.url.replace(/^\//, "") || "#/home")}"><span class="c-ic">${esc(t.icon || "•")}</span><span><b>${esc(t.name)}</b><small>${esc(t.group)} · ${ago(w.at)}</small></span><em>→</em></a>`);
  }
  if (g) {
    const where = g.hash ? g.hash.slice(1) : "the globe";
    links.push(`<a class="cont world-btn-lite" href="/world" data-world-cont><span class="c-ic">🌐</span><span><b>World View · ${esc(where === "US" ? "United States" : where === "IN" ? "India" : where)}</b><small>3D globe · ${ago(g.at)}</small></span><em>→</em></a>`);
  }
  if (links.length) c.innerHTML = `<h3>Pick up where you left off</h3>` + links.join("");
  const wc = $("[data-world-cont]", c);
  if (wc) wc.addEventListener("click", (e) => { e.preventDefault(); saveIB(); location.href = "/world" + (g.hash || ""); });
}

function ago(ts) {
  if (!ts) return "";
  const s = (Date.now() - (ts < 1e12 ? ts * 1000 : ts)) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return Math.round(s / 60) + " min ago";
  if (s < 86400) return Math.round(s / 3600) + " h ago";
  return new Date(ts < 1e12 ? ts * 1000 : ts).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

async function loadRecentBookmarks() {
  const box = $("#recent-bm");
  let items = [];
  try { items = await apiGet("/api/ib/store/bookmark"); } catch { box.innerHTML = `<h3>Recent bookmarks</h3><div class="muted">Could not load bookmarks.</div>`; return; }
  items.sort((a, b) => b.created - a.created);
  box.innerHTML = `<h3>Recent bookmarks <a class="more" href="#/bookmarks">See all ${items.length ? "(" + items.length + ")" : ""} →</a></h3>` +
    (items.length ? items.slice(0, 4).map((b) => `<a class="cont" href="#" data-bm="${b.id}"><span class="c-ic">${esc(b.section === "world" ? "🌐" : b.icon || "🔖")}</span>
      <span><b>${esc(b.name)}</b><small>${esc(b.section === "world" ? "World View" : b.tool_name || b.tool)} · ${ago(b.created)}</small></span><em>→</em></a>`).join("")
      : `<div class="muted">No bookmarks yet. Press <b>🔖 Bookmark</b> on any tool, or <b>🔖 Save view</b> in World View.</div>`);
  $$("[data-bm]", box).forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); openBookmark(items.find((x) => x.id === +a.dataset.bm)); }));
}

/* Hero background: a drifting network of gold points over scrolling candlesticks, with a glowing price line. Custom canvas, no libraries. */
function startHeroCanvas(cv) {
  const ctx = cv.getContext("2d");
  let W = 0, H = 0, dpr = 1, raf = 0, alive = true, mouse = { x: -1e4, y: -1e4 };
  const pts = [], candles = [];
  let price = 100, shift = 0;
  const resize = () => {
    dpr = Math.min(2, devicePixelRatio || 1);
    W = cv.clientWidth; H = cv.clientHeight;
    cv.width = W * dpr; cv.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const want = Math.round(Math.min(90, W * H / 16000));
    while (pts.length < want) pts.push({ x: Math.random() * W, y: Math.random() * H, vx: (Math.random() - 0.5) * 0.35, vy: (Math.random() - 0.5) * 0.35, r: Math.random() * 1.6 + 0.6 });
    pts.length = want;
  };
  const newCandle = () => {
    const o = price, c = Math.max(20, o + (Math.random() - 0.48) * 6);
    candles.push({ o, c, h: Math.max(o, c) + Math.random() * 3, l: Math.min(o, c) - Math.random() * 3 });
    price = c;
  };
  for (let i = 0; i < 90; i++) newCandle();
  const onMove = (e) => { const r = cv.getBoundingClientRect(); mouse = { x: e.clientX - r.left, y: e.clientY - r.top }; };
  const onLeave = () => { mouse = { x: -1e4, y: -1e4 }; };
  addEventListener("resize", resize);
  cv.parentElement.addEventListener("mousemove", onMove);
  cv.parentElement.addEventListener("mouseleave", onLeave);
  resize();
  const CW = 16;  // candle spacing in px
  const draw = () => {
    ctx.clearRect(0, 0, W, H);
    // candlesticks along the lower part, scrolling left
    const vis = Math.ceil(W / CW) + 2, seg = candles.slice(-vis);
    const lo = Math.min(...seg.map((c) => c.l)), hi = Math.max(...seg.map((c) => c.h));
    const top = H * 0.52, bot = H * 0.95, y = (v) => bot - (v - lo) / (hi - lo || 1) * (bot - top);
    seg.forEach((c, i) => {
      const x = i * CW - shift;
      const up = c.c >= c.o;
      ctx.strokeStyle = ctx.fillStyle = up ? "rgba(34,197,94,.22)" : "rgba(239,68,68,.22)";
      ctx.beginPath(); ctx.moveTo(x + CW / 2, y(c.h)); ctx.lineTo(x + CW / 2, y(c.l)); ctx.stroke();
      const y1 = y(Math.max(c.o, c.c)), y2 = y(Math.min(c.o, c.c));
      ctx.fillRect(x + 3, y1, CW - 6, Math.max(1.5, y2 - y1));
    });
    // glowing price line through the closes, with a pulsing head
    ctx.save();
    ctx.shadowColor = "rgba(227,194,90,.9)"; ctx.shadowBlur = 14;
    const grad = ctx.createLinearGradient(0, 0, W, 0);
    grad.addColorStop(0, "rgba(227,194,90,0)"); grad.addColorStop(0.6, "rgba(227,194,90,.55)"); grad.addColorStop(1, "rgba(255,230,150,1)");
    ctx.strokeStyle = grad; ctx.lineWidth = 2;
    ctx.beginPath();
    seg.forEach((c, i) => { const x = i * CW - shift + CW / 2; i ? ctx.lineTo(x, y(c.c)) : ctx.moveTo(x, y(c.c)); });
    ctx.stroke();
    const last = seg[seg.length - 1], lx = (seg.length - 1) * CW - shift + CW / 2, ly = y(last.c), pulse = 4 + Math.sin(performance.now() / 260) * 2;
    if (lx < W) { ctx.fillStyle = "#ffe69a"; ctx.beginPath(); ctx.arc(lx, ly, pulse, 0, 7); ctx.fill(); }
    ctx.restore();
    // network of points; lines between near neighbours; points lean towards the mouse
    for (const p of pts) {
      const dx = mouse.x - p.x, dy = mouse.y - p.y, d2 = dx * dx + dy * dy;
      if (d2 < 160 * 160) { p.vx += dx * 0.00002 * 4; p.vy += dy * 0.00002 * 4; }
      p.vx = Math.max(-0.6, Math.min(0.6, p.vx)); p.vy = Math.max(-0.6, Math.min(0.6, p.vy));
      p.x += p.vx; p.y += p.vy;
      if (p.x < 0 || p.x > W) p.vx *= -1;
      if (p.y < 0 || p.y > H) p.vy *= -1;
    }
    for (let i = 0; i < pts.length; i++) {
      for (let j = i + 1; j < pts.length; j++) {
        const a = pts[i], b = pts[j], d = Math.hypot(a.x - b.x, a.y - b.y);
        if (d < 130) { ctx.strokeStyle = `rgba(201,162,39,${(1 - d / 130) * 0.35})`; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke(); }
      }
      const a = pts[i], near = Math.hypot(mouse.x - a.x, mouse.y - a.y) < 160;
      ctx.fillStyle = near ? "rgba(255,230,150,.95)" : "rgba(227,194,90,.6)";
      ctx.beginPath(); ctx.arc(a.x, a.y, a.r + (near ? 1.2 : 0), 0, 7); ctx.fill();
    }
    shift += 0.45;
    if (shift >= CW) { shift -= CW; newCandle(); if (candles.length > 400) candles.splice(0, 200); }
    if (alive && !REDUCED) raf = requestAnimationFrame(draw);
  };
  const vis = () => { if (document.hidden) cancelAnimationFrame(raf); else if (alive && !REDUCED) { cancelAnimationFrame(raf); raf = requestAnimationFrame(draw); } };
  document.addEventListener("visibilitychange", vis);
  draw();
  return () => {
    alive = false; cancelAnimationFrame(raf);
    removeEventListener("resize", resize); document.removeEventListener("visibilitychange", vis);
  };
}

/* ------------------------------------------------------------------ bookmarks */
let BM = { items: [], q: "", sec: "all" };

async function renderBookmarks() {
  document.title = "Bookmarks · Bonrein";
  $("#page-view").innerHTML = `
  <section class="bm-page">
    <div class="bm-head">
      <div><h1>🔖 Bookmarks</h1><p class="muted">Saved in the app's database on this computer, so they stay after you close the browser.
        Bookmark any Bonrein tool (its inputs and the result on screen) with <b>🔖 Bookmark</b>, or a company or market in World View with <b>🔖 Save view</b>.</p></div>
      <div class="bm-tools">
        <input id="bm-q" placeholder="Search bookmarks…" value="${esc(BM.q)}">
        <div class="seg" id="bm-sec">${[["all", "All"], ["ib", "Bonrein"], ["world", "World View"]].map(([k, v]) => `<button data-sec="${k}" class="${BM.sec === k ? "on" : ""}">${v}</button>`).join("")}</div>
      </div>
    </div>
    <div id="bm-list" class="bm-grid"><div class="muted">Loading…</div></div>
  </section>`;
  $("#bm-q").addEventListener("input", (e) => { BM.q = e.target.value; drawBookmarks(); });
  $$("#bm-sec button").forEach((b) => b.addEventListener("click", () => { BM.sec = b.dataset.sec; $$("#bm-sec button").forEach((x) => x.classList.toggle("on", x === b)); drawBookmarks(); }));
  try { BM.items = await apiGet("/api/ib/store/bookmark"); } catch (e) { $("#bm-list").innerHTML = `<div class="err">Could not load bookmarks: ${esc(e.message)}</div>`; return; }
  BM.items.sort((a, b) => b.created - a.created);
  drawBookmarks();
}

function drawBookmarks() {
  const list = $("#bm-list");
  if (!list) return;
  const q = BM.q.trim().toLowerCase();
  const items = BM.items.filter((b) => (BM.sec === "all" || (b.section || "ib") === BM.sec) &&
    (!q || [b.name, b.tool_name, b.ticker, b.note, b.hash].join(" ").toLowerCase().includes(q)));
  if (!BM.items.length) {
    list.innerHTML = `<div class="bm-empty"><div class="big">🔖</div><h3>No bookmarks yet</h3>
      <p>Open any tool, run it, and press <b>🔖 Bookmark</b> in its toolbar. The inputs and the result are saved here.<br>
      In <a class="world-btn-lite" href="/world">World View</a>, open a market or company and press <b>🔖 Save view</b>.</p>
      <a class="cta gold" href="#/dashboard">Go to the dashboard →</a></div>`;
    return;
  }
  if (!items.length) { list.innerHTML = `<div class="muted">No bookmarks match.</div>`; return; }
  list.innerHTML = items.map((b, i) => {
    const world = b.section === "world";
    const mets = !world && b.result && b.result.metrics ? b.result.metrics.slice(0, 3) : [];
    return `<div class="bm-card" style="--d:${Math.min(i, 12) * 40}ms" data-id="${b.id}">
      <div class="bm-top"><span class="bm-ic ${world ? "w" : ""}">${esc(world ? "🌐" : b.icon || "•")}</span>
        <div class="bm-t"><b>${esc(b.name)}</b><small>${esc(world ? "World View" + (b.hash ? " · " + b.hash.slice(1) : "") : (b.tool_name || b.tool) + (b.ticker ? " · " + b.ticker : ""))}</small></div></div>
      ${mets.length ? `<div class="bm-mets">${mets.map((m) => `<div><span>${esc(m.label)}</span><b>${esc(fmtv(m.value, m.fmt, b.result.currency))}</b></div>`).join("")}</div>` : ""}
      <textarea class="bm-note" placeholder="Add a note…" rows="2">${esc(b.note || "")}</textarea>
      <div class="bm-foot"><span class="muted">Saved ${ago(b.created)}${b.result ? " · with result" : ""}</span>
        <span class="acts"><button class="btn small" data-act="rename" title="Rename this bookmark">Rename</button><button class="btn small" data-act="del" title="Delete this bookmark">Delete</button>
        <button class="btn small gold" data-act="open">Open →</button></span></div>
    </div>`;
  }).join("");
  $$(".bm-card", list).forEach((card) => {
    const b = BM.items.find((x) => x.id === +card.dataset.id);
    $("[data-act=open]", card).addEventListener("click", () => openBookmark(b));
    $("[data-act=rename]", card).addEventListener("click", async () => {
      const name = prompt("New name:", b.name);
      if (!name || name === b.name) return;
      Object.assign(b, await apiPost("/api/ib/store/bookmark", { ...b, name: name.trim() })); drawBookmarks();
    });
    $("[data-act=del]", card).addEventListener("click", async () => {
      if (!confirm(`Delete the bookmark “${b.name}”?`)) return;
      await fetch("/api/ib/store/bookmark/" + b.id, { method: "DELETE" });
      BM.items = BM.items.filter((x) => x.id !== b.id); drawBookmarks();
    });
    $(".bm-note", card).addEventListener("change", async (e) => {
      Object.assign(b, await apiPost("/api/ib/store/bookmark", { ...b, note: e.target.value }));
      toast("Note saved");
    });
  });
}

function openBookmark(b) {
  if (!b) return;
  if (b.section === "world") {
    saveIB();
    WHERE.set("world", { hash: b.hash || "", tab: b.tab || null, scroll: 0, cp: 0, at: Date.now() });
    location.href = "/world" + (b.hash || "");
    return;
  }
  if (!S.byId[b.tool]) { toast(`That tool (${esc(b.tool)}) no longer exists.`); return; }
  const inputs = { ...(b.inputs || {}) };
  if (inputs.ticker) { S.ticker = inputs.ticker; LS.set("ticker", inputs.ticker); }
  S.values[b.tool] = { ...inputs, _prefilled_for: inputs.ticker || "" }; LS.set("values", S.values);
  S.restore = { tool: b.tool, scroll: 0, result: b.result || null, msg: `Opened bookmark “${b.name}”` };
  const target = "#/" + b.tool;
  if (location.hash === target) route(); else location.hash = target;
  if (inputs.ticker) setGlobalTicker(inputs.ticker, false);
}
