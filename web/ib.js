/* Bonrein IB Suite frontend: draws any tool's form from its field list and any result generically. */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const LS = { get: (k, d) => { try { const v = localStorage.getItem("bonrein." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
             set: (k, v) => localStorage.setItem("bonrein." + k, JSON.stringify(v)) };

const S = { tools: [], byId: {}, tool: null, values: LS.get("values", {}), ticker: LS.get("ticker", "AAPL"), result: null, busy: false,
            crore: LS.get("crore", true), theme: LS.get("theme", "dark"), profile: {} };

async function apiGet(u) { const r = await fetch(u); if (!r.ok) throw new Error(await errText(r)); return r.json(); }
async function apiPost(u, body) {
  const r = await fetch(u, { method: "POST", headers: { "Content-Type": "application/json", "X-Bonrein": "1" }, body: JSON.stringify(body ?? {}) });
  if (!r.ok) throw new Error(await errText(r));
  return r;
}
async function errText(r) { try { const j = await r.json(); return typeof j.detail === "string" ? j.detail : Array.isArray(j.detail) ? j.detail.map((d) => `${(d.loc || []).slice(-1)[0] || "value"}: ${d.msg}`).join("; ") : JSON.stringify(j); } catch { return r.status + " " + r.statusText; } }

/* ------------------------------------------------------------------ number formatting */
const curSym = (c) => ({ INR: "₹", USD: "$", EUR: "€", GBP: "£", JPY: "¥", CNY: "¥", HKD: "HK$", KRW: "₩", TWD: "NT$", CHF: "CHF ", SEK: "kr ",
  CAD: "C$", BRL: "R$", MXN: "MX$", AUD: "A$", SGD: "S$", SAR: "SAR ", ZAR: "R ", IDR: "Rp " }[c] ?? (c ? c + " " : ""));
function indian(n, d = 0) { return n.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d }); }
function money(v, cur = "USD") {
  if (v == null || isNaN(v)) return "N/A";
  const s = curSym(cur), neg = v < 0 ? "-" : "", a = Math.abs(v);
  if (cur === "INR" && S.crore) {
    if (a >= 1e7) return `${neg}${s}${indian(a / 1e7, a >= 1e9 ? 0 : 1)} Cr`;
    if (a >= 1e5) return `${neg}${s}${(a / 1e5).toFixed(1)} L`;
    return `${neg}${s}${indian(a, 0)}`;
  }
  for (const [d, u] of [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "K"]]) if (a >= d) return `${neg}${s}${(a / d).toFixed(1)}${u}`;
  return `${neg}${s}${a.toLocaleString("en-US", { maximumFractionDigits: 2 })}`;
}
function fmtv(v, f, cur) {
  if (v == null || v === "" || (typeof v === "number" && !isFinite(v))) return f === "text" ? "" : "N/A";
  if (typeof v !== "number") return String(v);
  switch (f) {
    case "money": return money(v, cur);
    case "price": return curSym(cur) + v.toLocaleString(cur === "INR" ? "en-IN" : "en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    case "pct": return (v * 100).toFixed(Math.abs(v) < 0.1 ? 2 : 1) + "%";
    case "x": return v.toFixed(1) + "x";
    case "int": return Math.round(v).toLocaleString(cur === "INR" ? "en-IN" : "en-US");
    case "num0": return v.toLocaleString("en-US", { maximumFractionDigits: 0 });
    case "text": return String(v);
    default: return Math.abs(v) >= 1e6 ? money(v, cur) : v.toLocaleString("en-US", { maximumFractionDigits: Math.abs(v) < 10 ? 3 : 2 });
  }
}

/* ------------------------------------------------------------------ tooltip */
const tip = $("#tip");
document.addEventListener("mouseover", (e) => {
  const el = e.target.closest("[data-tip]");
  if (!el) { tip.classList.remove("show"); return; }
  tip.textContent = el.dataset.tip;
  const r = el.getBoundingClientRect();
  tip.style.left = Math.min(r.left, innerWidth - 340) + "px";
  tip.style.top = (r.bottom + 6) + "px";
  tip.classList.add("show");
});

/* ------------------------------------------------------------------ nav + routing */
async function init() {
  document.documentElement.dataset.theme = S.theme;
  $("#opt-crore").checked = S.crore;
  try {  // the active user profile supplies defaults (name, company, market assumptions, theme)
    const p = S.profile = await apiGet("/api/ib/profile");
    if (p.theme && LS.get("theme", null) === null) { S.theme = p.theme; document.documentElement.dataset.theme = S.theme; }
    if (p.inr_crore !== undefined && p.inr_crore !== null && LS.get("crore", null) === null) { S.crore = !!p.inr_crore; $("#opt-crore").checked = S.crore; }
    if (p.ticker && LS.get("ticker", null) === null) S.ticker = p.ticker;
  } catch { S.profile = {}; }
  const t = await apiGet("/api/ib/tools");
  S.tools = t.tools; S.tools.forEach((x) => (S.byId[x.id] = x));
  $("#opt-offline").checked = t.offline;
  if (Object.keys(t.errors || {}).length) console.warn("tool load errors", t.errors);
  drawNav();
  setGlobalTicker(S.ticker, false);
  addEventListener("hashchange", route);
  route();
}

/* Left menu: a filter box, recent tools, then groups that fold so only a few lines show at once. */
/* Line icons from icons.svg (no emoji anywhere): one per tool group, plus a few for actions. */
const ico = (n, cls = "") => `<svg class="i ${cls}" aria-hidden="true"><use href="/static/icons.svg#${n}"/></svg>`;
const NAV_ICON = { Markets: "markets", Company: "company", Valuation: "valuation", Deals: "deals", "Credit & derivatives": "credit", Tools: "tools", "Forensic audit": "forensic" };
const toolIcon = (t) => ico((t && NAV_ICON[t.group]) || "brand");
const navLink = (x, cls = "") => `<a href="#/${x.id}" data-id="${x.id}" class="${cls}" title="${esc(x.desc)}"><span class="ic"><i class="tick"></i></span><span class="nm">${esc(x.name)}</span></a>`;
function drawNav() {
  const groups = {};
  S.tools.forEach((x) => (groups[x.group] = groups[x.group] || []).push(x));
  const open = new Set(LS.get("navOpen", []));
  $("#ib-nav").innerHTML = `
    <div class="nav-search"><input id="nav-q" placeholder="Find a tool…" autocomplete="off" spellcheck="false" aria-label="Find a tool"></div>
    <div class="nav-main">
      <a href="#/home" data-id="home"><span class="ic">${ico("home")}</span><span class="nm">Home</span></a>
      <a href="#/bookmarks" data-id="bookmarks"><span class="ic">${ico("bookmark")}</span><span class="nm">Bookmarks</span></a>
    </div>
    <div id="nav-recent"></div>
    <div id="nav-groups">${Object.entries(groups).map(([g, ts]) => `
      <div class="ngrp ${open.has(g) ? "open" : ""}" data-g="${esc(g)}">
        <button type="button" class="nhead"><span class="ic">${ico(NAV_ICON[g] || "brand")}</span><span class="nm">${esc(g)}</span><small>${ts.length}</small><i>›</i></button>
        <div class="nbody">${ts.map((x) => navLink(x)).join("")}</div>
      </div>`).join("")}
    </div>
    <div id="nav-hits" hidden></div>
    <div class="nav-foot"><kbd>Ctrl K</kbd> jump to any tool</div>`;
  $$("#ib-nav .nhead").forEach((b) => b.addEventListener("click", () => {
    const g = b.parentElement;
    g.classList.toggle("open");
    LS.set("navOpen", $$("#ib-nav .ngrp.open").map((e) => e.dataset.g));
  }));
  const q = $("#nav-q"), hits = $("#nav-hits");
  q.addEventListener("input", () => {
    const s = q.value.trim().toLowerCase();
    $("#nav-groups").hidden = !!s; $("#nav-recent").hidden = !!s; hits.hidden = !s;
    if (!s) return;
    const list = S.tools.filter((t) => (t.name + " " + t.group + " " + t.desc).toLowerCase().includes(s));
    hits.innerHTML = list.length ? list.map((x) => navLink(x)).join("") : `<div class="muted nav-none">No tool matches "${esc(q.value)}"</div>`;
  });
  q.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { const a = $("a", hits); if (a) { location.hash = a.getAttribute("href"); q.value = ""; q.dispatchEvent(new Event("input")); q.blur(); } }
    else if (e.key === "Escape") { q.value = ""; q.dispatchEvent(new Event("input")); q.blur(); }
  });
  drawRecent();
}
function drawRecent() {
  const el = $("#nav-recent");
  if (!el) return;
  const cur = S.tool?.id;
  const ids = LS.get("recent", []).filter((id) => S.byId[id] && id !== cur).slice(0, 3);
  el.innerHTML = ids.length ? `<div class="grp">Recent</div>` + ids.map((id) => navLink(S.byId[id], "recent")).join("") : "";
}
function markNav(id) {
  $$("#ib-nav a").forEach((a) => a.classList.toggle("on", a.dataset.id === id));
  const t = S.byId[id];
  if (!t) return;
  LS.set("recent", [id, ...LS.get("recent", []).filter((x) => x !== id)].slice(0, 8));
  const g = $$("#ib-nav .ngrp").find((e) => e.dataset.g === t.group);
  if (g && !g.classList.contains("open")) { g.classList.add("open"); LS.set("navOpen", $$("#ib-nav .ngrp.open").map((e) => e.dataset.g)); }
  drawRecent();
  const on = $(`#nav-groups a[data-id="${id}"]`);
  if (on) on.scrollIntoView({ block: "nearest" });
}

