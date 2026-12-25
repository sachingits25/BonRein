/* Bonrein World View frontend */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const api = (u) => fetch(u).then((r) => { if (!r.ok) throw new Error(u + " " + r.status); return r.json(); });
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

/* Sectors in the house metals: golds, ivories, bronzes and stones, so the globe reads as one black-and-gold object.
   The two biggest sectors get the two strongest tones (gold, ivory); neighbours differ in lightness as well as hue. */
const SECTOR_COLORS = {
  "Technology": "#E8C766", "Financial Services": "#F7F3EA", "Healthcare": "#D9A08B",
  "Consumer Cyclical": "#C9822E", "Industrials": "#A9A397", "Communication Services": "#EADBB0",
  "Consumer Defensive": "#9FAF8C", "Energy": "#B4532F", "Basic Materials": "#8C6A3E",
  "Real Estate": "#F0B65A", "Utilities": "#C9CED3",
};
const OTHER = "#6E6A62";
const UP = "#3BC47E", DOWN = "#F0605D", GOLD = "#D4AF37";
const HOME = { lat: 28, lng: -80, altitude: 2.4 };
/* Markets come from the server's registry (src/markets.py); USA and India are known up front so nothing waits on it. */
const VIEW = { US: { lat: 37, lng: -96, altitude: 1.1 }, IN: { lat: 21, lng: 79, altitude: 0.75 } };
const NAME = { US: "United States", IN: "India" };
const MKT = { US: { code: "US", step: 0.75, scale: 1, currency: "USD", flag: "" }, IN: { code: "IN", step: 0.45, scale: 0.8, currency: "INR", flag: "" } };
const SUFFIX = { ".NS": "IN", ".BO": "IN", ".SZ": "CN" };
const SYM = { USD: "$", INR: "₹", EUR: "€", GBP: "£", JPY: "¥", CNY: "¥", HKD: "HK$", KRW: "₩", TWD: "NT$", CHF: "CHF ", SEK: "kr ",
  CAD: "C$", BRL: "R$", MXN: "MX$", AUD: "A$", SGD: "S$", SAR: "SAR ", ZAR: "R ", IDR: "Rp " };
const PRIMARY = ["US", "IN"];
let REGISTRY = [];
function setRegistry(list) {
  REGISTRY = list;
  for (const m of list) {
    MKT[m.code] = m; NAME[m.code] = m.name;
    VIEW[m.code] = { lat: m.view[0], lng: m.view[1], altitude: m.view[2] };
    if (m.suffix) SUFFIX[m.suffix] = m.code;
    const [o, c] = m.hours.map((h) => +h.slice(0, 2) * 60 + +h.slice(3));
    HOURS[m.tz] = [o, c];
  }
}
const sym = (mk) => SYM[(MKT[mk] || {}).currency] ?? "$";
const stepOf = (mk) => (MKT[mk] || {}).step ?? 0.5;
const colRadius = (mk) => Math.max(0.07, 0.373 * stepOf(mk));  // USA 0.28, India 0.17, as before
const cellRadius = (mk) => 0.48 * stepOf(mk);
const STRAT_COLORS = ["#8d8d8d", "#ffffff", UP, GOLD, DOWN, "#C9822E", "#D9A08B", "#EADBB0"];
const ico = (n) => `<svg class="i" aria-hidden="true"><use href="/static/icons.svg#${n}"/></svg>`;

const S = { data: {}, market: null, mode: "sector", view: "columns", selected: null, hover: null, quoteTimer: null,
  company: null, extra: null, live: null, chat: [], botCtx: null, fcMarket: "US", labMarket: "US", topFc: {} };