function route() {
  const h = location.hash.replace(/^#\/?/, "");
  const [id, qs] = h.split("?");
  const p = new URLSearchParams(qs || "");
  if (p.get("ticker")) setGlobalTicker(p.get("ticker"), false);
  if (!id || id === "home" || id === "bookmarks") return showPage(id || "home");  // pages drawn by ib-home.js
  showPage(null);
  openTool(S.byId[id] ? id : (S.byId.dashboard ? "dashboard" : S.tools[0]?.id));
}

function openTool(id) {
  const t = S.byId[id];
  if (!t) return;
  S.tool = t; S.result = null;
  WHERE.set("lasttool", { url: "/#/" + id, tool: id, at: Date.now() });  // for the home page's "pick up where you left off"
  markNav(id);
  $("#tool-head").innerHTML = `<h1>${esc(t.name)}</h1><p>${esc(t.desc)}</p>`;
  document.title = t.name + " · Bonrein IB Suite";
  renderForm(t);
  renderBar(t);
  $("#tool-out").innerHTML = "";
  const saved = S.values[t.id] || {};
  const tk = (collect().ticker || "");
  const dbGrid = t.fields.some((f) => f.type === "grid" && f.persist === false);  // always reload database-backed grids
  const back = S.restore && S.restore.tool === id ? S.restore : null;
  S.restore = null;
  if (back) {  // returning from World View (or the browser's Back button): show the page exactly as it was left
    restoreScroll(window, back.scroll);
    if (back.result) {
      S.result = back.result; renderResult(back.result);
      const note = () => status(esc(back.msg || "Restored where you left off") + " · press Run to refresh");
      if (dbGrid) prefill().then(note); else note();  // database-backed grids still reload so a later Run never drops saved rows
      return;
    }
  }
  if (t.prefill && (dbGrid || saved._prefilled_for !== tk)) prefill().then(() => t.autorun && run());
  else if (t.autorun) run();
}

/* ------------------------------------------------------------------ form */
function valuesFor(t) {
  const saved = S.values[t.id] || {};
  const v = {};
  t.fields.forEach((f) => {
    v[f.name] = saved[f.name] !== undefined ? saved[f.name] : f.default;
    if (saved[f.name] === undefined) {  // profile defaults for common inputs
      const P = S.profile || {}, pv = { rf: P.rf, erp: P.erp, banker: P.banker, author: P.banker, watchlist: P.watchlist }[f.name];
      if (pv !== undefined && pv !== null && pv !== "") v[f.name] = f.type === "tickers" && typeof pv === "string" ? pv.split(",").map((x) => x.trim()).filter(Boolean) : pv;
    }
    if (f.type === "ticker" && f.name === "ticker") v[f.name] = S.ticker || f.default;
  });
  return v;
}

function renderForm(t) {
  const v = valuesFor(t);
  const groups = {};
  t.fields.forEach((f) => (groups[f.group || ""] = groups[f.group || ""] || []).push(f));
  const collapsed = LS.get("collapsed", {});
  $("#tool-form").innerHTML = Object.entries(groups).map(([g, fs]) => `
    <div class="fgroup ${g && collapsed[t.id + g] ? "collapsed" : ""}" data-g="${esc(g)}">
      ${g ? `<div class="gname">${esc(g)}</div>` : ""}
      <div class="fields">${fs.map((f) => fieldHtml(f, v[f.name])).join("")}</div>
    </div>`).join("");
  $$(".gname", $("#tool-form")).forEach((el) => el.addEventListener("click", () => {
    const box = el.parentElement; box.classList.toggle("collapsed");
    const c = LS.get("collapsed", {}); c[t.id + box.dataset.g] = box.classList.contains("collapsed"); LS.set("collapsed", c);
  }));
  t.fields.filter((f) => f.type === "grid").forEach((f) => drawGrid(f, v[f.name] || []));
  t.fields.filter((f) => f.type === "file").forEach((f) => wireFile(f));
  $("#tool-form").onsubmit = (e) => { e.preventDefault(); run(); };
  $("#tool-form").onkeydown = (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); run(); } };
  $("#tool-form").onchange = () => saveValues();
}

function fieldHtml(f, val) {
  const q = f.help ? `<span class="q" data-tip="${esc(f.help)}">?</span>` : "";
  const id = "f-" + f.name;
  const lab = `<label for="${id}">${esc(f.label)} ${q}</label>`;
  switch (f.type) {
    case "percent": return `<div class="field">${lab}<div class="pctwrap"><input id="${id}" name="${f.name}" data-type="percent" value="${val == null ? "" : +(val * 100).toFixed(4)}"></div></div>`;
    case "select": return `<div class="field">${lab}<select id="${id}" name="${f.name}">${(f.options || []).map((o) => {
      const [ov, ol] = Array.isArray(o) ? o : [o, o]; return `<option value="${esc(ov)}" ${String(ov) === String(val) ? "selected" : ""}>${esc(ol)}</option>`; }).join("")}</select></div>`;
    case "bool": return `<div class="field bool"><input type="checkbox" id="${id}" name="${f.name}" ${val ? "checked" : ""}>${lab}</div>`;
    case "textarea": return `<div class="field wide">${lab}<textarea id="${id}" name="${f.name}">${esc(val ?? "")}</textarea></div>`;
    case "tickers": return `<div class="field wide">${lab}<textarea id="${id}" name="${f.name}" data-type="tickers" rows="2" placeholder="Comma-separated tickers">${esc(Array.isArray(val) ? val.join(", ") : val ?? "")}</textarea></div>`;
    case "date": return `<div class="field">${lab}<input type="date" id="${id}" name="${f.name}" value="${esc(val ?? "")}"></div>`;
    case "file": return `<div class="field wide">${lab}<div class="filebox"><input type="file" id="${id}" accept="${f.accept || ".xlsx,.xls,.xlsm,.csv"}"><input type="hidden" name="${f.name}" value="${esc(val ?? "")}"><span class="fname">${val ? "Using the last uploaded file" : "No file chosen (sample data is used)"}</span></div></div>`;
    case "grid": return `<div class="field wide">${lab}<div class="grid-edit" id="${id}" data-grid="${f.name}"></div><div class="grid-tools"><button type="button" class="btn small" data-addrow="${f.name}">+ Add row</button></div></div>`;
    case "ticker": return `<div class="field">${lab}<input id="${id}" name="${f.name}" data-type="ticker" value="${esc(val ?? "")}" spellcheck="false" style="text-transform:uppercase"></div>`;
    default: return `<div class="field">${lab}<input id="${id}" name="${f.name}" data-type="${f.type}" value="${esc(["number", "int"].includes(f.type) ? showNum(val) : val ?? "")}" inputmode="${f.type === "text" ? "text" : "decimal"}"></div>`;
  }
}