/* ------------------------------------------------------------------ formatting */
function money(v, mk, digits = 1) {
  if (v == null) return "–";
  const neg = v < 0 ? "-" : ""; v = Math.abs(v);
  if (mk === "IN") {
    if (v >= 1e12) return neg + "₹" + (v / 1e12).toFixed(digits) + " L Cr";
    if (v >= 1e7) return neg + "₹" + (v / 1e7).toLocaleString("en-IN", { maximumFractionDigits: 0 }) + " Cr";
    return neg + "₹" + v.toLocaleString("en-IN");
  }
  const cs = mk === "USD" ? "$" : sym(mk);  // money(v, "USD") formats a US-dollar amount whatever the market
  if (v >= 1e12) return neg + cs + (v / 1e12).toFixed(digits) + "T";
  if (v >= 1e9) return neg + cs + (v / 1e9).toFixed(digits) + "B";
  if (v >= 1e6) return neg + cs + (v / 1e6).toFixed(digits) + "M";
  return neg + cs + v.toFixed(2);
}
const price = (v, mk) => v == null ? "–" : sym(mk) + v.toLocaleString(mk === "IN" ? "en-IN" : "en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const pct = (v, d = 2) => v == null || isNaN(v) ? "–" : (v >= 0 ? "+" : "") + (v * 100).toFixed(d) + "%";
const pp = (v) => v == null ? "–" : Math.round(v * 100) + "%";
const cls = (v) => v == null ? "" : v >= 0 ? "up" : "down";
const num = (v, d = 2) => v == null ? "–" : (+v).toLocaleString("en-US", { maximumFractionDigits: d, minimumFractionDigits: d });
const marketOf = (t) => { const i = t.lastIndexOf("."); return (i > 0 && SUFFIX[t.slice(i)]) || "US"; };
const big = (v, mk) => v == null ? "–" : Math.abs(v) >= 1e6 ? money(v, mk) : num(v, 0);
const inUniverse = (t) => Object.keys(S.data).some((mk) => S.data[mk] && S.data[mk].companies.some((c) => c.t === t));

/* ------------------------------------------------------------------ cursor + trail
   Real blur (backdrop-filter) over the spinning globe cut it from 138 to 28 fps on laptop graphics, so there the
   trail is a soft haze. Over the normal page sections, which don't animate, it is a true blur. */
(function cursor() {
  const dot = $("#cursor-dot"), ring = $("#cursor-ring"), trail = $("#trail");
  const blobs = Array.from({ length: 8 }, () => { const b = document.createElement("div"); b.className = "blob"; trail.appendChild(b); return b; });
  let i = 0, mx = innerWidth / 2, my = innerHeight / 2, rx = mx, ry = my, lx = 0, ly = 0, hotEl = null;
  addEventListener("mousemove", (e) => {
    mx = e.clientX; my = e.clientY;
    dot.style.transform = `translate(${mx}px,${my}px)`;
    if (Math.hypot(mx - lx, my - ly) > 30 && !document.body.classList.contains("cp-open")) {
      const b = blobs[i++ % blobs.length], soft = !!e.target.closest?.("#hero");
      b.classList.toggle("soft", soft);
      b.animate([{ opacity: soft ? .5 : 1, transform: `translate(${mx}px,${my}px) scale(1)` }, { opacity: 0, transform: `translate(${mx}px,${my}px) scale(.35)` }], { duration: 800, easing: "ease-out" });
      lx = mx; ly = my;
    }
    if (e.target !== hotEl) {
      hotEl = e.target;
      ring.classList.toggle("hot", !!hotEl.closest?.(".interactive, button, input, textarea, a, .item, .p, .mrow, .fcard"));
    }
  }, { passive: true });
  (function follow() {
    rx += (mx - rx) * .25; ry += (my - ry) * .25;
    ring.style.transform = `translate(${rx}px,${ry}px)`;
    requestAnimationFrame(follow);
  })();
})();

/* ------------------------------------------------------------------ digital clocks */
const HOURS = { "America/New_York": [9 * 60 + 30, 16 * 60], "Asia/Kolkata": [9 * 60 + 15, 15 * 60 + 30] };
const fmts = {};
function tzParts(tz) {
  fmts[tz] ||= new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour12: false, weekday: "short", day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
  const o = {}; for (const p of fmts[tz].formatToParts(new Date())) o[p.type] = p.value;
  if (o.hour === "24") o.hour = "00";
  return o;
}
function hm(mins) { const h = Math.floor(mins / 60), m = Math.floor(mins % 60); return (h ? h + "h " : "") + String(m).padStart(2, "0") + "m"; }
function marketStatus(tz, o) {
  const [open, close] = HOURS[tz];
  const now = +o.hour * 60 + +o.minute + +o.second / 60;
  const weekday = !["Sat", "Sun"].includes(o.weekday);
  if (weekday && now >= open && now < close) return { open: true, text: "OPEN · closes in " + hm(close - now) };
  let mins;
  if (weekday && now < open) mins = open - now;
  else { const days = o.weekday === "Fri" ? 3 : o.weekday === "Sat" ? 2 : 1; mins = (24 * 60 - now) + (days - 1) * 24 * 60 + open; }
  return { open: false, text: "CLOSED · opens in " + hm(mins) };
}
/* How fresh a stock's last trade is, from the trade time itself (not from when we asked). */
function quoteNote(ts, mk, now = Date.now()) {
  if (!ts) return "No trade time from the feed";
  const age = (now - ts * 1000) / 60000, when = new Date(ts * 1000);
  const t = when.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (age < 2) return `Live · ${t} · ${mk === "US" ? "near real-time" : "exchange data may be delayed"}`;
  if (age < 25) return `Delayed ${Math.round(age)} min · last trade ${t}`;
  return `Last trade ${when.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" })} ${t} · market closed or no trades since`;
}
const clocks = $$(".clock").map((el) => {
  const d = $(".digits", el);
  d.innerHTML = "<span class=d></span><span class=d></span><span class=sep>:</span><span class=d></span><span class=d></span><span class=sep>:</span><span class='d ss'></span><span class='d ss'></span>";
  return { el, tz: d.dataset.tz, cells: $$(".d", d) };
});
function tickClocks() {
  for (const c of clocks) {
    const o = tzParts(c.tz), s = o.hour + o.minute + o.second;
    c.cells.forEach((cell, k) => { if (cell.textContent !== s[k]) { cell.textContent = s[k]; cell.classList.remove("tick"); void cell.offsetWidth; cell.classList.add("tick"); } });
    $(".date", c.el).textContent = `${o.weekday} ${o.day} ${o.month} ${o.year}`;
    const st = marketStatus(c.tz, o), stEl = $(".status", c.el);
    stEl.textContent = st.text; stEl.className = "status " + (st.open ? "open" : "closed");
  }
}
tickClocks();
setTimeout(() => { tickClocks(); setInterval(tickClocks, 1000); }, 1000 - (Date.now() % 1000));

/* ------------------------------------------------------------------ live prices: indices + tape */
let lastUpdate = null;
/* moving bars: set the time for one loop from its length, so the speed (pixels per second) is the same however long it is */
function setScrollSpeed(track, pxPerSecond) { requestAnimationFrame(() => { track.style.animationDuration = Math.max(60, track.scrollWidth / 2 / pxPerSecond) + "s"; }); }
$("#tape").addEventListener("click", (e) => { const el = e.target.closest(".tk"); if (el) openCompany(el.dataset.t); });
function flash(el, dir) {
  if (!el || !dir) return;
  el.classList.remove("flash-up", "flash-down"); void el.offsetWidth;
  el.classList.add(dir > 0 ? "flash-up" : "flash-down");
  setTimeout(() => el.classList.remove("flash-up", "flash-down"), 120);
}
async function refreshLive() {
  try {
    const d = await api("/api/live");
    S.live = d;
    for (const mk of ["US", "IN"]) {
      const box = $(`.indices[data-mk=${mk}]`);
      for (const x of d.indices[mk]) {
        let el = box.querySelector(`[data-t="${CSS.escape(x.t)}"]`);
        if (!el) { el = document.createElement("div"); el.className = "idx"; el.dataset.t = x.t; box.appendChild(el); }
        const prev = +el.dataset.v || null;
        el.innerHTML = `<b>${x.name}</b><span>${x.price == null ? "–" : num(x.price, x.t.includes("=X") ? 3 : 2)} <span class="${cls(x.chg)}">${pct(x.chg)}</span></span>`;
        if (prev && x.price && prev !== x.price) flash(el, x.price - prev);
        el.dataset.v = x.price;
      }
    }
    const track = $("#tape-track");
    if (!track.children.length && d.tape.length) {
      const html = d.tape.map((x) => `<span class="tk interactive" data-t="${x.t}"><em>${x.mk}</em><b>${x.sym}</b><span class=p></span> <span class=c></span></span>`).join("");
      track.innerHTML = html + html;
      setScrollSpeed(track, 16);
    }
    for (const x of d.tape) {
      $$(`.tk[data-t="${CSS.escape(x.t)}"]`, track).forEach((el) => {
        const prev = +el.dataset.v || null;
        $(".p", el).textContent = price(x.price, x.mk);
        const c = $(".c", el); c.textContent = pct(x.chg); c.className = "c " + cls(x.chg);
        if (prev && x.price && prev !== x.price) flash(el, x.price - prev);
        el.dataset.v = x.price;
      });
    }
    if (d.updated) lastUpdate = d.updated * 1000;
    renderBigIndices();
  } catch (e) { console.warn(e); }
}
/* The header pill never says LIVE unless a market it covers is open AND data arrived in the last minute. */
function liveState(now = Date.now()) {
  const open = Object.keys(HOURS).filter((tz) => marketStatus(tz, tzParts(tz)).open);
  const age = lastUpdate ? Math.max(0, Math.round((now - lastUpdate) / 1000)) : null;
  if (age == null) return { cls: "wait", text: "Connecting…" };
  if (age > 60) return { cls: "stale", text: `STALE · last update ${age >= 3600 ? Math.round(age / 3600) + "h" : Math.round(age / 60) + "m"} ago` };
  if (!open.length) return { cls: "closed", text: "MARKETS CLOSED · last prices" };
  const city = (tz) => (tz === "Asia/Kolkata" ? "Mumbai" : tz.split("/").pop().replace(/_/g, " "));
  const where = open.length <= 2 ? open.map(city).join(" & ") + " open" : `${open.length} markets open`;
  return { cls: "live", text: `LIVE · ${where} · ${age}s ago` };
}
setInterval(() => { const st = liveState(), pill = $(".live-pill"); pill.dataset.state = st.cls; $("#live-text").textContent = st.text; }, 1000);
refreshLive(); setInterval(refreshLive, 8000);

/* ------------------------------------------------------------------ globe */
let heroVisible = true;
const globe = Globe({ rendererConfig: { antialias: true, powerPreference: "high-performance" } })($("#globe"))
  .globeImageUrl("/vendor/earth-blue-marble.jpg").bumpImageUrl("/vendor/earth-topology.png").backgroundImageUrl("/vendor/night-sky.png")
  .showAtmosphere(true).atmosphereColor("#D4AF37").atmosphereAltitude(0.17)
  .pointLat("lat").pointLng("lng").pointAltitude("alt").pointRadius("r").pointColor("col").pointsMerge(true).pointResolution(18).enablePointerInteraction(false) // we do our own, much faster hover test (pickScreen)
  .pointsTransitionDuration(0)
  .ringLat("lat").ringLng("lng").ringMaxRadius("r").ringPropagationSpeed(1.4).ringRepeatPeriod("p")
  .ringColor((d) => (t) => d.c.replace("ALPHA", (1 - t).toFixed(2)))
  .arcStartLat("a").arcStartLng("b").arcEndLat("c").arcEndLng("d")
  .arcColor(() => ["rgba(212,175,55,0)", "rgba(232,199,102,.9)", "rgba(255,248,230,0)"])
  .arcDashLength(0.35).arcDashGap(1.2).arcDashAnimateTime(4500).arcStroke(0.3).arcAltitudeAutoScale(0.45)
  .htmlLat("lat").htmlLng("lng").htmlAltitude("alt")
  .htmlElement((d) => { const el = document.createElement("div"); el.className = "glabel"; el.innerHTML = `<b>${esc(d.sym)}</b>${esc(d.cap)}`; return el; });
/* Sharpness: draw above screen resolution and smooth edges, then step down only if the globe can't hold 60 fps. */
const QUALITY = [1, 1.25, 1.5, 1.75, 2];
let quality = QUALITY.filter((q) => q <= Math.max(1.5, Math.min(2, devicePixelRatio * 1.4))).length - 1;
function applyQuality() {
  const q = QUALITY[quality], comp = globe.postProcessingComposer();
  globe.renderer().setPixelRatio(q);
  for (const rt of [comp.renderTarget1, comp.renderTarget2]) if (rt.samples !== 4) { rt.samples = 4; rt.dispose(); }
  comp.setPixelRatio(q);
}
applyQuality();
(function watchFps() {
  let n = 0, t0 = performance.now(), slow = 0, last = t0;
  (function tick(t) {
    if (t - last > 250) { n = 0; t0 = t; slow = 0; } // tab was hidden or page was loading: ignore
    last = t; n++;
    if (t - t0 > 2000) {
      const fps = n * 1000 / (t - t0); n = 0; t0 = t; S.fps = fps;
      const active = heroVisible && !document.body.classList.contains("cp-open") && t > 12000;
      slow = active && fps < 60 ? slow + 1 : 0;
      if (slow >= 2 && quality > 0) { quality--; slow = 0; applyQuality(); console.info("globe quality ->", QUALITY[quality]); }
    }
    requestAnimationFrame(tick);
  })(t0);
})();
/* HD Earth in the house style. The 8192-pixel satellite map is recoloured on the graphics card (no new download):
   oceans become polished black with gold glints where the light catches them, land runs from dark bronze to gold,
   ice turns ivory, and city lights from the night map glow gold on top. Small map first, 8K swapped in when loaded. */
(function hdEarth() {
  const r = globe.renderer(), maxTex = r.capabilities.maxTextureSize, aniso = r.capabilities.getMaxAnisotropy();
  const img = new Image();
  img.onload = () => img.decode().catch(() => {}).then(() => globe.globeImageUrl(img.src));
  img.src = maxTex >= 8192 ? "/vendor/earth-8k.jpg" : "/vendor/earth-4k.jpg";
  const m = globe.globeMaterial();
  m.bumpScale = 5;
  if (m.specular) m.specular.setRGB(0.42, 0.33, 0.12);  // warm gold highlight
  m.shininess = 22;
  if (m.emissive) m.emissive.setRGB(1.0, 0.74, 0.28);    // colour of the city lights
  m.emissiveIntensity = 0;                                 // off until the night map has loaded
  m.onBeforeCompile = (sh) => {
    sh.fragmentShader = sh.fragmentShader
      .replace("#include <map_fragment>", `#include <map_fragment>
        float bwWater = 0.0;
        {
          vec3 s = pow(max(diffuseColor.rgb, vec3(0.0)), vec3(1.0 / 2.2));          // back to screen colour for the tests
          float l = dot(s, vec3(0.299, 0.587, 0.114));
          bwWater = smoothstep(0.015, 0.09, s.b - max(s.r, s.g * 0.92));            // blue-dominant = sea
          vec3 land = mix(vec3(0.075, 0.064, 0.048), vec3(0.50, 0.40, 0.21), smoothstep(0.06, 0.66, l)); // dark bronze -> antique gold
          land = mix(land, vec3(0.80, 0.77, 0.70), smoothstep(0.7, 0.92, l));      // snow and ice
          vec3 sea = vec3(0.022, 0.021, 0.019) + vec3(0.07, 0.055, 0.03) * smoothstep(0.1, 0.6, l); // shallows a touch lighter
          diffuseColor.rgb = pow(mix(land, sea, bwWater), vec3(2.2));
        }`)
      .replace("#include <specularmap_fragment>", `#include <specularmap_fragment>
        specularStrength = 0.15 + 0.85 * bwWater;`)
      .replace("#include <emissivemap_fragment>", `#ifdef USE_EMISSIVEMAP
        {
          vec4 em = texture2D(emissiveMap, vEmissiveMapUv);
          float city = smoothstep(0.006, 0.11, min(em.r, em.g) - 0.5 * em.b);         // yellow-white city light only, not the map's blue land
          totalEmissiveRadiance *= city * (1.0 - bwWater);                             // the uniform already carries the intensity
        }
        #endif`);
  };
  m.customProgramCacheKey = () => "bonrein-earth-v1";
  m.needsUpdate = true;
  // city lights: borrow three.js's Texture class from the map globe.gl already made
  (function lights() {
    if (!m.map) { setTimeout(lights, 300); return; }
    const night = new Image();
    night.onload = () => {
      const t = new m.map.constructor(night);
      t.colorSpace = m.map.colorSpace; t.anisotropy = aniso; t.needsUpdate = true;
      m.emissiveMap = t; m.emissiveIntensity = 1.4; m.needsUpdate = true;
    };
    night.src = "/vendor/earth-night.jpg";
  })();
  setInterval(() => { // sharpen the maps where the globe curves away at the edges
    for (const tex of [m.map, m.bumpMap, m.emissiveMap]) if (tex && tex.anisotropy < aniso) { tex.anisotropy = aniso; tex.needsUpdate = true; }
  }, 1500);
})();
globe.controls().autoRotate = true; globe.controls().autoRotateSpeed = 0.35; globe.controls().enableDamping = true;
globe.controls().enableZoom = false; // page scroll should scroll the page; zoom with the panel instead
globe.pointOfView(HOME);
if (location.search.includes("flat")) { $("#hero").style.height = "900px"; $("#hero").style.minHeight = "0"; } // screenshot/test mode
const sizeGlobe = () => globe.width($("#hero").clientWidth).height($("#hero").clientHeight);
sizeGlobe(); addEventListener("resize", sizeGlobe);
new IntersectionObserver(([e]) => {
  heroVisible = e.isIntersecting;
  if (heroVisible && !document.body.classList.contains("cp-open")) globe.resumeAnimation(); else globe.pauseAnimation();
}, { threshold: 0.02 }).observe($("#hero"));

function compColor(comp) {
  if (S.mode === "move") {
    const v = comp.chg ?? 0, a = Math.min(1, Math.abs(v) / 0.03);
    const base = v >= 0 ? [22, 199, 132] : [234, 57, 67];
    return `rgb(${base.map((c) => Math.round(110 + (c - 110) * (0.3 + 0.7 * a))).join(",")})`;
  }
  return SECTOR_COLORS[comp.s] || OTHER;
}
function fade(c, a = 0.25) {
  if (c.startsWith("#")) { const n = parseInt(c.slice(1), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; }
  return c.replace("rgb(", "rgba(").replace(")", `,${a})`);
}
const colHeight = (c, maxCap, mk) => 0.008 + 0.11 * Math.sqrt(c.mc / maxCap) * ((MKT[mk] || {}).scale ?? 1);
function renderPoints() {
  const pts = [];
  for (const mk of Object.keys(S.data)) {
    const D = S.data[mk]; if (!D) continue;
    const dim = S.market && S.market !== mk, maxCap = D.companies[0].mc;
    if (S.view === "land") {
      for (const [lat, lng, owner] of D.cells) {
        const comp = D.companies[owner], sel = comp.t === S.selected, col = compColor(comp);
        pts.push({ lat, lng, alt: sel ? 0.05 : 0.006, r: cellRadius(mk), col: dim ? "rgba(168,161,147,.22)" : S.selected && !sel ? fade(col, .3) : col });
      }
    } else {
      for (const comp of D.companies) {
        const sel = comp.t === S.selected, col = compColor(comp);
        pts.push({ lat: comp.lat, lng: comp.lng, alt: colHeight(comp, maxCap, mk), r: colRadius(mk) * (sel ? 1.8 : 1),
          col: dim ? "rgba(168,161,147,.28)" : S.selected && !sel ? fade(col, .35) : col });
      }
    }
  }
  globe.pointsData(pts);
}
function renderRings() {
  const rings = [];
  for (const mk of Object.keys(S.data)) {
    const D = S.data[mk]; if (!D) continue;
    D.companies.slice(0, PRIMARY.includes(mk) ? 2 : 1).forEach((c, k) => rings.push({ lat: c.lat, lng: c.lng, r: 3 + (3 - k) * .4, p: 1700 + k * 300, c: "rgba(232,199,102,ALPHA)" }));
  }
  globe.ringsData(rings);
}
function renderLabels() {
  const mk = S.market; if (!mk || !S.data[mk]) { globe.htmlElementsData([]); return; }
  const D = S.data[mk], maxCap = D.companies[0].mc, L = [];
  for (const c of D.companies) {
    if (L.length >= 10) break;
    if (L.some((p) => Math.hypot(p.lat - c.lat, p.lng - c.lng) < Math.max(0.25, 3.4 * stepOf(mk)))) continue;
    L.push({ lat: c.lat, lng: c.lng, sym: c.sym, cap: money(c.mc, mk, 1), alt: S.view === "land" ? 0.02 : colHeight(c, maxCap, mk) });
  }
  globe.htmlElementsData(L);
}
function renderArcs() {
  if (!S.data.US) return;  // routes from America's largest company to every other market's largest
  const a = S.data.US.companies[0];
  globe.arcsData(Object.keys(S.data).filter((mk) => mk !== "US").map((mk) => { const c = S.data[mk].companies[0]; return { a: a.lat, b: a.lng, c: c.lat, d: c.lng }; }));
}
/* Which company is under the mouse? Each column's 3D position is worked out once, then projected with one
   matrix multiply, so checking all 1,000 companies takes well under a millisecond. */
function columnCoords(c, maxCap, mk) {
  if (!c._a) {
    const a = globe.getCoords(c.lat, c.lng, 0), b = globe.getCoords(c.lat, c.lng, colHeight(c, maxCap, mk));
    c._a = [a.x, a.y, a.z]; c._b = [b.x, b.y, b.z];
  }
  return c;
}
function projector() {
  const cam = globe.camera(), v = cam.matrixWorldInverse.elements, p = cam.projectionMatrix.elements, m = new Float64Array(16);
  for (let col = 0; col < 4; col++) for (let row = 0; row < 4; row++)
    m[col * 4 + row] = p[row] * v[col * 4] + p[4 + row] * v[col * 4 + 1] + p[8 + row] * v[col * 4 + 2] + p[12 + row] * v[col * 4 + 3];
  const W = globe.width() / 2, H = globe.height() / 2;
  return ([x, y, z]) => {
    const w = m[3] * x + m[7] * y + m[11] * z + m[15];
    return [((m[0] * x + m[4] * y + m[8] * z + m[12]) / w + 1) * W, (1 - (m[1] * x + m[5] * y + m[9] * z + m[13]) / w) * H];
  };
}
function pickScreen(x, y) {
  let best = null, bd = 14 ** 2;
  if (S.view === "land") {
    const g = globe.toGlobeCoords(x, y); if (!g) return null;
    for (const mk of Object.keys(S.data)) {
      const D = S.data[mk]; if (!D) continue;
      const lim = (cellRadius(mk) * 1.67) ** 2;
      for (const [lat, lng, o] of D.cells) {
        const d = (lat - g.lat) ** 2 + ((lng - g.lng) * Math.cos(lat * Math.PI / 180)) ** 2;
        if (d < lim && (!best || d < best.d)) best = { mk, comp: D.companies[o], d };
      }
    }
    return best;
  }
  const cam = globe.camera().position, R2 = globe.getGlobeRadius() ** 2, proj = projector();
  for (const mk of Object.keys(S.data)) {
    const D = S.data[mk]; if (!D) continue;
    const maxCap = D.companies[0].mc;
    for (const c of D.companies) {
      const A = columnCoords(c, maxCap, mk)._a;
      if (A[0] * cam.x + A[1] * cam.y + A[2] * cam.z < R2) continue; // far side of the Earth
      const a = proj(A), b = proj(c._b);
      const vx = b[0] - a[0], vy = b[1] - a[1], len = vx * vx + vy * vy || 1;
      const t = Math.max(0, Math.min(1, ((x - a[0]) * vx + (y - a[1]) * vy) / len));
      const d = (x - a[0] - t * vx) ** 2 + (y - a[1] - t * vy) ** 2;
      if (d < bd) { bd = d; best = { mk, comp: c }; }
    }
  }
  return best;
}
const tooltip = $("#tooltip");
let downAt = null, moveRaf = null;
$("#globe").addEventListener("mousemove", (e) => {
  if (moveRaf || e.buttons) return; // no hover test while dragging
  moveRaf = requestAnimationFrame(() => {
    moveRaf = null;
    const hit = pickScreen(e.offsetX, e.offsetY), prev = S.hover && S.hover.t;
    S.hover = hit ? hit.comp : null;
    if (hit && hit.comp.t !== prev) {
      const c = hit.comp, mk = hit.mk;
      tooltip.innerHTML = `<div class=tt-name>${esc(c.n)}</div>
        <div class=tt-row><span>${c.sym} · ${mk}</span><b>${esc(c.s || "")}</b></div>
        <div class=tt-row><span>Market value</span><b>${money(c.mc, mk)}</b></div>
        <div class=tt-row><span>Last close</span><b>${price(c.px, mk)} <span class="${cls(c.chg)}">${pct(c.chg)}</span></b></div>
        <div class=tt-row><span>HQ</span><b>${esc(c.city || "–")}</b></div>
        <div class=tt-row><span></span><b style="color:var(--gold)">click to open ↗</b></div>`;
    }
    if (hit) {
      tooltip.style.left = Math.min(e.clientX + 18, innerWidth - 260) + "px";
      tooltip.style.top = Math.min(e.clientY + 18, innerHeight - 170) + "px";
    }
    tooltip.classList.toggle("show", !!hit);
    $("#cursor-ring").classList.toggle("hot", !!hit);
  });
});
$("#globe").addEventListener("mouseleave", () => { tooltip.classList.remove("show"); S.hover = null; });
$("#globe").addEventListener("pointerdown", (e) => { downAt = [e.clientX, e.clientY]; globe.controls().autoRotate = false; });
$("#globe").addEventListener("pointerup", (e) => {
  if (!downAt || Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) > 5) return;
  const hit = pickScreen(e.offsetX, e.offsetY); if (!hit) return;
  if (S.market !== hit.mk) chooseMarket(hit.mk); else openCompany(hit.comp.t);
});

/* ------------------------------------------------------------------ market selection + side panel */
async function loadMarkets() {
  for (const mk of PRIMARY) {
    S.data[mk] = await api("/api/globe/" + mk);
    $(`[data-count=${mk}]`).textContent = S.data[mk].companies.length;
    $(`[data-cap=${mk}]`).textContent = money(S.data[mk].total_mc, mk);
  }
  renderPoints(); renderRings(); renderArcs();
  loadWorld();
}
/* The other markets load in the background (the server builds them after USA and India), one by one. */
async function loadWorld() {
  let reg = [];
  try { reg = await api("/api/markets"); } catch { setTimeout(loadWorld, 10000); return; }
  setRegistry(reg);
  drawPicker(reg);
  let added = false;
  for (const m of reg) {
    if (!m.ready || S.data[m.code]) continue;
    try { S.data[m.code] = await api("/api/globe/" + m.code); added = true; } catch { /* still loading */ }
  }
  if (added) { renderPoints(); renderRings(); renderArcs(); drawSwitch(); }
  if (reg.some((m) => !m.ready)) setTimeout(loadWorld, 15000);
}
function drawPicker(reg) {
  const box = $("#world-picker"); if (!box) return;
  const others = reg.filter((m) => !PRIMARY.includes(m.code));
  box.innerHTML = others.map((m) => `<button class="wp interactive ${m.ready ? "" : "wait"}" data-mk="${m.code}" title="${esc(m.index_name)} · ${m.companies} companies">
      <span class=fl>${esc(m.code)}</span><span class=nm>${esc(m.name)}</span>
      <span class="ch ${cls(m.chg)}">${m.ready ? pct(m.chg, 1) : "…"}</span><i class="dot ${m.open ? "on" : ""}"></i></button>`).join("");
  $$(".wp", box).forEach((b) => b.addEventListener("click", () => S.data[b.dataset.mk] ? chooseMarket(b.dataset.mk) : toast(NAME[b.dataset.mk] + " is still loading…")));
  const n = reg.reduce((a, m) => a + m.companies, 0);
  if (n) $("#brand-tag").textContent = `${n.toLocaleString()} companies · ${reg.filter((m) => m.ready).length} markets · column height = market value`;
}
function readyMarkets() { return (REGISTRY.length ? REGISTRY.map((m) => m.code) : PRIMARY).filter((mk) => S.data[mk]); }
function drawSwitch() {
  const sel = $("#switch"); if (!sel) return;
  sel.innerHTML = readyMarkets().map((mk) => `<option value="${mk}" ${mk === S.market ? "selected" : ""}>${esc(NAME[mk] || mk)}</option>`).join("");
}
function stepMarket(dir) {
  const ready = readyMarkets();
  if (!S.market || ready.length < 2) return;
  chooseMarket(ready[(ready.indexOf(S.market) + dir + ready.length) % ready.length]);
}
function toast(msg) {  // the same toast as "Saved to Bonrein Bookmarks"
  const t = $("#ww-toast"); if (!t) return;
  t.textContent = msg; t.classList.add("show"); clearTimeout(t._t); t._t = setTimeout(() => t.classList.remove("show"), 2200);
}
function chooseMarket(mk) {
  S.market = mk;
  globe.controls().autoRotate = false;
  globe.pointOfView(VIEW[mk], 1800);
  $("#intro").classList.add("hide");
  renderPoints(); renderLabels();
  const D = S.data[mk];
  drawSwitch();
  $("#panel-title").textContent = NAME[mk];
  $("#panel-sub").textContent = `${D.companies.length} companies · ${money(D.total_mc, mk)} total · prices as of ${D.as_of}`;
  const sectors = {}; D.companies.forEach((c) => sectors[c.s] = (sectors[c.s] || 0) + c.mc);
  $("#legend").innerHTML = S.mode === "sector"
    ? Object.entries(sectors).sort((a, b) => b[1] - a[1]).map(([s, v]) => `<span><i style="background:${SECTOR_COLORS[s] || OTHER}"></i>${esc(s || "Other")} ${(v / D.total_mc * 100).toFixed(0)}%</span>`).join("")
    : `<span><i style="background:${DOWN}"></i>Down today</span><span><i style="background:${UP}"></i>Up today</span><span>brighter = bigger move</span>`;
  $("#top-list").innerHTML = D.companies.slice(0, 60).map((c, k) => `
    <div class="item interactive" data-t="${c.t}"><span class=rank>${k + 1}</span>
      <span class=nm>${esc(c.n)}<small>${c.sym} · ${esc(c.s || "")}</small></span>
      <span class=val>${money(c.mc, mk)}<small class="${cls(c.chg)}">${pct(c.chg)}</small></span></div>`).join("");
  $$("#top-list .item").forEach((el) => el.addEventListener("click", () => openCompany(el.dataset.t)));
  $("#panel").classList.add("show");
}
function backToGlobe() {
  S.market = null; S.selected = null;
  $("#panel").classList.remove("show"); $("#intro").classList.remove("hide");
  globe.pointOfView(HOME, 1600); globe.controls().autoRotate = true;
  renderPoints(); renderLabels();
  history.replaceState(null, "", location.pathname);
}
$$(".mk-card").forEach((b) => b.addEventListener("click", () => chooseMarket(b.dataset.mk)));
$("#back").addEventListener("click", backToGlobe);
$("#switch").addEventListener("change", (e) => chooseMarket(e.target.value));
addEventListener("keydown", (e) => {  // left / right arrows step through markets while one is open
  if (!S.market || /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName) || document.body.classList.contains("cp-open")) return;
  if (e.key === "ArrowRight") stepMarket(1); else if (e.key === "ArrowLeft") stepMarket(-1);
});
$$("#color-mode button").forEach((b) => b.addEventListener("click", () => {
  $$("#color-mode button").forEach((x) => x.classList.toggle("on", x === b));
  S.mode = b.dataset.mode; renderPoints(); if (S.market) chooseMarket(S.market);
}));
$$("#view-mode button").forEach((b) => b.addEventListener("click", () => {
  $$("#view-mode button").forEach((x) => x.classList.toggle("on", x === b));
  S.view = b.dataset.view; renderPoints(); renderLabels();
}));
let searchT;
$("#search").addEventListener("input", (e) => {
  clearTimeout(searchT);
  const q = e.target.value.trim();
  if (!q) { $("#search-results").innerHTML = ""; return; }
  searchT = setTimeout(async () => {
    const res = await api("/api/search?q=" + encodeURIComponent(q));
    $("#search-results").innerHTML = `<div class="res-box glass">${res.map((r) => `
      <div class="item interactive" data-t="${r.t}"><span class=rank>${r.mk}</span><span class=nm>${esc(r.n)}<small>${r.sym}</small></span><span class=val>${money(r.mc, r.mk)}</span></div>`).join("") || "<div class=item>No match</div>"}</div>`;
    $$("#search-results .item[data-t]").forEach((el) => el.addEventListener("click", () => { $("#search").value = ""; $("#search-results").innerHTML = ""; openCompany(el.dataset.t); }));
  }, 180);
});