function drawGrid(f, rows) {
  const box = $(`[data-grid="${f.name}"]`);
  const cols = f.columns || [];
  const cell = (c, v) => {
    if (c.type === "select") return `<select data-col="${c.name}">${(c.options || []).map((o) => `<option ${String(o) === String(v) ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
    if (c.type === "percent") return `<input data-col="${c.name}" data-type="percent" value="${v == null || v === "" ? "" : +(v * 100).toFixed(4)}" placeholder="%">`;
    if (c.type === "date") return `<input type="date" data-col="${c.name}" value="${esc(v ?? "")}">`;
    if (c.type === "bool") return `<input type="checkbox" data-col="${c.name}" ${v ? "checked" : ""}>`;
    return `<input data-col="${c.name}" data-type="${c.type || "text"}" value="${esc(c.type === "number" ? showNum(v) : v ?? "")}">`;
  };
  box.innerHTML = `<table><thead><tr>${cols.map((c) => `<th ${c.help ? `data-tip="${esc(c.help)}"` : ""}>${esc(c.label || c.name)}</th>`).join("")}<th></th></tr></thead><tbody>${
    rows.map((r) => `<tr data-id="${r.id ?? ""}">${cols.map((c) => `<td>${cell(c, r[c.name])}</td>`).join("")}<td class="x" title="Delete row">${ico("x")}</td></tr>`).join("")}</tbody></table>`;
  box.onclick = (e) => { if (e.target.classList.contains("x")) { e.target.closest("tr").remove(); saveValues(); } };
  const add = $(`[data-addrow="${f.name}"]`);
  const newRow = () => {
    const tb = $("tbody", box);
    const tr = document.createElement("tr"); tr.dataset.id = "";
    tr.innerHTML = cols.map((c) => `<td>${cell(c, c.default ?? "")}</td>`).join("") + `<td class="x">${ico("x")}</td>`;
    tb.appendChild(tr);
    return tr;
  };
  add.onclick = () => newRow();
  // paste a block copied from Excel / Google Sheets: fills from the focused cell, adding rows as needed
  box.onpaste = (e) => {
    const txt = (e.clipboardData || window.clipboardData).getData("text");
    if (!/[\t\n]/.test(txt.trim())) return;  // a single value pastes normally
    const td = e.target.closest("td"), tr0 = e.target.closest("tr");
    if (!td || !tr0) return;
    e.preventDefault();
    const c0 = [...tr0.children].indexOf(td);
    const lines = txt.replace(/\r/g, "").split("\n").filter((l, i, a) => l.trim() !== "" || i < a.length - 1);
    let tr = tr0;
    lines.forEach((line, i) => {
      if (i > 0) tr = tr.nextElementSibling || newRow();
      line.split("\t").forEach((raw, j) => {
        const el = tr.children[c0 + j]?.querySelector("[data-col]");
        if (!el) return;
        const v = raw.trim();
        if (el.type === "checkbox") el.checked = /^(1|true|yes|y|✓|x)$/i.test(v);
        else if (el.tagName === "SELECT") { const o = [...el.options].find((op) => op.value.toLowerCase() === v.toLowerCase()); if (o) el.value = o.value; }
        else if (el.dataset.type === "percent") { const n = parseNum(v); el.value = n == null ? "" : (v.includes("%") || Math.abs(n) > 1 ? n : +(n * 100).toFixed(6)); }
        else el.value = v;
      });
    });
    saveValues();
    status(`Pasted ${lines.length} row(s).`);
  };
}

function readGrid(name) {
  const box = $(`[data-grid="${name}"]`);
  if (!box) return [];
  return $$("tbody tr", box).map((tr) => {
    const r = {};
    if (tr.dataset.id) r.id = +tr.dataset.id;
    $$("[data-col]", tr).forEach((el) => {
      const k = el.dataset.col;
      if (el.type === "checkbox") r[k] = el.checked;
      else if (el.dataset.type === "percent") r[k] = el.value === "" ? null : parseNum(el.value) / 100;
      else if (["number", "int"].includes(el.dataset.type)) r[k] = el.value === "" ? null : parseNum(el.value);
      else r[k] = el.value;
    });
    return r;
  });
}
const showNum = (v) => (v == null || v === "" ? "" : typeof v === "number" ? (Math.abs(v) >= 1000 ? v.toLocaleString("en-US", { maximumFractionDigits: 2 }) : String(+v.toFixed(6))) : String(v));
const parseNum = (s) => { const x = parseFloat(String(s).replace(/[,₹$\s%]/g, "")); return isNaN(x) ? null : x; };

function wireFile(f) {
  const inp = $("#f-" + f.name), hid = $(`input[type=hidden][name="${f.name}"]`), lab = inp.parentElement.querySelector(".fname");
  inp.onchange = async () => {
    if (!inp.files[0]) return;
    lab.innerHTML = `<span class="spinner"></span> Uploading…`;
    const fd = new FormData(); fd.append("file", inp.files[0]);
    try {
      const r = await fetch("/api/ib/upload", { method: "POST", headers: { "X-Bonrein": "1" }, body: fd });
      if (!r.ok) throw new Error(await errText(r));
      const j = await r.json();
      hid.value = j.id;
      lab.textContent = `${j.name} uploaded` + (j.sheets?.length > 1 ? ` · sheets: ${j.sheets.join(", ")}` : "");
      const sh = $("#f-sheet");
      if (sh && j.sheets?.length) {
        if (sh.tagName === "SELECT") sh.innerHTML = j.sheets.map((s) => `<option>${esc(s)}</option>`).join("");
        else sh.value = j.sheets[0];
      }
      saveValues();
      run();
    } catch (e) { lab.textContent = "Upload failed: " + e.message; }
  };
}

function collect() {
  const t = S.tool, out = {};
  t.fields.forEach((f) => {
    if (f.type === "grid") { out[f.name] = readGrid(f.name); return; }
    const el = $(`[name="${f.name}"]`, $("#tool-form"));
    if (!el) return;
    if (f.type === "bool") out[f.name] = el.checked;
    else if (f.type === "percent") out[f.name] = el.value.trim() === "" ? null : parseNum(el.value) / 100;
    else if (["number", "int"].includes(f.type)) out[f.name] = el.value.trim() === "" ? null : parseNum(el.value);
    else if (f.type === "ticker") out[f.name] = el.value.trim().toUpperCase();
    else out[f.name] = el.value;
  });
  return out;
}

function saveValues() {
  if (!S.tool) return;
  const v = collect();
  S.tool.fields.forEach((f) => { if (f.type === "grid" && f.persist === false) delete v[f.name]; });
  v._prefilled_for = (S.values[S.tool.id] || {})._prefilled_for;
  S.values[S.tool.id] = v; LS.set("values", S.values);
}

function setValues(vals) {
  const t = S.tool;
  t.fields.forEach((f) => {
    if (!(f.name in vals)) return;
    const v = vals[f.name];
    if (f.type === "grid") { drawGrid(f, v || []); return; }
    const el = $(`[name="${f.name}"]`, $("#tool-form"));
    if (!el) return;
    if (f.type === "bool") el.checked = !!v;
    else if (f.type === "percent") el.value = v == null ? "" : +(v * 100).toFixed(4);
    else if (f.type === "tickers") el.value = Array.isArray(v) ? v.join(", ") : v ?? "";
    else if (["number", "int"].includes(f.type)) el.value = showNum(v);
    else el.value = v ?? "";
  });
  saveValues();
}

/* ------------------------------------------------------------------ toolbar, run, export */
function renderBar(t) {
  const ex = t.exports || ["xlsx", "pdf", "pptx"];
  $("#tool-bar").innerHTML = (t.fields.length ? `<button class="btn gold" id="run-btn" title="Run (Ctrl+Enter)">Run ▸</button>` : "") +
    (t.prefill ? `<button class="btn" id="prefill-btn" data-tip="Fill the inputs from live data for the selected company. You can then change any number.">↻ Load company data</button>` : "") +
    (t.fields.length ? `<button class="btn" id="reset-btn" data-tip="Put every input back to its default">Reset inputs</button>` : "") +
    (t.fields.length && t.id !== "scenarios" ? `<button class="btn" id="scn-save" data-tip="Save the current inputs as a named scenario (compare them in Scenario manager)">${ico("star")} Save scenario</button>
      <select class="btn" id="scn-sel" style="display:none"></select>` : "") +
    `<button class="btn" id="bm-save" data-tip="Bookmark this page: the tool, your inputs and the result on screen, saved in the app's database (see Bookmarks)">${ico("bookmark")} Bookmark</button>` +
    `<span style="flex:1"></span>` +
    (ex.includes("xlsx") ? `<button class="btn" data-export="xlsx">${ico("download")} Excel</button>` : "") +
    (ex.includes("pdf") ? `<button class="btn" data-export="pdf">${ico("download")} PDF</button>` : "") +
    (ex.includes("pptx") ? `<button class="btn" data-export="pptx">${ico("download")} PowerPoint</button>` : "") +
    `<span class="status" id="status"></span>`;
  $("#run-btn")?.addEventListener("click", run);
  $("#prefill-btn")?.addEventListener("click", () => prefill().then(run));
  $("#reset-btn")?.addEventListener("click", () => { delete S.values[t.id]; LS.set("values", S.values); renderForm(t); if (t.prefill) prefill(); });
  $$("[data-export]").forEach((b) => b.addEventListener("click", () => doExport(b.dataset.export)));
  $("#bm-save").addEventListener("click", () => saveBookmark(t));
  $("#scn-save")?.addEventListener("click", async () => {
    const name = prompt("Scenario name (e.g. Base, Bull, Bear):");
    if (!name) return;
    const inputs = Object.fromEntries(Object.entries(collect()).filter(([k]) => !k.startsWith("_")));
    await apiPost("/api/ib/store/scenario", { tool: t.id, name, inputs });
    status(`Saved scenario “${esc(name)}”. Compare scenarios in <a href="#/scenarios">Scenario manager</a>.`);
    loadScenarios(t);
  });
  loadScenarios(t);
}

async function loadScenarios(t) {
  const sel = $("#scn-sel");
  if (!sel) return;
  let items = [];
  try { items = (await apiGet("/api/ib/store/scenario")).filter((x) => x.tool === t.id); } catch { return; }
  if (S.tool !== t) return;
  sel.style.display = items.length ? "" : "none";
  sel.innerHTML = `<option value="">Load scenario…</option>` + items.map((x) => `<option value="${x.id}">${esc(x.name)}</option>`).join("");
  sel.onchange = () => {
    const sc = items.find((i) => String(i.id) === sel.value);
    if (!sc) return;
    if (sc.inputs?.ticker) setGlobalTicker(sc.inputs.ticker, false);
    setValues(sc.inputs || {}); saveValues(); sel.value = "";
    status(`Loaded scenario “${esc(sc.name)}”.`); run();
  };
}

function status(html) { const s = $("#status"); if (s) s.innerHTML = html; }

async function prefill() {
  if (!S.tool?.prefill) return;
  status(`<span class="spinner"></span> Loading company data…`);
  try {
    const inputs = collect();
    const r = await (await apiPost("/api/ib/prefill/" + S.tool.id, inputs)).json();
    setValues(r);
    S.values[S.tool.id]._prefilled_for = inputs.ticker || ""; LS.set("values", S.values);
    status(r._warning ? `<span class="down">${esc(r._warning)}</span>` : (r._note ? esc(r._note) : "Inputs filled from data. Edit any value, then Run."));
  } catch (e) { status(`<span class="down">${esc(e.message)}</span>`); }
}

async function run() {
  if (S.busy || !S.tool) return;
  S.busy = true; saveValues();
  const t = S.tool, btn = $("#run-btn");
  if (btn) btn.disabled = true;
  status(`<span class="spinner"></span> Working…`);
  const t0 = performance.now();
  try {
    const r = await (await apiPost("/api/ib/run/" + t.id, collect())).json();
    if (S.tool !== t) return;
    S.result = r; renderResult(r);
    if (r.refill && Object.keys(r.refill).length) setValues(r.refill);
    status(`Done in ${((performance.now() - t0) / 1000).toFixed(1)} s`);
  } catch (e) {
    $("#tool-out").innerHTML = `<div class="err"><b>Could not run this tool.</b><br>${esc(e.message)}</div>`;
    status("");
  } finally { S.busy = false; if (btn) btn.disabled = false; }
}

async function doExport(fmt, table) {
  status(`<span class="spinner"></span> Building ${fmt.toUpperCase()}…`);
  try {
    const r = await apiPost(`/api/ib/export/${S.tool.id}?fmt=${fmt}` + (table ? "&table=" + encodeURIComponent(table) : ""), collect());
    const blob = await r.blob();
    const name = (r.headers.get("Content-Disposition") || "").match(/filename="([^"]+)"/)?.[1] || `bonrein.${fmt}`;
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    status("Downloaded " + esc(name));
  } catch (e) { status(`<span class="down">Export failed: ${esc(e.message)}</span>`); }
}

/* ------------------------------------------------------------------ results */
function renderResult(r) {
  const out = $("#tool-out"), cur = r.currency;
  let h = "";
  if (r.disclaimer) h += `<div class="disclaimer">${ico("warn")} ${esc(r.disclaimer)}</div>`;
  h += (r.warnings || []).map((w) => `<div class="warn">${esc(w)}</div>`).join("");
  h += `<div class="res-title">${esc(r.title)}</div>`;
  if (r.metrics?.length) h += `<div class="metrics">${r.metrics.map((m) => `<div class="metric ${esc(m.tone || "")}" ${m.help ? `data-tip="${esc(m.help)}"` : ""}>
      <div class="l">${esc(m.label)}</div><div class="v">${esc(fmtv(m.value, m.fmt, cur))}</div>${m.sub ? `<div class="s">${esc(m.sub)}</div>` : ""}</div>`).join("")}</div>`;
  if (r.notes?.length) h += `<ul class="notes">${r.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>`;
  h += (r.blocks || []).map((b, i) => blockHtml(b, i, cur)).join("");
  h += (r.charts || []).map((c, i) => `<div class="card"><h3>${esc(c.name)}<span class="acts"><button class="btn small" data-png="${i}" title="Download this chart as a PNG image">${ico("download")} PNG</button></span></h3><div class="chart" id="chart-${i}"></div></div>`).join("");
  h += (r.tables || []).map((t, i) => tableHtml(t, i)).join("");
  out.innerHTML = h;
  (r.charts || []).forEach((c, i) => drawChart($("#chart-" + i), c.fig));
  $$("[data-png]", out).forEach((b) => b.addEventListener("click", () => Plotly.downloadImage($("#chart-" + b.dataset.png), { format: "png", filename: "bonrein_" + r.charts[+b.dataset.png].name.replace(/\W+/g, "_"), width: 1400, height: 700, scale: 2 })));
  $$("[data-xl]", out).forEach((b) => b.addEventListener("click", () => doExport("xlsx", b.dataset.xl)));
  $$("table.data th", out).forEach((th) => th.addEventListener("click", () => sortTable(th)));
  wireBlocks(r);
}

function themeLayout() {
  const cs = getComputedStyle(document.documentElement);
  const ink = cs.getPropertyValue("--ink").trim(), grid = S.theme === "dark" ? "rgba(244,241,234,0.07)" : "rgba(10,10,10,0.07)";
  return { font: { color: ink, family: "Helvetica Neue, Helvetica Web, Helvetica, Arial, sans-serif" }, "xaxis.gridcolor": grid, "yaxis.gridcolor": grid, paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)" };
}

/* Chart colours follow the theme. The server draws with its old fixed hexes; here each one is mapped to a role
   (series 1, 2, ..., gain, loss, neutral) and that role to the theme's validated step. Categorical order below passed
   the dataviz validator (lightness band, chroma, CVD and normal-vision separation, 3:1 on the card) in both modes. */
const CHART = {
  /* house palette: gold leads, then ivory/ink, copper, stone, sage, rose; each step differs in lightness as well as hue */
  dark: { series: ["#D4AF37", "#F4F1EA", "#C9733A", "#8E897E", "#8FAE8B", "#D9A08B"], up: "#3BC47E", down: "#F0605D", neutral: "#A8A193",
          heat: [[0, "#7A2E2E"], [0.5, "#26231E"], [1, "#1E6B4A"]], heatInk: "#F4F1EA" },
  light: { series: ["#A8821E", "#0A0A0A", "#A8552A", "#77726A", "#4F7A55", "#A8655A"], up: "#0F7B4F", down: "#C92A2A", neutral: "#5E584C",
           heat: [[0, "#F2C4C0"], [0.5, "#F3EFE6"], [1, "#BFDCC9"]], heatInk: "#0A0A0A" },
};
const ROLE = { "#3D7DD8": 0, "#C9A227": 1, "#8E6BBF": 2, "#E58E26": 3, "#5BC0BE": 4, "#E377C2": 3, "#B5651D": 1, "#FFB703": 1, "#F4A261": 1, "#E0C068": 1,
               "#2E9E6A": "up", "#D9534F": "down", "#E63946": "down", "#1F3B66": "neutral", "#0B1F3A": "neutral", "#7F8C8D": "neutral" };
function themeColor(c, P) {
  if (typeof c !== "string") return c;
  const r = ROLE[c.toUpperCase()];
  return r == null ? c : typeof r === "number" ? P.series[r] : P[r];
}
function themeFig(fig) {
  const P = CHART[S.theme] || CHART.dark;
  const fix = (o) => {
    if (!o || typeof o !== "object") return;
    for (const k of ["color", "fillcolor", "bordercolor"]) {
      if (Array.isArray(o[k])) o[k] = o[k].map((c) => themeColor(c, P)); else if (o[k]) o[k] = themeColor(o[k], P);
    }
    for (const k of ["marker", "line", "increasing", "decreasing", "totals", "connector"]) fix(o[k]);
    if (o.marker) fix(o.marker.line);
  };
  const data = (fig.data || []).map((t) => {
    const d = JSON.parse(JSON.stringify(t));
    fix(d);
    if (d.type === "heatmap") {   // diverging scales (red-yellow-green, red-blue) -> loss / neutral grey / gain
      const cs = d.colorscale, first = Array.isArray(cs) ? String(cs[0]?.[1]).replace(/\s/g, "") : String(cs || "");
      const lowIsBad = ["RdYlGn", "rgb(165,0,38)", "RdBu", "rgb(103,0,31)"].includes(first);
      const lowIsGood = ["RdYlGn_r", "rgb(0,104,55)", "RdBu_r", "rgb(5,48,97)"].includes(first);
      if (lowIsBad || lowIsGood) {
        d.colorscale = lowIsBad ? P.heat : P.heat.map(([v], i, a) => [v, a[a.length - 1 - i][1]]);
        d.textfont = Object.assign({}, d.textfont, { color: P.heatInk });
      }
    }
    if (d.type === "waterfall") { // rises, falls and totals carry the theme's gain / loss / series-1 colours
      d.increasing = d.increasing || { marker: { color: P.up } };
      d.decreasing = d.decreasing || { marker: { color: P.down } };
      d.totals = d.totals || { marker: { color: P.series[0] } };
    }
    return d;
  });
  return { data, colorway: P.series };
}