/* ------------------------------------------------------------------ scroll reveal */
const revealObs = new IntersectionObserver((entries) => entries.forEach((e) => {
  if (!e.isIntersecting) return;
  e.target.classList.add("in");
  $$(".sbar .track i", e.target).forEach((i) => i.style.width = i.dataset.w);
}), { threshold: 0.12 });
$$(".reveal").forEach((el) => revealObs.observe(el));

/* ------------------------------------------------------------------ 01 markets today */
function renderBigIndices() {
  if (!S.live) return;
  for (const mk of ["US", "IN"]) {
    const el = $(`#bigidx-${mk}`); if (!el) continue;
    el.innerHTML = S.live.indices[mk].map((x) => `<div class=bigidx><span>${x.name}</span><div><b>${x.price == null ? "–" : num(x.price, x.t.includes("=X") ? 3 : 2)}</b> <span class="${cls(x.chg)}">${pct(x.chg)}</span></div></div>`).join("");
  }
}
const mrow = (r, mk) => `<div class="mrow interactive" data-t="${r.t}"><span class=n>${esc(r.n)}<small>${r.sym}</small></span><span class=v>${price(r.px, mk)}</span><span class="v ${cls(r.chg)}">${pct(r.chg)}</span></div>`;
async function loadMarketsToday() {
  const cols = [];
  for (const mk of ["US", "IN"]) {
    const m = await api("/api/movers/" + mk);
    const tot = m.breadth.up + m.breadth.down || 1;
    const maxAbs = Math.max(...m.sectors.map((s) => Math.abs(s.chg)), 0.005);
    cols.push(`<div>
      <div class=box style="margin-bottom:16px"><h3><span>${NAME[mk]} · indices (live)</span><span>${m.as_of}</span></h3><div id=bigidx-${mk}></div>
        <div style="margin-top:12px" class=note>${m.breadth.up} rose · ${m.breadth.down} fell</div>
        <div class=breadth><i style="width:${m.breadth.up / tot * 100}%;background:${UP}"></i><i style="width:${m.breadth.down / tot * 100}%;background:${DOWN}"></i></div></div>
      <div class=two style="gap:16px;margin-bottom:16px">
        <div class=box><h3>Top gainers</h3>${m.gainers.map((r) => mrow(r, mk)).join("")}</div>
        <div class=box><h3>Top losers</h3>${m.losers.map((r) => mrow(r, mk)).join("")}</div>
      </div>
      <div class=box><h3>Sectors (weighted by market value)</h3>${m.sectors.map((s) => {
        const w = Math.abs(s.chg) / maxAbs * 50;
        return `<div class=sbar><span>${esc(s.s)}</span><span class=track><i data-w="${w}%" style="${s.chg >= 0 ? "left:50%" : "right:50%"};background:${s.chg >= 0 ? UP : DOWN}"></i></span><span class="v ${cls(s.chg)}">${pct(s.chg)}</span></div>`;
      }).join("")}</div>
    </div>`);
  }
  $("#markets-body").innerHTML = cols.join("");
  $$("#markets-body .mrow").forEach((el) => el.addEventListener("click", () => openCompany(el.dataset.t)));
  renderWorldTable();
  renderBigIndices();
  if ($("#s-markets").classList.contains("in")) $$("#s-markets .sbar .track i").forEach((i) => i.style.width = i.dataset.w);
}