/* Plotly is 4.7 MB (1.4 MB gzipped): load it the first time a chart is drawn, not with every page. */
let plotlyP = null;
function ensurePlotly() {
  if (window.Plotly) return Promise.resolve(window.Plotly);
  plotlyP ||= new Promise((ok, fail) => {
    const s = document.createElement("script");
    s.src = "/vendor/plotly.min.js"; s.onload = () => ok(window.Plotly);
    s.onerror = () => { plotlyP = null; fail(new Error("Charts could not load")); };
    document.head.appendChild(s);
  });
  return plotlyP;
}
function drawChart(el, fig) {
  el._fig = fig;
  if (!window.Plotly) {
    el.innerHTML = `<div class="muted" style="padding:24px"><span class="spinner"></span> Loading chart…</div>`;
    ensurePlotly().then(() => { el.innerHTML = ""; if (el.isConnected && el._fig === fig) drawChart(el, fig); })
      .catch((e) => { el.innerHTML = `<div class="muted" style="padding:24px">${esc(e.message)}. The numbers in the tables below are complete.</div>`; });
    return;
  }
  const tf = themeFig(fig);
  const lay = Object.assign({}, fig.layout || {}, { autosize: true, colorway: tf.colorway });
  const th = themeLayout();
  lay.font = th.font; lay.paper_bgcolor = th.paper_bgcolor; lay.plot_bgcolor = th.plot_bgcolor;
  Object.keys(lay).filter((k) => /^[xy]axis\d*$/.test(k)).forEach((k) => (lay[k] = Object.assign({}, lay[k], { gridcolor: th["xaxis.gridcolor"], zerolinecolor: th["xaxis.gridcolor"] })));
  Plotly.newPlot(el, tf.data, lay, { responsive: true, displaylogo: false, toImageButtonOptions: { format: "png", scale: 2 } });
}

function tableHtml(t, i) {
  const fmt = t.fmt || {}, cur = t.currency;
  const isNum = (v) => typeof v === "number";
  let range = null;
  if (t.heat) {
    const vals = t.rows.flatMap((r) => r.slice(1)).filter(isNum);
    range = [Math.min(...vals), Math.max(...vals)];
  }
  const heat = (v) => {
    if (!range || !isNum(v) || range[1] === range[0]) return "";
    const x = (v - range[0]) / (range[1] - range[0]);
    const c = x < 0.5 ? `color-mix(in srgb, var(--down) ${Math.round(38 * (1 - x * 2))}%, transparent)` : `color-mix(in srgb, var(--up) ${Math.round(38 * (x * 2 - 1))}%, transparent)`;
    return `style="background:${c}"`;
  };
  const statRows = new Set(["Mean", "Median", "25th percentile", "75th percentile", "High", "Low", "Total", "Average"]);
  const rows = t.rows.map((r) => {
    const first = r[0];
    const flagged = t.columns.includes("Outlier") && r[t.columns.indexOf("Outlier")] === true && t.columns.includes("Excluded") && r[t.columns.indexOf("Excluded")] === true;
    return `<tr class="${statRows.has(first) ? "stat" : ""} ${flagged ? "flag" : ""}">${r.map((v, j) => {
      const col = t.columns[j], rf = j > 0 && t.row_fmt ? t.row_fmt[first] : null;
      const f = rf || fmt[col] || fmt["*"] || (isNum(v) ? "num" : "text");
      const hl = t.highlight && String(first) === t.highlight[0] && col === t.highlight[1] ? "hl" : "";
      const tone = (f === "pct" && /chg|change|growth|return|upside|yoy|accretion|diff|variance/i.test(col) && isNum(v)) ? (v >= 0 ? "up" : "down") : "";
      return `<td class="${isNum(v) ? "" : "txt"} ${hl} ${tone}" ${j ? heat(v) : ""} data-v="${isNum(v) ? v : esc(v ?? "")}">${esc(j === 0 && !isNum(v) ? (v ?? "") : fmtv(v, f, cur))}</td>`;
    }).join("")}</tr>`;
  }).join("");
  return `<div class="card"><h3>${esc(t.name)}<span class="acts"><button class="btn small" data-xl="${esc(t.name)}" title="Download this table as Excel">${ico("download")} Excel</button></span></h3>
    ${t.note ? `<div class="muted" style="margin:-4px 0 8px;font-size:12px">${esc(t.note)}</div>` : ""}
    <div class="tablewrap"><table class="data"><thead><tr>${t.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div></div>`;
}

function sortTable(th) {
  const tb = th.closest("table").tBodies[0], idx = [...th.parentNode.children].indexOf(th);
  const dir = th.dataset.dir === "asc" ? -1 : 1; th.dataset.dir = dir === 1 ? "asc" : "desc";
  const rows = [...tb.rows];
  const stats = rows.filter((r) => r.classList.contains("stat")), body = rows.filter((r) => !r.classList.contains("stat"));
  body.sort((a, b) => {
    const x = a.cells[idx].dataset.v, y = b.cells[idx].dataset.v, nx = parseFloat(x), ny = parseFloat(y);
    if (!isNaN(nx) && !isNaN(ny)) return (nx - ny) * dir;
    return String(x).localeCompare(String(y)) * dir;
  });
  [...body, ...stats].forEach((r) => tb.appendChild(r));
}

/* ------------------------------------------------------------------ special blocks */
function blockHtml(b, i, cur) {
  switch (b.type) {
    case "text": return `<div class="card">${b.title ? `<h3>${esc(b.title)}</h3>` : ""}<div class="textblock">${esc(b.text)}</div></div>`;
    case "kv": return `<div class="card"><h3>${esc(b.title || "")}</h3><div class="kv">${b.rows.map(([k, v, f]) => `<div><span>${esc(k)}</span><b>${esc(fmtv(v, f || (typeof v === "number" ? "num" : "text"), cur))}</b></div>`).join("")}</div></div>`;
    case "rag": return `<div class="card"><h3>${esc(b.title || "Checks")}</h3><div class="rag">${b.items.map((x) => `<div class="item"><span class="dot ${esc(x.status)}"></span><b>${esc(x.name)}</b><span>${esc(x.value ?? "")}</span><span class="muted">${esc(x.explain || "")}</span></div>`).join("")}</div></div>`;
    case "news": return `<div class="card"><h3>${esc(b.title || "News")}</h3><div class="news">${(b.items || []).map((n) => `<a ${n.link ? `href="${esc(n.link)}" target="_blank" rel="noopener noreferrer"` : ""}><b>${esc(n.title)}</b>${(n.tags || []).map((t) => `<span class="tag">${esc(t)}</span>`).join("")}<div class="muted" style="font-size:12px">${esc([n.ticker, n.publisher, n.date].filter(Boolean).join(" · "))}</div></a>`).join("") || `<div class="muted">No headlines.</div>`}</div></div>`;
    case "tiles": return `<div class="card"><h3>${esc(b.title || "")}</h3><div class="tiles">${b.items.map((x) => `<a class="tile" href="${esc(x.href || "#")}"><div class="t">${esc(x.title)}</div><div class="d">${esc(x.desc || "")}</div></a>`).join("")}</div></div>`;
    case "kanban": return `<div class="card"><h3>${esc(b.title || "Board")} <span class="muted" style="font-size:12px;font-weight:400">Drag a card to move the deal to another stage</span></h3><div class="kanban" data-kanban="${i}">${b.columns.map((c) => `
        <div class="kcol" data-stage="${esc(c.name)}"><div class="kh"><span>${esc(c.name)}</span><span>${c.cards.length}${c.total != null ? " · " + esc(money(c.total, b.currency || cur)) : ""}</span></div>
        ${c.cards.map((k) => `<div class="kcard p-${esc((k.priority || "").toLowerCase())} ${k.stuck ? "stuck" : ""}" draggable="true" data-id="${k.id}" title="${esc(k.tip || "")}"><div class="t">${esc(k.title)}</div><div class="m">${esc(k.sub || "")}</div></div>`).join("")}
        </div>`).join("")}</div></div>`;
    case "checklist": {
      const items = b.sections.flatMap((s) => s.items), done = items.filter((x) => x.done).length;
      return `<div class="card checklist" data-check="${i}"><h3>${esc(b.title)} <span class="muted" style="font-size:12px">${done} of ${items.length} done</span></h3>
        <div class="progress"><i style="width:${items.length ? (100 * done) / items.length : 0}%"></i></div>
        ${b.sections.map((s, si) => `<div class="sec">${esc(s.name)}</div>${s.items.map((x, xi) => `<label class="${x.done ? "done" : ""}"><input type="checkbox" data-si="${si}" data-xi="${xi}" ${x.done ? "checked" : ""}><span>${esc(x.text)}</span></label>`).join("")}`).join("")}</div>`;
    }
    default: return "";
  }
}

function wireBlocks(r) {
  $$("[data-kanban]").forEach((board) => {
    const b = r.blocks[+board.dataset.kanban];
    let dragId = null;
    $$(".kcard", board).forEach((c) => c.addEventListener("dragstart", (e) => { dragId = +c.dataset.id; e.dataTransfer.setData("text/plain", c.dataset.id); }));
    $$(".kcol", board).forEach((col) => {
      col.addEventListener("dragover", (e) => { e.preventDefault(); col.classList.add("over"); });
      col.addEventListener("dragleave", () => col.classList.remove("over"));
      col.addEventListener("drop", async (e) => {
        e.preventDefault(); col.classList.remove("over");
        const item = (b.items || []).find((x) => x.id === dragId);
        if (!item || item.stage === col.dataset.stage) return;
        await apiPost(`/api/ib/store/${b.kind}`, { ...item, stage: col.dataset.stage, stage_since: (() => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; })() });
        if (S.tool.prefill) await prefill();
        run();
      });
    });
  });
  $$("[data-check]").forEach((box) => {
    const b = r.blocks[+box.dataset.check];
    box.addEventListener("change", async (e) => {
      const cb = e.target; if (cb.type !== "checkbox") return;
      b.sections[+cb.dataset.si].items[+cb.dataset.xi].done = cb.checked;
      cb.parentElement.classList.toggle("done", cb.checked);
      const items = b.sections.flatMap((s) => s.items), done = items.filter((x) => x.done).length;
      $("h3 .muted", box).textContent = `${done} of ${items.length} done`;
      $(".progress i", box).style.width = (100 * done) / items.length + "%";
      try { const saved = await (await apiPost(`/api/ib/store/${b.kind}`, { ...(b.item || {}), sections: b.sections })).json(); b.item = saved; }
      catch (err) { status(`<span class="down">Could not save: ${esc(err.message)}</span>`); }
    });
  });
}

/* ------------------------------------------------------------------ global ticker */
const gt = $("#g-ticker"), gr = $("#g-results");
let searchTimer = null, gsel = -1;
function setGlobalTicker(t, rerun = true) {
  t = (t || "").trim().toUpperCase();
  if (!t) return;
  S.ticker = t; LS.set("ticker", t); gt.value = t;
  $("#g-name").textContent = "";
  apiGet("/api/ib/search?q=" + encodeURIComponent(t) + "&limit=1").then((r) => { if (S.ticker === t && r[0] && r[0].ticker === t) $("#g-name").textContent = r[0].name; }).catch(() => {});
  if (!rerun || !S.tool) return;
  const f = S.tool.fields.find((x) => x.type === "ticker" && x.name === "ticker");
  if (f) { const el = $(`[name="ticker"]`, $("#tool-form")); if (el) el.value = t; saveValues(); if (S.tool.prefill) prefill().then(run); else run(); }
}
gt.addEventListener("input", () => {
  clearTimeout(searchTimer);
  const q = gt.value.trim();
  if (!q) { gr.classList.remove("show"); return; }
  searchTimer = setTimeout(async () => {
    try {
      const r = await apiGet("/api/ib/search?q=" + encodeURIComponent(q));
      gsel = -1;
      gr.innerHTML = r.map((x) => `<div data-t="${esc(x.ticker)}"><span><b>${esc(x.ticker)}</b> ${esc(x.name)}</span><span class="muted">${esc(x.exchange)}</span></div>`).join("") || `<div class="muted">No match. Press Enter to use "${esc(q.toUpperCase())}" as typed.</div>`;
      gr.classList.add("show");
    } catch { /* offline search errors are harmless */ }
  }, 180);
});
gt.addEventListener("keydown", (e) => {
  const items = $$("[data-t]", gr);
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault(); gsel = Math.max(0, Math.min(items.length - 1, gsel + (e.key === "ArrowDown" ? 1 : -1)));
    items.forEach((x, i) => x.classList.toggle("on", i === gsel));
  } else if (e.key === "Enter") {
    e.preventDefault(); gr.classList.remove("show");
    setGlobalTicker(gsel >= 0 && items[gsel] ? items[gsel].dataset.t : gt.value); gt.blur();
  } else if (e.key === "Escape") { gr.classList.remove("show"); gt.blur(); }
});
gr.addEventListener("mousedown", (e) => { const d = e.target.closest("[data-t]"); if (d) { setGlobalTicker(d.dataset.t); gr.classList.remove("show"); } });
gt.addEventListener("blur", () => setTimeout(() => gr.classList.remove("show"), 150));

/* ------------------------------------------------------------------ options, theme, palette, shortcuts */
$("#opt-crore").addEventListener("change", (e) => { S.crore = e.target.checked; LS.set("crore", S.crore); if (S.result) renderResult(S.result); });
$("#opt-offline").addEventListener("change", async (e) => { await apiPost("/api/ib/settings", { offline: e.target.checked }); if (e.target.checked && !S.ticker.startsWith("DEMO")) setGlobalTicker("DEMO"); });
$("#theme-btn").addEventListener("click", () => {
  S.theme = S.theme === "dark" ? "light" : "dark"; LS.set("theme", S.theme);
  document.documentElement.dataset.theme = S.theme;
  const th = themeLayout();
  $$(".chart").forEach((el) => { if (el._fig) drawChart(el, el._fig); else if (el.data) Plotly.relayout(el, th); });
});

const pal = $("#palette"), pq = $("#palette-q"), pl = $("#palette-list");
let psel = 0;
function openPalette() { pal.classList.remove("hidden"); pq.value = ""; drawPalette(); pq.focus(); }
/* Command line. "AAPL DCF" opens DCF for AAPL; "7203.T" sets the company; "japan" or "JP" flies World View there;
   anything else filters tools. Each result is an action with a link. */
const WORLD_CODES = { us: "US", usa: "US", america: "US", "united states": "US", in: "IN", india: "IN", cn: "CN", china: "CN", hk: "HK", "hong kong": "HK",
  jp: "JP", japan: "JP", kr: "KR", korea: "KR", "south korea": "KR", tw: "TW", taiwan: "TW", gb: "GB", uk: "GB", "united kingdom": "GB", britain: "GB",
  de: "DE", germany: "DE", fr: "FR", france: "FR", nl: "NL", netherlands: "NL", ch: "CH", switzerland: "CH", it: "IT", italy: "IT", es: "ES", spain: "ES",
  se: "SE", sweden: "SE", ca: "CA", canada: "CA", br: "BR", brazil: "BR", mx: "MX", mexico: "MX", au: "AU", australia: "AU", sg: "SG", singapore: "SG",
  sa: "SA", saudi: "SA", "saudi arabia": "SA", za: "ZA", "south africa": "ZA", id: "ID", indonesia: "ID" };