/* World markets: one row per market, biggest first, with its main index (live) and today's value-weighted move. */
async function renderWorldTable() {
  let reg;
  try { reg = await api("/api/markets"); } catch { return; }
  setRegistry(reg);
  let box = $("#world-table");
  if (!box) { box = document.createElement("div"); box.id = "world-table"; box.className = "box"; $("#markets-body").before(box); }
  const rows = reg.slice().sort((a, b) => b.total_mc_usd - a.total_mc_usd).map((m) => {
    const ix = (S.live?.indices?.[m.code] || [])[0] || {};
    return `<tr class="interactive" data-mk="${m.code}"><td><span class=fl>${esc(m.code)}</span> ${esc(m.name)}</td><td>${esc(ix.name || m.index_name)}</td>
      <td class=num>${ix.price == null ? "–" : num(ix.price, 2)}</td><td class="num ${cls(ix.chg)}">${pct(ix.chg)}</td>
      <td class="num ${cls(m.chg)}">${m.ready ? pct(m.chg) : "…"}</td><td class=num>${m.companies || "…"}</td>
      <td class=num>${m.total_mc_usd ? money(m.total_mc_usd, "USD") : "…"}</td><td>${m.open ? '<span class="up">● open</span>' : '<span class="muted">○ closed</span>'}</td></tr>`;
  }).join("");
  box.innerHTML = `<h3><span>World markets · ${reg.length} countries</span><span>value in US dollars · click a row to fly there</span></h3>
    <div class=wt-wrap><table class=wtable><thead><tr><th>Market</th><th>Main index</th><th class=num>Level</th><th class=num>Index today</th>
    <th class=num>Its companies today</th><th class=num>Companies</th><th class=num>Total value</th><th>Now</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  $$("#world-table tr[data-mk]").forEach((tr) => tr.addEventListener("click", () => {
    const mk = tr.dataset.mk;
    if (!S.data[mk]) { toast(NAME[mk] + " is still loading…"); return; }
    scrollTo({ top: 0, behavior: "smooth" }); setTimeout(() => chooseMarket(mk), 450);
  }));
}

/* ------------------------------------------------------------------ 02 forecast cards */
function fanSvg(f) {
  const all = [...f.p5, ...f.p95, f.price], lo = Math.min(...all), hi = Math.max(...all), n = f.p50.length;
  const X = (i) => (i / n) * 300, Y = (v) => 64 - ((v - lo) / (hi - lo || 1)) * 58;
  const band = `M${X(0)},${Y(f.price)} ` + f.p95.map((v, i) => `L${X(i + 1)},${Y(v)}`).join(" ") + " " + f.p5.map((v, i) => `L${X(n - i)},${Y(f.p5[n - 1 - i])}`).join(" ") + ` L${X(0)},${Y(f.price)} Z`;
  const med = `M${X(0)},${Y(f.price)} ` + f.p50.map((v, i) => `L${X(i + 1)},${Y(v)}`).join(" ");
  const up = f.p50.at(-1) >= f.price;
  return `<svg viewBox="0 0 300 70" preserveAspectRatio="none"><line x1=0 x2=300 y1=${Y(f.price)} y2=${Y(f.price)} stroke="#333" stroke-dasharray="3 3"/>
    <path d="${band}" fill="${up ? "rgba(22,199,132,.13)" : "rgba(234,57,67,.13)"}"/><path class=med d="${med}" fill=none stroke="${up ? UP : DOWN}" stroke-width=2 vector-effect=non-scaling-stroke /></svg>`;
}
function renderFcGrid() {
  const cards = S.topFc[S.fcMarket];
  if (!cards || !cards.length) { $("#fc-grid").innerHTML = `<div class=loading>Training models… (first run takes ~20s)</div>`; return; }
  $("#fc-grid").innerHTML = cards.map((f) => `<div class="fcard interactive" data-t="${f.t}">
      <div class=top><span class=nm>${esc(f.n)}</span><span class=sym>${f.sym}</span></div>
      <div class=sym>${price(f.price, f.mk)} today</div>
      ${fanSvg(f)}
      <div class=probs>
        <div>Higher in 1 week<b class="${f.week.p_up >= .5 ? "up" : "down"}">${pp(f.week.p_up)}</b><div class=pbar><i style="width:${f.week.p_up * 100}%"></i></div></div>
        <div>Higher in 1 month<b class="${f.month.p_up >= .5 ? "up" : "down"}">${pp(f.month.p_up)}</b><div class=pbar><i style="width:${f.month.p_up * 100}%"></i></div></div>
      </div>
      <div class=note style="margin-top:8px">Median 1-month move <span class="${cls(f.month.median_ret)}">${pct(f.month.median_ret, 1)}</span></div>
    </div>`).join("");
  $$("#fc-grid .fcard").forEach((el) => el.addEventListener("click", () => openCompany(el.dataset.t, "forecast")));
  const sec = $("#s-forecast"); if (sec.classList.contains("in")) { sec.classList.remove("in"); void sec.offsetWidth; sec.classList.add("in"); }
}
async function loadTopForecasts() {
  try { S.topFc = await api("/api/forecasts/top"); } catch (e) { /* retry below */ }
  renderFcGrid();
  if (!S.topFc.US || !S.topFc.IN || !S.topFc.US.length) setTimeout(loadTopForecasts, 6000);
}
$$("#fc-tabs button").forEach((b) => b.addEventListener("click", () => { $$("#fc-tabs button").forEach((x) => x.classList.toggle("on", x === b)); S.fcMarket = b.dataset.mk; renderFcGrid(); loadMlCard(); }));

/* model report card: how the ML model really scored on years it never saw */
let mlReport = null;
async function loadMlCard() {
  try { mlReport ||= await api("/api/ml/report"); } catch (e) { return; }
  const R = mlReport.report, res = R.results, mk = S.fcMarket, uw = res.up_week, um = res.up_month, bm = res.beat_month, bw = res.beat_week;
  const p1 = (v) => (v * 100).toFixed(1) + "%", pts = (v) => (v >= 0 ? "+" : "") + (v * 100).toFixed(1);
  const edge = (r) => r.accuracy - r.always_accuracy;
  const sure = (ci) => ci[0] > 0 ? "up" : ci[1] < 0 ? "down" : "";
  const row = (label, r) => `<tr><td>${label}</td><td>${p1(r.accuracy)}</td><td>${p1(r.always_accuracy)}</td><td class="${sure(r.accuracy_edge_ci)}">${pts(edge(r))} pts</td><td>${pts(r.accuracy_edge_ci[0])} to ${pts(r.accuracy_edge_ci[1])}</td></tr>`;
  const vs = (label, r) => `<tr><td>${label}</td><td>${p1(r.versus_old.old.accuracy)}</td><td>${p1(r.versus_old.new.accuracy)}</td><td>${r.versus_old.old.brier.toFixed(4)}</td><td>${r.versus_old.new.brier.toFixed(4)}</td></tr>`;
  const list = (rows) => rows.map((x) => `<div class="mrow interactive" data-t="${esc(x.t)}"><span class=n>${esc(x.n)}<small>${esc(x.sym)}</small></span><span></span><span class="v ${x.p_beat >= .5 ? "up" : "down"}">${p1(x.p_beat)}</span></div>`).join("");
  const k = mlReport.ranks[mk], pk = bm.picks[mk];
  $("#ml-card").innerHTML = `
    <div class=sec-title style="margin-top:34px"><span>Where the model sees the best and worst odds · next month · ${NAME[mk]}</span></div>
    <div class=two>
      <div class=box><h3>Most likely to beat the typical stock</h3>${list(k.top)}</div>
      <div class=box><h3>Least likely to beat the typical stock</h3>${list(k.bottom)}</div>
    </div>
    <p class=note>In the ${esc(R.exam)} test, the model's favourite fifth of ${mk === "IN" ? "Indian" : "US"} stocks did ${pct(pk.net_edge_per_year, 1)} a year against the average stock, after trading costs
      (95% range ${pct(pk.net_edge_ci[0], 1)} to ${pct(pk.net_edge_ci[1], 1)}${pk.net_edge_ci[0] <= 0 && pk.net_edge_ci[1] >= 0 ? ", so it could be luck" : ""}). Only today's index members are tested, which flatters results, especially in India.</p>
    <div class=sec-title style="margin-top:30px"><span>Model report card · trained on ${R.rows.toLocaleString()} examples from ${R.stocks} stocks · tested on ${esc(R.exam)}, which it never saw</span></div>
    <div class=two>
      <div class=box><h3>How often it is right, vs the obvious guess</h3>
        <table><tr><th>Question</th><th>Model right</th><th>Obvious guess</th><th>Difference</th><th>95% range</th></tr>${row("Up or down? 1 week", uw)}${row("Up or down? 1 month", um)}${row("Beats other stocks? 1 week", bw)}${row("Beats other stocks? 1 month", bm)}</table>
        <p class=note>Green means the gain is unlikely to be luck (its 95% range is above 0). Nobody reliably predicts whether a price goes up; ranking stocks against each other is a little easier. ${esc(R.note || "")}</p></div>
      <div class=box><h3>New model vs this app's old one (same stocks, same days)</h3>
        <table><tr><th>Ahead</th><th>Old right</th><th>New right</th><th>Old error</th><th>New error</th></tr>${vs("1 week", uw)}${vs("1 month", um)}</table>
        <p class=note>"Error" is the Brier score: how far the percentages were from what happened. Lower is better; a coin flip scores 0.25.</p></div>
    </div>`;
  $$("#ml-card .mrow").forEach((el) => el.addEventListener("click", () => openCompany(el.dataset.t)));
}

/* ------------------------------------------------------------------ 03 news (crawl + grid) */
function ago(iso) {
  const t = Date.parse(iso); if (!t) return "";
  const m = Math.round((Date.now() - t) / 60000);
  return m < 60 ? `${m}m ago` : m < 1440 ? `${Math.round(m / 60)}h ago` : `${Math.round(m / 1440)}d ago`;
}
const newsImg = (n, c = "") => n.img ? `<img class="nimg ${c}" src="${esc(n.img)}" alt="" loading=lazy referrerpolicy=no-referrer>` : "";
// broken thumbnails disappear (one listener instead of inline onerror, so the strict Content-Security-Policy holds)
document.addEventListener("error", (e) => { if (e.target?.classList?.contains("nimg")) e.target.remove(); }, true);
const newsTag = (n) => n.t && !n.t.startsWith("^") && inUniverse(n.t) ? `<span class=tag2 data-open="${esc(n.t)}">${esc(n.t.replace(".NS", ""))} ↗</span>` : "";
async function loadNews() {
  try {
    const d = await api("/api/news");
    if (!d.items.length) { setTimeout(loadNews, 8000); return; }
    const top = [...d.items].sort((a, b) => b.score - a.score).slice(0, 6);
    const latest = d.items.slice(0, 30);
    const list = [...latest, ...top.filter((n) => !latest.includes(n))];
    if (S.newsUpdated !== d.updated) {
      S.newsUpdated = d.updated;
      const crawl = latest.map((n) => `<a class=interactive href="#s-news" data-news="${esc(n.id)}"><b>${esc(n.source || "NEWS")}</b>${esc(n.title)}</a>`).join("");
      $("#crawl").innerHTML = crawl + crawl;
      setScrollSpeed($("#crawl"), 20);
      $("#news-grid").innerHTML = list.map((n) => `<a class="ncard interactive" id="news-${esc(n.id)}" href="${esc(n.url || "#")}" target=_blank rel=noopener>
        <div class=src>${esc(n.source || "")} · ${ago(n.date)}</div>
        <div class=nbody><div><div class=t>${esc(n.title)}</div><div class=s>${esc((n.summary || "").slice(0, 160))}</div></div>${newsImg(n)}</div>
        <div class=nfoot>${newsTag(n)}<span class=readmore>Read full article ↗</span></div></a>`).join("");
      $("#news-pop-list").innerHTML = top.map((n, k) => `<a class="npop interactive" href="#s-news" data-news="${esc(n.id)}"><span class=rank>${k + 1}</span>
        <span class=nt>${esc(n.title)}<small>${esc(n.source || "")} · ${ago(n.date)}</small></span>${newsImg(n, "small")}</a>`).join("");
    }
    $("#news-upd").textContent = d.updated ? `Updated ${new Date(d.updated * 1000).toLocaleTimeString()}` : "";
  } catch (e) { console.warn(e); }
  setTimeout(loadNews, 300000);
}
/* clicking a headline (moving bar or pop-up) scrolls to that story in the news section and highlights it */
function goToNews(id) {
  toggleNewsPop(false);
  const card = document.getElementById("news-" + id); if (!card) return;
  $("#s-news").classList.add("in");
  card.scrollIntoView({ behavior: "smooth", block: "center" });
  $$(".ncard.focus").forEach((c) => c.classList.remove("focus"));
  card.classList.add("focus");
  setTimeout(() => card.classList.remove("focus"), 6000);
}
function toggleNewsPop(on = !$("#news-pop").classList.contains("show")) {
  $("#news-pop").classList.toggle("show", on); $("#news-btn").setAttribute("aria-expanded", on);
}
$("#news-btn").addEventListener("click", () => toggleNewsPop());
document.addEventListener("click", (e) => {
  const n = e.target.closest("[data-news]"), open = e.target.closest("#news-grid [data-open]");
  if (n) { e.preventDefault(); goToNews(n.dataset.news); }
  else if (open) { e.preventDefault(); openCompany(open.dataset.open); }
  else if (!e.target.closest("#news-pop, #news-btn")) toggleNewsPop(false);
});

/* ------------------------------------------------------------------ charts helpers */
const CHART_OPTS = {
  layout: { background: { color: "transparent" }, textColor: "#8d8d8d", fontFamily: '"Helvetica Neue", "Helvetica Web", Helvetica, Arial, sans-serif' },
  grid: { vertLines: { color: "#141414" }, horzLines: { color: "#141414" } },
  rightPriceScale: { borderColor: "#262626" }, timeScale: { borderColor: "#262626", minBarSpacing: 0.001 }, crosshair: { mode: 0 },
};
let charts = [];
function newChart(el, extra = {}, keep = false) {
  const c = LightweightCharts.createChart(el, { ...CHART_OPTS, ...extra, width: el.clientWidth, height: el.clientHeight });
  if (!keep) charts.push(c); return c;
}
function clearCharts() { charts.forEach((c) => { try { c.remove(); } catch (e) { /* gone */ } }); charts = []; }
addEventListener("resize", () => charts.forEach((c) => { const el = c.chartElement().parentElement; c.applyOptions({ width: el.clientWidth }); }));
const tstr = (t) => typeof t === "string" ? t : typeof t === "object" ? `${t.year}-${String(t.month).padStart(2, "0")}-${String(t.day).padStart(2, "0")}` : new Date(t * 1000).toISOString().slice(0, 10);
const statBox = (label, value, c = "") => `<div class=stat><span>${label}</span><b class="${c}">${value}</b></div>`;
function verdictClass(v) {
  if (/BUY|HOLD|Strong|Calm|Stretched down|[34]\/4/.test(v)) return "good";
  if (/CASH|Weak|Wild|Stretched up|[01]\/4/.test(v)) return "bad";
  return "";
}

/* ------------------------------------------------------------------ 04 strategy lab (inline) */
let labChart = null;
async function loadLab() {
  const mk = S.labMarket;
  $("#lab-body").innerHTML = `<div class=loading>Loading backtests…</div>`;
  const d = await api("/api/strategy/" + mk);
  const names = Object.keys(d.curves), rows = d.summary.slice().sort((a, b) => b.Sharpe - a.Sharpe);
  $("#lab-body").innerHTML = `
    <div class=box><h3><span>Growth of 1 (log scale) · ${d.dates[0]} → ${d.dates.at(-1)}</span></h3><div class=chart style="height:360px" id=lab-chart></div>
    <div class=warn>${ico("warn")} ${esc(d.survivorship_note)}</div>
    <table><tr><th>Strategy</th><th>CAGR</th><th>Volatility</th><th>Sharpe</th><th>Worst fall</th><th>Worst year</th><th>Up years</th><th>1 →</th></tr>
      ${rows.map((r) => `<tr><td><i style="background:${STRAT_COLORS[names.indexOf(r.strategy)]}"></i>${esc(r.strategy)}</td><td>${r["CAGR %"]}%</td><td>${r["Volatility %"]}%</td><td>${r.Sharpe}</td>
        <td class=down>${r["Max drawdown %"]}%</td><td class=down>${r["Worst year %"]}%</td><td>${r["Positive years %"]}%</td><td>${r["Rs/$1 became"]}</td></tr>`).join("")}</table></div>
    <div class=box style="margin-top:16px"><h3>What each strategy would buy today</h3>
    <div class=picks>${Object.entries(d.picks).map(([k, v]) => `<div class=lens><div class=fund>${esc(k)}</div>
      ${v.map((p) => `<div class="p interactive" data-t="${p.t}"><span>${esc(p.n)}</span><span>${(p.w * 100).toFixed(1)}%</span></div>`).join("")}</div>`).join("")}</div></div>`;
  if (labChart) { try { labChart.remove(); } catch (e) { /* gone */ } }
  labChart = newChart($("#lab-chart"), { rightPriceScale: { borderColor: "#262626", mode: 1 } }, true);
  names.forEach((n, k) => labChart.addLineSeries({ color: STRAT_COLORS[k], lineWidth: n.includes("index") ? 2.5 : 1.5, priceLineVisible: false })
    .setData(d.dates.map((t, i) => ({ time: t, value: d.curves[n][i] })).filter((p) => p.value)));
  requestAnimationFrame(() => setTimeout(() => labChart.timeScale().fitContent(), 60));
  $$("#lab-body .p").forEach((el) => el.addEventListener("click", () => openCompany(el.dataset.t)));
}
$$("#lab-tabs button").forEach((b) => b.addEventListener("click", () => { $$("#lab-tabs button").forEach((x) => x.classList.toggle("on", x === b)); S.labMarket = b.dataset.mk; loadLab(); }));

/* ------------------------------------------------------------------ company page (solid) */
async function openCompany(t, focus) {
  t = t.toUpperCase();
  const mk = marketOf(t);
  if (!S.data[mk]) return;
  if (S.market !== mk) chooseMarket(mk);
  S.selected = t; S.extra = null; renderPoints();
  history.replaceState(null, "", "#" + t);
  const comp = S.data[mk].companies.find((c) => c.t === t);
  const cp = $("#cp");
  cp.innerHTML = `<div class=loading>Loading ${esc(comp?.n || t)}: full history, forecast, financials, news…</div>`;
  cp.classList.add("show"); cp.scrollTop = 0;
  document.body.classList.add("cp-open");
  globe.pauseAnimation();
  clearCharts(); clearInterval(S.quoteTimer);
  let d;
  try { d = await api("/api/company/" + encodeURIComponent(t)); }
  catch (e) { cp.innerHTML = `<div class=loading>Could not load ${esc(t)}</div>`; return; }
  if (S.selected !== t) return;
  S.company = d;
  renderCompanyPage(d, mk);
  setBotContext(t, d.name);
  // New: the trusted model (sealed-test track record). Falls back to the older forecast if this stock has none.
  api("/api/qforecast/" + encodeURIComponent(t)).then((f) => {
    if (S.selected !== t || !window.QF) return;
    const h3 = $("#fc-card h3"); if (h3) h3.innerHTML = "<span>Forecast · next day, week and month</span>";
    QF.render($("#fc-body"), f);
  }).catch(() => api("/api/forecast/" + encodeURIComponent(t)).then((f) => { if (S.selected === t) renderForecast(d, f, mk); })
    .catch(() => { $("#fc-body").innerHTML = "<div class=note>Forecast unavailable.</div>"; }));
  api("/api/company/" + encodeURIComponent(t) + "/extra").then((x) => {
    if (S.selected !== t) return;
    S.extra = x; renderHeaderExtra(x, mk); if (S.tab !== "overview") renderTab(S.tab); else showLeaders();
  }).catch(() => {});
  if (focus === "forecast") setTimeout(() => $("#fc-card") && $("#fc-card").scrollIntoView({ behavior: "smooth" }), 400);
}
function closeCompany() {
  $("#cp").classList.remove("show"); document.body.classList.remove("cp-open");
  S.selected = null; clearInterval(S.quoteTimer); clearCharts();
  if (heroVisible) globe.resumeAnimation();
  renderPoints(); setBotContext(null);
  if (S.market) { globe.pointOfView(VIEW[S.market], 1000); history.replaceState(null, "", "#" + S.market); }
}

function renderCompanyPage(d, mk) {
  const st = d.stats, score = Math.round((d.quant_score || 0) * 100);
  const firstYear = +d.history.d[0].slice(0, 4), lastYear = +d.history.d.at(-1).slice(0, 4);
  const decades = []; for (let y = Math.floor(firstYear / 10) * 10; y <= lastYear; y += 10) decades.push(y);
  S.tab = "overview";
  $("#cp").innerHTML = `
  <div class=cp-top>
    <button class="ghost interactive" id=cp-back>← Back</button>
    <div class=grow><div class=co-name>${esc(d.name)}</div>
      <div class=co-meta>${d.sym} · ${mk === "IN" ? "NSE India" : mk === "US" ? "NYSE / NASDAQ" : esc(NAME[mk] || mk)} · ${esc(d.sector || "")}${d.industry ? " · " + esc(d.industry) : ""} · ${esc([d.city, d.country].filter(Boolean).join(", "))}</div></div>
    <div><span class=co-price id=live-price>${price(d.history.c.at(-1), mk)}</span><span class=co-chg id=live-chg></span><div class=co-live id=live-note>fetching live quote…</div></div>
    <div class=cp-mini>Market value<b>${money(d.market_cap, mk)}</b></div>
    <div class=cp-mini id=hdr-target>Analyst target<b>–</b></div>
    <div class=score style="--p:${score}" role="img" title="Style score ${score}/100: momentum, trend, quality and calm combined. It describes the stock; it has not been tested as a forecast. For the tested forecast see the card below." aria-label="Style score ${score} out of 100: describes the stock, not a forecast"><div>${score}<small>STYLE</small></div></div>
    <button class="accent interactive" id=cp-ask>Ask AI</button>
  </div>
  <div class=cp-body>
    <div class=card id=fc-card>
      <h3><span>AI / ML forecast · next week and month</span>
        <span class=toolbar style="margin:0"><button class="chip interactive on" data-hz=week>Next 7 days</button><button class="chip interactive" data-hz=month>Next month</button><button class="chip interactive" id=fc-replay>↻ Replay</button></span></h3>
      <div id=fc-body><div class=loading>Training a model on ${st.years} years of ${esc(d.sym)} prices…</div></div>
    </div>

    <div class=card>
      <h3><span>Price history · ${esc(d.history.d[0])} → ${esc(d.history.d.at(-1))} (${st.years} years)</span></h3>
      <div class=toolbar id=ranges>
        ${["1M", "6M", "YTD", "1Y", "3Y", "5Y", "10Y", "20Y", "MAX"].map((r) => `<button class="chip interactive" data-r=${r}>${r}</button>`).join("")}
        <span class=sep></span>${decades.map((y) => `<button class="chip interactive" data-dec=${y}>${y}s</button>`).join("")}
      </div>
      <div class=toolbar>
        <button class="chip interactive on" data-type=candle>Candles</button><button class="chip interactive" data-type=line>Line</button><span class=sep></span>
        <button class="chip interactive on" data-ov=ma50>MA 50</button><button class="chip interactive on" data-ov=ma200>MA 200</button>
        <button class="chip interactive on" data-ov=vol>Volume</button><button class="chip interactive on" data-ov=log>Log scale</button><span class=sep></span>
        <input type=date id=from class=interactive min="${d.history.d[0]}" max="${d.history.d.at(-1)}"> → <input type=date id=to class=interactive min="${d.history.d[0]}" max="${d.history.d.at(-1)}">
        <button class="chip interactive" id=apply-range>Show</button>
      </div>
      <div class="chart big" id=price-chart></div>
      <div class=period id=period></div>
    </div>


    <div class=cp-two>
      <div class=card><h3>Every year's return (click a bar to zoom the chart)</h3><div class="chart mid" id=year-chart></div></div>
      <div class=card><h3>Distance below all-time high (crashes and recoveries)</h3><div class="chart mid" id=dd-chart></div></div>
    </div>

    <div class=card>
      <div class=tabs id=tabs>
        ${[["overview", "Overview"], ["lenses", "Fund lenses"], ["financials", "Financials"], ["dividends", "Dividends & splits"], ["analysts", "Analysts & owners"], ["news", "News"], ["all", "All data"]]
          .map(([k, v]) => `<button class="interactive ${k === "overview" ? "on" : ""}" data-tab=${k}>${v}</button>`).join("")}
      </div>
      <div id=tab-body></div>
    </div>
  </div>`;
  $("#cp-back").addEventListener("click", closeCompany);
  $("#cp-ask").addEventListener("click", () => openBot());
  $$("#tabs button").forEach((b) => b.addEventListener("click", () => { $$("#tabs button").forEach((x) => x.classList.toggle("on", x === b)); renderTab(b.dataset.tab); }));
  buildPriceChart(d); buildYearChart(d); buildDrawdownChart(d); renderTab("overview");
  const pollQuote = async () => {
    try {
      const q = await api("/api/quote/" + encodeURIComponent(d.ticker));
      if (S.selected !== d.ticker || !q.price) return;
      const el = $("#live-price"), prev = +el.dataset.v || null;
      el.textContent = price(q.price, mk);
      const c = $("#live-chg"); c.textContent = pct(q.chg); c.className = "co-chg " + cls(q.chg);
      if (prev && prev !== q.price) flash(el, q.price - prev);
      el.dataset.v = q.price;
      if (window.QF) QF.live(q.price, d.ticker);
      $("#live-note").textContent = quoteNote(q.ts, mk);
    } catch (e) { /* ignore */ }
  };
  pollQuote(); S.quoteTimer = setInterval(pollQuote, 15000);
}
function renderHeaderExtra(x, mk) {
  const tg = x.targets;
  if (tg && tg.mean && tg.current) $("#hdr-target").innerHTML = `Analyst target<b>${price(tg.mean, mk)} <span class="${cls(tg.mean / tg.current - 1)}" style="font-size:11px">${pct(tg.mean / tg.current - 1, 0)}</span></b>`;
}

function buildPriceChart(d) {
  const H = d.history, n = H.d.length;
  const ch = newChart($("#price-chart"), { rightPriceScale: { borderColor: "#262626", mode: 1 } });
  const sma = (k) => { const out = []; let s = 0; for (let i = 0; i < n; i++) { s += H.c[i]; if (i >= k) s -= H.c[i - k]; if (i >= k - 1) out.push({ time: H.d[i], value: s / k }); } return out; };
  const series = {
    candle: ch.addCandlestickSeries({ upColor: UP, downColor: DOWN, borderVisible: false, wickUpColor: UP, wickDownColor: DOWN, priceLineVisible: false }),
    line: ch.addAreaSeries({ lineColor: "#fff", topColor: "rgba(255,255,255,0.18)", bottomColor: "rgba(255,255,255,0)", lineWidth: 2, priceLineVisible: false, visible: false }),
    ma50: ch.addLineSeries({ color: GOLD, lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }),
    ma200: ch.addLineSeries({ color: "#9e9e9e", lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }),
    vol: ch.addHistogramSeries({ priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false }),
  };
  ch.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
  series.candle.setData(H.d.map((t, i) => ({ time: t, open: H.o[i], high: H.h[i], low: H.l[i], close: H.c[i] })).filter((p) => p.open && p.high && p.low && p.close));
  series.line.setData(H.d.map((t, i) => ({ time: t, value: H.c[i] })));
  series.ma50.setData(sma(50)); series.ma200.setData(sma(200));
  series.vol.setData(H.d.map((t, i) => ({ time: t, value: H.v[i], color: H.c[i] >= (H.c[i - 1] ?? H.c[i]) ? "rgba(22,199,132,.35)" : "rgba(234,57,67,.35)" })));
  $$("[data-type]").forEach((b) => b.addEventListener("click", () => {
    $$("[data-type]").forEach((x) => x.classList.toggle("on", x === b));
    series.candle.applyOptions({ visible: b.dataset.type === "candle" }); series.line.applyOptions({ visible: b.dataset.type === "line" });
  }));
  $$("[data-ov]").forEach((b) => b.addEventListener("click", () => {
    b.classList.toggle("on"); const on = b.classList.contains("on");
    if (b.dataset.ov === "log") ch.priceScale("right").applyOptions({ mode: on ? 1 : 0 }); else series[b.dataset.ov].applyOptions({ visible: on });
  }));
  const setRange = (from, to, btn) => {
    $$("#ranges .chip").forEach((x) => x.classList.toggle("on", x === btn));
    from = from < H.d[0] ? H.d[0] : from; to = to > H.d.at(-1) ? H.d.at(-1) : to;
    ch.timeScale().setVisibleRange({ from, to }); $("#from").value = from; $("#to").value = to;
  };
  S.setRange = setRange;
  const last = H.d.at(-1);
  $$("#ranges [data-r]").forEach((b) => b.addEventListener("click", () => {
    const r = b.dataset.r;
    if (r === "MAX") return setRange(H.d[0], last, b);
    if (r === "YTD") return setRange(last.slice(0, 4) + "-01-01", last, b);
    const f = new Date(last);
    if (r.endsWith("M")) f.setMonth(f.getMonth() - parseInt(r)); else f.setFullYear(f.getFullYear() - parseInt(r));
    setRange(f.toISOString().slice(0, 10), last, b);
  }));
  $$("#ranges [data-dec]").forEach((b) => b.addEventListener("click", () => { const y = +b.dataset.dec; setRange(`${y}-01-01`, `${y + 9}-12-31`, b); }));
  $("#apply-range").addEventListener("click", () => { if ($("#from").value && $("#to").value) setRange($("#from").value, $("#to").value, null); });
  const periodStats = (from, to) => {
    const a = H.d.findIndex((x) => x >= from); let b = H.d.length - 1; while (b > 0 && H.d[b] > to) b--;
    if (a < 0 || b - a < 2) return;
    const c = H.c.slice(a, b + 1), yrs = (b - a) / 252;
    let peak = c[0], mdd = 0, best = -1, worst = 1, bestD = "", worstD = "", s = 0, s2 = 0;
    for (let i = 1; i < c.length; i++) {
      const r = c[i] / c[i - 1] - 1;
      if (Math.abs(r) < 0.8) { s += r; s2 += r * r; if (r > best) { best = r; bestD = H.d[a + i]; } if (r < worst) { worst = r; worstD = H.d[a + i]; } }
      peak = Math.max(peak, c[i]); mdd = Math.min(mdd, c[i] / peak - 1);
    }
    const m = s / (c.length - 1), vol = Math.sqrt(Math.max(0, s2 / (c.length - 1) - m * m)) * Math.sqrt(252), tot = c.at(-1) / c[0] - 1;
    $("#period").innerHTML = statBox("Period", `${H.d[a].slice(0, 7)} → ${H.d[b].slice(0, 7)}`) +
      statBox("Return", tot > 9 ? "×" + Math.round(tot + 1).toLocaleString() : pct(tot, 1), cls(tot)) +
      statBox("Per year", yrs > 0.9 ? pct((1 + tot) ** (1 / yrs) - 1, 1) : "–", cls(tot)) + statBox("Worst fall", pct(mdd, 1), "down") +
      statBox("Yearly swings", pct(vol, 0).replace("+", "")) +
      statBox("Best day", `${pct(best, 1)} <small style="font-size:10px;color:var(--muted)">${bestD}</small>`, "up") +
      statBox("Worst day", `${pct(worst, 1)} <small style="font-size:10px;color:var(--muted)">${worstD}</small>`, "down");
  };
  let pT;
  ch.timeScale().subscribeVisibleTimeRangeChange((r) => { if (!r) return; clearTimeout(pT); pT = setTimeout(() => periodStats(tstr(r.from), tstr(r.to)), 120); });
  requestAnimationFrame(() => setTimeout(() => setRange(H.d[0], last, $("#ranges [data-r=MAX]")), 50));
}
function buildYearChart(d) {
  const ch = newChart($("#year-chart"));
  ch.addHistogramSeries({ priceFormat: { type: "percent" }, priceLineVisible: false })
    .setData(d.yearly.map(([y, v]) => ({ time: `${y}-07-01`, value: +(v * 100).toFixed(1), color: v >= 0 ? "rgba(22,199,132,.85)" : "rgba(234,57,67,.85)" })));
  requestAnimationFrame(() => setTimeout(() => ch.timeScale().fitContent(), 50));
  ch.subscribeClick((p) => { if (p.time && S.setRange) { const y = tstr(p.time).slice(0, 4); S.setRange(`${y}-01-01`, `${y}-12-31`, null); $("#price-chart").scrollIntoView({ behavior: "smooth", block: "center" }); } });
}
function buildDrawdownChart(d) {
  const H = d.history; let peak = 0; const dd = [];
  for (let i = 0; i < H.c.length; i++) { peak = Math.max(peak, H.c[i]); if (i % 3 === 0 || i === H.c.length - 1) dd.push({ time: H.d[i], value: +((H.c[i] / peak - 1) * 100).toFixed(2) }); }
  const ch = newChart($("#dd-chart"));
  ch.addAreaSeries({ lineColor: DOWN, topColor: "rgba(234,57,67,0.04)", bottomColor: "rgba(234,57,67,0.35)", lineWidth: 1.5, priceLineVisible: false, priceFormat: { type: "percent" } }).setData(dd);
  requestAnimationFrame(() => setTimeout(() => ch.timeScale().fitContent(), 50));
}

/* ---------- animated forecast ---------- */
function renderForecast(d, f, mk) {
  const body = $("#fc-body");
  if (f.error) { body.innerHTML = `<div class=note>${esc(f.error)}</div>`; return; }
  body.innerHTML = `<div class=fc-wrap>
      <div><canvas class=fc-canvas id=fc-canvas></canvas><div class=days id=fc-days></div></div>
      <div class=fc-side id=fc-side></div>
    </div>`;
  let hz = "week";
  const show = () => { drawSide(f, hz, mk); animateForecast($("#fc-canvas"), d, f, hz, mk); };
  $$("#fc-card [data-hz]").forEach((b) => b.addEventListener("click", () => { $$("#fc-card [data-hz]").forEach((x) => x.classList.toggle("on", x === b)); hz = b.dataset.hz; show(); }));
  $("#fc-replay").addEventListener("click", show);
  const obs = new IntersectionObserver(([e]) => { if (e.isIntersecting) { show(); obs.disconnect(); } }, { threshold: 0.35 });
  obs.observe($("#fc-canvas"));
}
function drawSide(f, hz, mk) {
  const h = f[hz], ml = h.ml, label = hz === "week" ? "1 week" : "1 month";
  const beat = ml.test_accuracy != null ? ml.test_accuracy - ml.always_up_accuracy : null;
  $("#fc-side").innerHTML = `
    <div class=lbl>Chance the price is higher in ${label}</div>
    <div class="big ${h.p_up >= .5 ? "up" : "down"}" id=fc-big>0%</div>
    <div class=gauge><i id=fc-gauge></i></div>
    <div class=legend-inline><span class=down>lower ${pp(1 - h.p_up)}</span><span style="margin-left:auto" class=up>higher ${pp(h.p_up)}</span></div>
    <div class=fc-rows style="margin-top:12px">
      <div class=r><span>Most likely price (median)</span><b>${price(h.median, mk)} <span class="${cls(h.median_ret)}">${pct(h.median_ret, 1)}</span></b></div>
      <div class=r><span>90% likely range</span><b>${price(h.range_90[0], mk)} – ${price(h.range_90[1], mk)}</b></div>
      <div class=r><span>Chance of +5% or more</span><b class=up>${pp(h.p_gain_5)}</b></div>
      <div class=r><span>Chance of −5% or worse</span><b class=down>${pp(h.p_loss_5)}</b></div>
      <div class=r><span>Touches +5% at some point</span><b>${pp(h.p_touch_up_5)}</b></div>
      <div class=r><span>Touches −5% at some point</span><b>${pp(h.p_touch_down_5)}</b></div>
    </div>
    ${ml.p_beat == null ? "" : `<div class=fc-rows><div class=r><span>Chance it beats the typical ${mk === "IN" ? "Indian" : "US"} stock</span><b class="${ml.p_beat >= .5 ? "up" : "down"}">${(ml.p_beat * 100).toFixed(1)}%</b></div></div>`}
    <div class=honest><b>How much to trust this:</b> any stock in this market is higher after ${label} about <b>${pp(ml.base_rate)}</b> of the time.
      Tested on ${esc(ml.exam || "")} (years it never saw), the model called direction right <b>${((ml.test_accuracy || 0) * 100).toFixed(1)}%</b> of the time vs
      <b>${((ml.always_up_accuracy || 0) * 100).toFixed(1)}%</b> for always guessing "up": ${beat > 0.01 ? "a small edge" : "no real edge"}. ${esc(f.method)}</div>
    <button class="ghost interactive" style="margin-top:12px;width:100%" id=fc-ask>Ask AI to explain this forecast</button>`;
  requestAnimationFrame(() => setTimeout(() => { $("#fc-gauge").style.width = (h.p_up * 100) + "%"; }, 50));
  const big = $("#fc-big"), target = h.p_up * 100, t0 = performance.now();
  (function count(now) { const k = Math.min(1, (now - t0) / 1400); big.textContent = Math.round(target * (1 - (1 - k) ** 3)) + "%"; if (k < 1) requestAnimationFrame(count); })(t0);
  $("#fc-ask").addEventListener("click", () => openBot(`Explain the ${label} forecast for ${S.company.name}: what is driving it, and how much should I trust it?`));
}
let fcAnim = null;
function animateForecast(cv, d, f, hz, mk) {
  cancelAnimationFrame(fcAnim);
  const H = hz === "week" ? 5 : 21, histN = hz === "week" ? 45 : 90;
  const dpr = devicePixelRatio || 1, W = cv.clientWidth, HT = cv.clientHeight;
  cv.width = W * dpr; cv.height = HT * dpr;
  const ctx = cv.getContext("2d"); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const hc = d.history.c.slice(-histN), hd = d.history.d.slice(-histN), last = f.last_price;
  const B = {}; for (const k of ["p5", "p25", "p50", "p75", "p95"]) B[k] = f.bands[k].slice(0, H);
  const paths = f.paths.map((p) => p.slice(0, H));
  const lo = Math.min(...hc, ...B.p5) * 0.995, hi = Math.max(...hc, ...B.p95) * 1.005;
  const L = 12, R = 92, T = 18, BOT = 30, total = histN - 1 + H;
  // history takes the left 55%, the forecast fan gets the right 45% so it is easy to see
  const PW = W - L - R, split = L + PW * 0.55;
  const X = (i) => i <= histN - 1 ? L + (i / (histN - 1)) * (split - L) : split + ((i - histN + 1) / H) * (L + PW - split), Y = (v) => T + (1 - (v - lo) / (hi - lo)) * (HT - T - BOT);
  const todayX = X(histN - 1);
  const fdates = f.dates.slice(0, H);
  const days = $("#fc-days");
  const chips = hz === "week" ? f.days.map((x) => ({ d: x.date, m: x.median, p: x.p_up, lo: x.low, hi: x.high }))
    : [4, 9, 14, 20].map((i) => ({ d: fdates[i], m: B.p50[i], lo: B.p5[i], hi: B.p95[i], p: null }));
  days.innerHTML = chips.map((c) => `<div class=day><div class=d1>${new Date(c.d).toLocaleDateString("en-GB", { weekday: "short", day: "2-digit", month: "short" })}</div>
    <div class="d2 ${cls(c.m - last)}">${price(c.m, mk)}</div><div class=d3>${c.p != null ? `<span class="${c.p >= .5 ? "up" : "down"}">${pp(c.p)} higher</span>` : `<span style="color:var(--muted)">${price(c.lo, mk)}–${price(c.hi, mk)}</span>`}</div></div>`).join("");
  days.style.gridTemplateColumns = `repeat(${chips.length}, 1fr)`;
  const t0 = performance.now(), D1 = 700, D2 = 1700, D3 = 900;
  const ease = (k) => 1 - (1 - k) ** 3;
  function line(pts, color, width, alpha = 1) {
    ctx.globalAlpha = alpha; ctx.strokeStyle = color; ctx.lineWidth = width; ctx.beginPath();
    pts.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)); ctx.stroke(); ctx.globalAlpha = 1;
  }
  function band(top, bot, upto, fill) {
    ctx.fillStyle = fill; ctx.beginPath(); ctx.moveTo(todayX, Y(last));
    for (let i = 0; i < upto; i++) ctx.lineTo(X(histN + i), Y(top[i]));
    for (let i = upto - 1; i >= 0; i--) ctx.lineTo(X(histN + i), Y(bot[i]));
    ctx.closePath(); ctx.fill();
  }
  function frame(now) {
    const t = now - t0;
    ctx.clearRect(0, 0, W, HT);
    // grid + labels
    ctx.font = "11px \"Helvetica Neue\", \"Helvetica Web\", Helvetica, Arial, sans-serif"; ctx.fillStyle = "#6d6d6d";
    for (let g = 0; g <= 4; g++) { const v = lo + (hi - lo) * g / 4, y = Y(v); ctx.strokeStyle = "#141414"; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(L, y); ctx.lineTo(W - R + 6, y); ctx.stroke(); ctx.fillText(price(v, mk), W - R + 10, y + 4); }
    ctx.fillText(hd[0], L, HT - 10); ctx.fillText("TODAY", todayX - 18, HT - 10); ctx.fillText(fdates.at(-1), X(total) - 76, HT - 10);
    ctx.fillStyle = "rgba(227,179,65,.7)"; ctx.fillText(hz === "week" ? "NEXT 7 DAYS →" : "NEXT MONTH →", todayX + 10, T + 12); ctx.fillStyle = "#6d6d6d";
    ctx.setLineDash([4, 4]); ctx.strokeStyle = "#3a3a3a"; ctx.beginPath(); ctx.moveTo(todayX, T); ctx.lineTo(todayX, HT - BOT); ctx.stroke(); ctx.setLineDash([]);
    // 1) history draws in
    const k1 = ease(Math.min(1, t / D1)), nh = Math.max(2, Math.round(k1 * histN));
    line(hc.slice(0, nh).map((v, i) => [X(i), Y(v)]), "#f2f2f2", 2);
    if (t > D1) {
      // 2) simulated futures fan out day by day
      const k2 = Math.min(1, (t - D1) / D2), steps = Math.max(1, Math.ceil(ease(k2) * H));
      const pathAlpha = t > D1 + D2 ? Math.max(0.1, 0.55 - (t - D1 - D2) / D3 * 0.45) : 0.55;
      for (const p of paths) {
        const col = p[H - 1] >= last ? UP : DOWN;
        line([[todayX, Y(last)], ...p.slice(0, steps).map((v, i) => [X(histN + i), Y(v)])], col, 1, pathAlpha);
      }
      // 3) bands and the median settle in
      if (t > D1 + D2 * 0.6) {
        const k3 = Math.min(1, (t - D1 - D2 * 0.6) / (D3 + D2 * 0.4));
        ctx.globalAlpha = ease(k3);
        band(B.p95, B.p5, steps, "rgba(255,255,255,0.07)");
        band(B.p75, B.p25, steps, "rgba(255,255,255,0.10)");
        line([[todayX, Y(last)], ...B.p50.slice(0, steps).map((v, i) => [X(histN + i), Y(v)])], GOLD, 2.5);
        ctx.globalAlpha = 1;
        if (k3 >= 1) {
          const ex = X(total), ey = Y(B.p50[H - 1]);
          ctx.fillStyle = GOLD; ctx.beginPath(); ctx.arc(ex, ey, 4, 0, 7); ctx.fill();
          ctx.font = "12px \"Helvetica Neue\", \"Helvetica Web\", Helvetica, Arial, sans-serif"; ctx.fillStyle = "#fff";
          ctx.fillText("median " + price(B.p50[H - 1], mk), ex - 150, ey - 10);
          ctx.fillStyle = "#8d8d8d"; ctx.fillText("95%", ex - 30, Y(B.p95[H - 1]) - 4); ctx.fillText("5%", ex - 24, Y(B.p5[H - 1]) + 14);
          $$(".day", days).forEach((el, i) => setTimeout(() => el.classList.add("in"), i * 120));
          return;
        }
      }
    }
    ctx.fillStyle = "#fff"; ctx.beginPath(); ctx.arc(X(nh - 1), Y(hc[nh - 1]), 3, 0, 7); ctx.fill();
    fcAnim = requestAnimationFrame(frame);
  }
  fcAnim = requestAnimationFrame(frame);
}

/* ---------- tabs ---------- */
function showLeaders() {
  const o = S.extra && S.extra.officers, el = $("#leaders");
  if (o && o.length && el) el.innerHTML = `<div class=sec-title><span>Leadership</span></div><table class=ftable>${o.map((p) => `<tr><td>${esc(p.name)}</td><td style="text-align:left;color:var(--muted)">${esc(p.title)}</td><td>${p.age ?? ""}</td><td>${p.totalPay ? money(p.totalPay, marketOf(S.company.ticker)) : ""}</td></tr>`).join("")}</table>`;
}
function renderTab(tab) {
  S.tab = tab;
  const d = S.company, x = S.extra, mk = marketOf(d.ticker), st = d.stats, body = $("#tab-body");
  if (!body) return;
  const waiting = `<div class=loading>Loading from Yahoo Finance…</div>`;
  if (tab === "overview") {
    body.innerHTML = `<div class=grid>
        ${statBox("Market value", money(d.market_cap, mk))}${statBox("Growth per year (all history)", pct(st.cagr, 1), cls(st.cagr))}
        ${statBox("Total return", st.total_return > 9 ? "×" + Math.round(st.total_return + 1).toLocaleString("en-US") : pct(st.total_return, 0), cls(st.total_return))}
        ${statBox("Yearly swings", pct(st.vol, 0).replace("+", ""))}${statBox("Sharpe ratio", num(st.sharpe))}${statBox("Worst crash ever", pct(st.max_dd, 0), "down")}
        ${statBox("Last 12 months", pct(st.ret_1y, 1), cls(st.ret_1y))}${statBox("Last 5 years (per yr)", pct(st.ret_5y, 1), cls(st.ret_5y))}${statBox("Below peak now", pct(st.cur_dd, 1), cls(st.cur_dd))}
        ${statBox("Best year", st.best_year ? `${st.best_year[0]} ${pct(st.best_year[1], 0)}` : "–", "up")}${statBox("Worst year", st.worst_year ? `${st.worst_year[0]} ${pct(st.worst_year[1], 0)}` : "–", "down")}${statBox("RSI (14 day)", num(st.rsi, 0))}
        ${statBox("P/E", num(d.pe, 1))}${statBox("Price / Book", num(d.pb, 1))}${statBox("Dividend yield", d.div_yield == null ? "–" : num(d.div_yield, 2) + "%")}
        ${statBox("Return on equity", pct(d.roe, 1))}${statBox("Profit margin", pct(d.margin, 1))}${statBox("Beta", num(d.beta))}</div>
      <div class=sec-title><span>Trend rule vs buy &amp; hold (Man AHL-style 200-day filter)</span>
        <span class=legend-inline><span><i style="background:#8d8d8d"></i>Buy &amp; hold ${pct(st.cagr, 1)}/yr, worst ${pct(st.max_dd, 0)}</span><span><i style="background:#fff"></i>Trend ${pct(d.trend_stats.cagr, 1)}/yr, worst ${pct(d.trend_stats.max_dd, 0)}</span></span></div>
      <div class="chart mid" id=trend-chart></div>
      ${d.summary ? `<div class=sec-title><span>About</span>${d.website ? `<a class="ghost interactive" style="text-decoration:none" target=_blank rel=noopener href="${esc(d.website)}">website ↗</a>` : ""}</div><div class=about>${esc(d.summary)}</div>` : ""}
      <div id=leaders></div>`;
    const tc = newChart($("#trend-chart"), { rightPriceScale: { borderColor: "#262626", mode: 1 } });
    tc.addLineSeries({ color: "#8d8d8d", lineWidth: 1.5, priceLineVisible: false }).setData(d.curves.dates.map((t, i) => ({ time: t, value: d.curves.buy_hold[i] })).filter((p) => p.value));
    tc.addLineSeries({ color: "#fff", lineWidth: 2, priceLineVisible: false }).setData(d.curves.dates.map((t, i) => ({ time: t, value: d.curves.trend[i] })).filter((p) => p.value));
    requestAnimationFrame(() => setTimeout(() => tc.timeScale().fitContent(), 50));
    showLeaders();
  } else if (tab === "lenses") {
    body.innerHTML = `<div class=lenses>${d.lenses.map((l) => `<div class=lens><div class=fund>${esc(l.fund)}</div><div class=idea>${esc(l.idea)}</div>
        <span class="verdict ${verdictClass(l.verdict)}">${esc(l.verdict)}</span><div class=note>${esc(l.note)}</div>
        ${l.checks ? `<ul>${Object.entries(l.checks).map(([k, v]) => `<li class="${v ? "ok" : "no"}">${ico(v ? "check" : "x")} ${esc(k)}</li>`).join("")}</ul>` : ""}</div>`).join("")}</div>
      ${d.held_by.length ? `<div class=sec-title><span>In this month's strategy portfolios</span></div><div class=pills>${d.held_by.map((h) => `<span class=pill>${esc(h)}</span>`).join("")}</div>` : ""}`;
  } else if (tab === "financials") {
    if (!x) { body.innerHTML = waiting; return; }
    const table = (title, t) => !t ? "" : `<div class=sec-title><span>${title}</span></div>
      <table class=ftable><tr><th>Item</th>${t.periods.map((p) => `<th>${p.slice(0, 4)}</th>`).join("")}</tr>
      ${t.rows.filter((r) => r.values.some((v) => v != null)).map((r) => `<tr><td>${esc(r.item)}</td>${r.values.map((v) => `<td class="${v < 0 ? "down" : ""}">${big(v, mk)}</td>`).join("")}</tr>`).join("")}</table>`;
    body.innerHTML = (table("Income statement (yearly)", x.income) + table("Balance sheet", x.balance) + table("Cash flow", x.cashflow)) || "<div class=note>No financial statements available</div>";
  } else if (tab === "dividends") {
    if (!x) { body.innerHTML = waiting; return; }
    body.innerHTML = `<div class=sec-title><span>Dividend per share, every payment</span></div><div class="chart mid" id=div-chart></div>
      <div class=sec-title><span>Stock splits</span></div>
      ${x.splits && x.splits.length ? `<table class=ftable>${x.splits.map(([dt, r]) => `<tr><td>${dt}</td><td>${r >= 1 ? `${r}-for-1 split` : `1-for-${Math.round(1 / r)} reverse split`}</td></tr>`).join("")}</table>` : "<div class=note>No splits recorded</div>"}`;
    if (x.dividends && x.dividends.length) {
      const dc = newChart($("#div-chart"));
      dc.addHistogramSeries({ color: GOLD, priceLineVisible: false }).setData(x.dividends.map(([dt, v]) => ({ time: dt, value: v })));
      requestAnimationFrame(() => setTimeout(() => dc.timeScale().fitContent(), 50));
    } else $("#div-chart").outerHTML = "<div class=note>No dividends paid</div>";
  } else if (tab === "analysts") {
    if (!x) { body.innerHTML = waiting; return; }
    const tg = x.targets, rec = x.recommendations && x.recommendations[0];
    const tot = rec ? rec.strongBuy + rec.buy + rec.hold + rec.sell + rec.strongSell : 0;
    body.innerHTML = `
      ${tg && tg.mean && tg.current ? `<div class=grid>${statBox("Price now", price(tg.current, mk))}${statBox("Average target", `${price(tg.mean, mk)} <small class="${cls(tg.mean / tg.current - 1)}">${pct(tg.mean / tg.current - 1, 0)}</small>`)}${statBox("Range", `${price(tg.low, mk)} – ${price(tg.high, mk)}`)}</div>` : "<div class=note>No analyst targets</div>"}
      ${rec && tot ? `<div class=sec-title><span>Analyst ratings (${tot} analysts)</span></div>
        <div class=bar>${[["strongBuy", UP], ["buy", "#7fe0b8"], ["hold", "#8d8d8d"], ["sell", "#f29aa0"], ["strongSell", DOWN]].map(([k, c]) => `<i style="width:${rec[k] / tot * 100}%;background:${c}"></i>`).join("")}</div>
        <div class=legend-inline style="margin-top:6px">${["strongBuy", "buy", "hold", "sell", "strongSell"].map((k) => `<span>${k.replace("strong", "strong ")}: ${rec[k]}</span>`).join("")}</div>` : ""}
      ${x.holders ? `<div class=sec-title><span>Largest institutional owners</span></div><table class=ftable><tr><th>Holder</th><th>% held</th><th>Shares</th><th>Value</th></tr>
        ${x.holders.map((h) => `<tr><td>${esc(h.Holder)}</td><td>${h.pctHeld != null ? (h.pctHeld * 100).toFixed(2) + "%" : "–"}</td><td>${big(h.Shares)}</td><td>${money(h.Value, mk)}</td></tr>`).join("")}</table>` : ""}
      ${x.calendar ? `<div class=sec-title><span>Upcoming</span></div><div class=kv>${Object.entries(x.calendar).map(([k, v]) => `<div><span>${esc(k)}</span><b>${esc(typeof v === "number" ? num(v) : v)}</b></div>`).join("")}</div>` : ""}`;
  } else if (tab === "news") {
    if (!x) { body.innerHTML = waiting; return; }
    body.innerHTML = x.news && x.news.length ? `<div class=news>${x.news.map((n) => `<a class=interactive href="${esc(n.url || "#")}" target=_blank rel=noopener>
      <div class=t>${esc(n.title)}</div><div class=m>${esc(n.source || "")} · ${esc(String(n.date || "").slice(0, 16).replace("T", " "))}</div><div class=s>${esc((n.summary || "").slice(0, 260))}</div></a>`).join("")}</div>` : "<div class=note>No recent news</div>";
  } else if (tab === "all") {
    if (!x) { body.innerHTML = waiting; return; }
    const entries = Object.entries(x.info || {}).sort((a, b) => a[0].localeCompare(b[0]));
    body.innerHTML = `<input class="searchkv interactive" id=kvq placeholder="Filter ${entries.length} data fields…"><div class=kv id=kv></div>`;
    const draw = (q) => $("#kv").innerHTML = entries.filter(([k]) => k.toLowerCase().includes(q)).map(([k, v]) =>
      `<div title="${esc(k)}: ${esc(v)}"><span>${esc(k)}</span><b>${esc(typeof v === "number" ? (Math.abs(v) > 1e6 ? big(v, mk) : num(v, Math.abs(v) < 10 ? 4 : 2)) : v)}</b></div>`).join("");
    draw(""); $("#kvq").addEventListener("input", (e) => draw(e.target.value.toLowerCase()));
  }
}

/* ------------------------------------------------------------------ mini chatbot */
function md(src) {
  const lines = esc(src).split("\n"); let html = "", inList = false, table = [];
  const inline = (s) => s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(^|[^*])\*([^*]+?)\*/g, "$1<i>$2</i>").replace(/`(.+?)`/g, "<code>$1</code>");
  const flushTable = () => {
    if (!table.length) return;
    const rows = table.filter((r) => !/^\|?\s*:?-{2,}/.test(r)).map((r) => r.replace(/^\||\|$/g, "").split("|").map((c) => inline(c.trim())));
    html += `<table>${rows.map((r, i) => `<tr>${r.map((c) => i ? `<td>${c}</td>` : `<th>${c}</th>`).join("")}</tr>`).join("")}</table>`; table = [];
  };
  for (const l of lines) {
    if (/^\s*\|/.test(l)) { table.push(l.trim()); continue; } else flushTable();
    if (/^\s*[-*•]\s+/.test(l)) { if (!inList) { html += "<ul>"; inList = true; } html += `<li>${inline(l.replace(/^\s*[-*•]\s+/, ""))}</li>`; continue; }
    if (inList) { html += "</ul>"; inList = false; }
    const h = l.match(/^(#{1,4})\s+(.*)/);
    if (h) html += `<h4>${inline(h[2])}</h4>`; else if (l.trim()) html += `<p>${inline(l)}</p>`;
  }
  flushTable(); if (inList) html += "</ul>";
  return html;
}
let aiStatus = null, botName = null;
function suggestions() {
  if (S.botCtx) {
    const short = botName.split(" ").slice(0, 2).join(" ");
    return [`What if the CEO of ${short} is removed?`, "What does the forecast say for next week?", "What if a recession hits next year?", "What happened in its worst crash?"];
  }
  return ["What if Apple's CEO left tomorrow?", "Which is riskier: Tesla or Reliance?", "What if oil prices double: who gets hurt in India?", "Forecast for Infosys next month?"];
}
function renderSugs() {
  const log = $("#ai-log");
  $$(".sugs", log).forEach((el) => el.remove());
  const box = document.createElement("div"); box.className = "sugs";
  box.innerHTML = suggestions().map((s) => `<button class=interactive>${esc(s)}</button>`).join("");
  $$("button", box).forEach((b) => b.addEventListener("click", () => sendAI(b.textContent)));
  log.appendChild(box);
}
function setBotContext(t, name) {
  if (S.botCtx === t) return;
  S.botCtx = t; botName = name || null; S.chat = [];
  $("#bot-ctx").textContent = t ? `Talking about ${name} (${t})` : "Home · ask about any company";
  const log = $("#ai-log");
  if (log.children.length) { const dv = document.createElement("div"); dv.className = "divider"; dv.textContent = t ? `now: ${name}` : "now: home"; log.appendChild(dv); }
  renderSugs(); log.scrollTop = log.scrollHeight;
}
async function openBot(prefill) {
  $("#bot").classList.add("show");
  aiStatus ||= await api("/api/ai/status").catch(() => ({ configured: false }));
  const log = $("#ai-log");
  $(".bot-head .t").textContent = aiStatus.configured ? "Bonrein AI · Claude" : "Bonrein AI · built-in analyst";
  if (!$(".sugs", log)) renderSugs();
  if (prefill) sendAI(prefill); else $("#ai-q").focus();
}
$("#bot-btn").addEventListener("click", () => $("#bot").classList.contains("show") ? $("#bot").classList.remove("show") : openBot());
$("#bot-close").addEventListener("click", () => $("#bot").classList.remove("show"));
$("#ai-send").addEventListener("click", () => sendAI($("#ai-q").value));
$("#ai-q").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendAI($("#ai-q").value); } });
async function sendAI(q) {
  q = (q || "").trim(); if (!q || S.aiBusy) return;
  const log = $("#ai-log"), ticker = S.botCtx || "";
  $("#ai-q").value = ""; S.aiBusy = true;
  $$(".sugs", log).forEach((el) => el.remove());
  const u = document.createElement("div"); u.className = "msg user"; u.textContent = q; log.appendChild(u);
  const a = document.createElement("div"); a.className = "msg ai"; log.appendChild(a);
  let text = "", status = "Starting…";
  const paint = () => { a.innerHTML = md(text) + (status ? `<div class=status-line>${esc(status)}</div>` : ""); log.scrollTop = log.scrollHeight; };
  paint();
  try {
    const res = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json", "X-Bonrein": "1" }, body: JSON.stringify({ ticker, question: q, history: S.chat }) });
    const reader = res.body.getReader(), dec = new TextDecoder(); let buf = "";
    while (true) {
      const { value, done } = await reader.read(); if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
        if (!chunk.startsWith("data: ")) continue;
        const ev = JSON.parse(chunk.slice(6));
        if (ev.type === "text") { text += ev.text; status = ""; }
        else if (ev.type === "status") status = ev.text;
        else if (ev.type === "error") { status = ""; text += `\n\n**Error:** ${ev.message}`; }
        else if (ev.type === "done") status = "";
        paint();
      }
    }
  } catch (e) { text += `\n\n**Error:** ${e.message}`; }
  status = ""; paint();
  S.chat.push({ role: "user", text: q }, { role: "ai", text });
  S.aiBusy = false;
}

/* ------------------------------------------------------------------ keys + deep links */
addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || e.target.tagName === "TEXTAREA") return;
  if ($("#news-pop").classList.contains("show")) return toggleNewsPop(false);
  if ($("#bot").classList.contains("show")) $("#bot").classList.remove("show");
  else if ($("#cp").classList.contains("show")) closeCompany();
});
function route() {
  const h = decodeURIComponent(location.hash.slice(1));
  if (!h) return;
  if (VIEW[h]) { if (S.data[h]) chooseMarket(h); else setTimeout(() => S.data[h] && chooseMarket(h), 4000); }
  else if (h.startsWith("s-")) $("#" + h)?.scrollIntoView();
  else if (h.toUpperCase() !== S.selected) openCompany(h);
}
addEventListener("hashchange", route);

/* ------------------------------------------------------------------ one website: World View <-> Bonrein, each remembers where you were */
const WHERE = {
  get: (k) => { try { return JSON.parse(localStorage.getItem("bonrein.where." + k) || "null"); } catch { return null; } },
  set: (k, v) => { try { localStorage.setItem("bonrein.where." + k, JSON.stringify(v)); } catch {} },
};
function saveWorld() {
  const cpOpen = $("#cp").classList.contains("show");
  WHERE.set("world", { hash: location.hash, scroll: scrollY, cp: cpOpen ? $("#cp").scrollTop : 0, tab: cpOpen ? S.tab : null, at: Date.now() });
}
function restoreScroll(el, y, ms = 20000) {
  if (!y) return;
  const t0 = Date.now(), win = el === window;
  const tick = () => {
    const max = win ? document.documentElement.scrollHeight - innerHeight : el.scrollHeight - el.clientHeight;
    if (max >= y - 2 || Date.now() - t0 > ms) { win ? scrollTo({ top: Math.min(y, max), behavior: "instant" }) : (el.scrollTop = Math.min(y, max)); return; }
    setTimeout(tick, 150);
  };
  tick();
}
function restoreWorld() {  // came back to the same address? reopen the same tab and scroll position
  const w = WHERE.get("world");
  if (!w || (w.hash || "") !== location.hash) return;
  restoreScroll(window, w.scroll);
  if (!w.cp && !w.tab) return;
  const t0 = Date.now(), want = S.selected;
  const wait = () => {  // the company page loads asynchronously
    if (!want || S.selected !== want || Date.now() - t0 > 20000) return;
    if (!S.company || !$("#tabs")) return setTimeout(wait, 150);
    if (w.tab && w.tab !== "overview") $(`#tabs button[data-tab="${w.tab}"]`)?.click();
    restoreScroll($("#cp"), w.cp);
  };
  wait();
}
addEventListener("pagehide", saveWorld);
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") saveWorld(); });
$("#world-bm").addEventListener("click", async () => {  // bookmark this view; it appears on Bonrein's Bookmarks page
  const cpOpen = $("#cp").classList.contains("show");
  const label = cpOpen && S.company ? (S.company.name || S.selected) + " (" + S.selected + ")"
    : S.market ? (NAME[S.market] || S.market) + " market" : "World View globe";
  const name = prompt("Bookmark name:", label);
  if (!name) return;
  const toast = (t) => { const el = $("#ww-toast"); el.textContent = t; el.classList.add("show"); clearTimeout(el._t); el._t = setTimeout(() => el.classList.remove("show"), 2600); };
  try {
    const r = await fetch("/api/ib/store/bookmark", { method: "POST", headers: { "Content-Type": "application/json", "X-Bonrein": "1" },
      body: JSON.stringify({ section: "world", name: name.trim(), hash: location.hash, tab: cpOpen ? S.tab : null, ticker: cpOpen ? S.selected : "", url: "/world" + location.hash, note: "" }) });
    if (!r.ok) throw new Error(r.status);
    toast("Saved to Bonrein Bookmarks");
  } catch { toast("Could not save the bookmark"); }
});
$("#bonrein-back").addEventListener("click", (e) => {
  if (e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
  e.preventDefault(); saveWorld();
  const b = WHERE.get("ib");
  location.href = b && b.url ? b.url : "/";
});
loadMarkets().then(() => { route(); restoreWorld(); loadMarketsToday(); loadNews(); loadTopForecasts(); loadMlCard(); loadLab(); });