const TICKERISH = /^(\^?[A-Z0-9][A-Z0-9&\-]{0,11}(\.[A-Z]{1,3})?|DEMO(-[A-E])?)$/;
function toolMatch(word) {
  const w = word.toLowerCase();
  return S.tools.find((t) => t.id === w) || S.tools.find((t) => t.name.toLowerCase().startsWith(w))
    || S.tools.find((t) => t.name.toLowerCase().split(/[^a-z]+/).includes(w));
}
function paletteActions(raw) {
  const q = raw.trim(), ql = q.toLowerCase(), acts = [];
  if (WORLD_CODES[ql]) acts.push({ href: "/world#" + WORLD_CODES[ql], label: `Fly to ${ql.length <= 2 ? WORLD_CODES[ql] : q} on World View`, tag: "World View" });
  const parts = q.split(/\s+/);
  if (parts.length >= 2 && TICKERISH.test(parts[0].toUpperCase()) && !toolMatch(parts[0])) {
    const t = toolMatch(parts.slice(1).join(" "));
    if (t) acts.push({ href: `#/${t.id}?ticker=${encodeURIComponent(parts[0].toUpperCase())}`, label: `${t.name} for ${parts[0].toUpperCase()}`, tag: "Run" });
  }
  if (parts.length === 1 && q && TICKERISH.test(q.toUpperCase()) && !toolMatch(q))
    acts.push({ href: `#/${S.tool ? S.tool.id : "tearsheet"}?ticker=${encodeURIComponent(q.toUpperCase())}`, label: `Open ${q.toUpperCase()}${S.tool ? " in " + S.tool.name : " tearsheet"}`, tag: "Company" });
  for (const t of S.tools.filter((t) => !ql || (t.name + " " + t.group + " " + t.desc + " " + t.id).toLowerCase().includes(ql)))
    acts.push({ href: "#/" + t.id, label: t.name, tag: t.group });
  return acts.slice(0, 40);
}
let PACTS = [];
function drawPalette() {
  PACTS = paletteActions(pq.value);
  psel = Math.min(psel, Math.max(0, PACTS.length - 1));
  pl.innerHTML = PACTS.map((x, i) => `<div data-i="${i}" class="${i === psel ? "on" : ""}">${esc(x.label)}<span>${esc(x.tag)}</span></div>`).join("")
    || `<div class="muted">Try "AAPL DCF", "RELIANCE.NS comps", "7203.T" or "japan"</div>`;
}
function runAction(x) {
  pal.classList.add("hidden");
  if (!x) return;
  if (x.href.startsWith("/world")) { saveIB(); location.href = x.href; } else location.hash = x.href;
}
pq.addEventListener("input", () => { psel = 0; drawPalette(); });
pq.addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown") { psel = Math.min(PACTS.length - 1, psel + 1); drawPalette(); e.preventDefault(); }
  else if (e.key === "ArrowUp") { psel = Math.max(0, psel - 1); drawPalette(); e.preventDefault(); }
  else if (e.key === "Enter" && PACTS[psel]) runAction(PACTS[psel]);
  else if (e.key === "Escape") pal.classList.add("hidden");
});
pl.addEventListener("click", (e) => { const d = e.target.closest("[data-i]"); if (d) runAction(PACTS[+d.dataset.i]); });
pal.addEventListener("click", (e) => { if (e.target === pal) pal.classList.add("hidden"); });
$("#palette-btn").addEventListener("click", openPalette);
document.addEventListener("keydown", (e) => {
  const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName);
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openPalette(); }
  else if (e.key === "/" && !typing) { e.preventDefault(); gt.focus(); gt.select(); }
  else if (e.key === "Escape") pal.classList.add("hidden");
});

/* ------------------------------------------------------------------ one website: Bonrein <-> World View, each remembers where you were */
function restoreScroll(el, y, ms = 15000) {
  if (!y) return;
  const t0 = Date.now(), win = el === window;
  const tick = () => {
    const max = win ? document.documentElement.scrollHeight - innerHeight : el.scrollHeight - el.clientHeight;
    if (max >= y - 2 || Date.now() - t0 > ms) { win ? scrollTo({ top: Math.min(y, max), behavior: "instant" }) : (el.scrollTop = Math.min(y, max)); return; }
    setTimeout(tick, 150);
  };
  tick();
}
const WHERE = {
  get: (k) => { try { return JSON.parse(localStorage.getItem("bonrein.where." + k) || "null"); } catch { return null; } },
  set: (k, v) => { try { localStorage.setItem("bonrein.where." + k, JSON.stringify(v)); } catch {} },
};
function hereIB() { return location.pathname.replace(/^\/ib$/, "/") + location.hash; }
function saveIB() {
  if (S.page) { WHERE.set("ib", { url: hereIB(), tool: S.page, scroll: scrollY, at: Date.now() }); return; }
  if (!S.tool) return;
  saveValues();
  WHERE.set("ib", { url: hereIB(), tool: S.tool.id, scroll: scrollY, at: Date.now() });
  try { sessionStorage.setItem("bonrein.result", JSON.stringify({ url: hereIB(), tool: S.tool.id, result: S.result })); }
  catch { sessionStorage.removeItem("bonrein.result"); }  // a very large result: the page simply reruns
}
(() => {  // came back to the same address? restore that tool's result and scroll position
  const w = WHERE.get("ib");
  if (!w || w.url !== hereIB()) return;
  let r = null;
  try { r = JSON.parse(sessionStorage.getItem("bonrein.result") || "null"); } catch {}
  S.restore = { tool: w.tool, scroll: w.scroll, result: r && r.url === w.url && r.tool === w.tool ? r.result : null };
})();
addEventListener("pagehide", saveIB);
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") saveIB(); });
document.addEventListener("click", (e) => {  // every World View link (top bar, home page) returns to the globe as you left it
  const a = e.target.closest("a.world-btn, a.world-btn-sx");
  if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;  // new tab: let the browser handle it
  e.preventDefault(); saveIB();
  const w = WHERE.get("world");
  location.href = "/world" + (w && w.hash ? w.hash : "");
});
function toast(html, ms = 3200) {
  const t = $("#toast"); t.innerHTML = html; t.classList.add("show");
  clearTimeout(toast.timer); toast.timer = setTimeout(() => t.classList.remove("show"), ms);
}
async function saveBookmark(t) {
  const inputs = Object.fromEntries(Object.entries(collect()).filter(([k]) => !k.startsWith("_")));
  const tk = inputs.ticker || "";
  const name = prompt("Bookmark name:", t.name + (tk ? " · " + tk : ""));
  if (!name) return;
  saveValues();
  try {
    await apiPost("/api/ib/store/bookmark", { section: "ib", name: name.trim(), tool: t.id, tool_name: t.name, icon: t.group || "", ticker: tk,
      url: "/#/" + t.id, inputs, result: S.result, note: "" });
    toast(`Saved “${esc(name)}” · <a href="#/bookmarks">open Bookmarks</a>`);
  } catch (e) { toast(`<span class="down">Could not save: ${esc(e.message)}</span>`); }
}

init().catch((e) => { $("#tool-out").innerHTML = `<div class="err">Could not load the IB suite: ${esc(e.message)}</div>`; });
