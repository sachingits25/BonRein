/* Quant Globe forecast card: history draws in, a "today" marker lands, the range opens day by day.
   Hover or drag any future day: the price, the range and the sentence change together. Replay redraws.
   Every word comes from /api/qforecast (model output + sealed-test track record). Nothing says buy or sell. */
(function () {
  "use strict";
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const HZ = { 1: "1 day", 5: "1 week", 20: "1 month" };
  let st = null;   // {el, f, h, view, live, raf}

  function fmt(v, f) {
    const sym = f.currency_symbol || "";
    const loc = f.market === "IN" ? "en-IN" : "en-US";
    return sym + v.toLocaleString(loc, { minimumFractionDigits: v < 1000 ? 2 : 0, maximumFractionDigits: v < 1000 ? 2 : 0 });
  }
  const pctS = (x) => `${x > 0 ? "▲ +" : x < 0 ? "▼ −" : "■ "}${Math.abs(x * 100).toFixed(1)}%`;
  const dWords = (iso) => new Date(iso + "T00:00:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });

  function render(el, f) {
    cancelAnimationFrame(st?.raf);
    st = { el, f, h: 5, view: localStorage.getItem("qf.view") || "simple", live: null, raf: 0 };
    el.innerHTML = `<div class="qf">
      <div class="qf-bar">
        <div class="qf-seg" role="group" aria-label="How far ahead">${[1, 5, 20].map((h) => `<button type="button" data-h="${h}" aria-pressed="${h === 5}">${HZ[h]}</button>`).join("")}</div>
        <div class="qf-seg" role="group" aria-label="View">${["simple", "pro"].map((v) => `<button type="button" data-v="${v}" aria-pressed="${v === st.view}">${v === "simple" ? "Simple" : "Pro"}</button>`).join("")}</div>
        <button type="button" class="qf-btn" data-replay>↻ Replay</button>
      </div>
      <div class="qf-read" aria-live="polite"></div>
      <svg class="qf-chart" role="img" aria-label="Past prices, then the forecast range opening day by day"></svg>
      <div class="qf-hint">Hover or drag across the shaded days to see any day. Replay draws it again.</div>
      <div class="qf-explain"></div></div>`;
    el.querySelectorAll("[data-h]").forEach((b) => b.addEventListener("click", () => { st.h = +b.dataset.h; press(el, "[data-h]", b); draw(true); explain(); }));
    el.querySelectorAll("[data-v]").forEach((b) => b.addEventListener("click", () => { st.view = b.dataset.v; localStorage.setItem("qf.view", st.view); press(el, "[data-v]", b); explain(); }));
    el.querySelector("[data-replay]").addEventListener("click", () => draw(true));
    const io = new IntersectionObserver(([e]) => { if (e.isIntersecting) { draw(true); io.disconnect(); } }, { threshold: 0.3 });
    io.observe(el.querySelector(".qf-chart"));
    explain();
  }
  function press(el, sel, b) { el.querySelectorAll(sel).forEach((x) => x.setAttribute("aria-pressed", String(x === b))); }

  /* the days shown follow the chosen horizon. Every forecast number stays anchored to the close the model saw
     (so the chart, the readout and the written explanation agree); a live price moves only the "now" dot. */
  function series() {
    const f = st.f, n = st.h === 1 ? 5 : st.h;
    const days = f.days.slice(0, Math.max(n, st.h));
    const nh = st.h === 20 ? 90 : 45;
    const hc = f.history.c.slice(-nh), hd = f.history.d.slice(-nh);
    return { days, hc, hd, last: f.last_price, now: st.live || f.last_price };
  }

  function draw(animate) {
    cancelAnimationFrame(st.raf);
    const svg = st.el.querySelector(".qf-chart"), f = st.f, { days, hc, hd, now } = series();
    if (!hc.length) { svg.outerHTML = `<p class="qf-note">No price history cached for this stock.</p>`; return; }
    const W = svg.clientWidth || 700, H = svg.clientHeight || 300, L = 10, R = 74, T = 16, B = 26;
    const lo = Math.min(...hc, ...days.map((d) => d.low)), hi = Math.max(...hc, ...days.map((d) => d.high)), pad = (hi - lo) * 0.06;
    const y0 = lo - pad, y1 = hi + pad, PW = W - L - R, split = L + PW * 0.58;
    const X = (i) => i < hc.length ? L + (i / (hc.length - 1)) * (split - L) : split + ((i - hc.length + 1) / days.length) * (L + PW - split);
    const Y = (v) => T + (1 - (v - y0) / (y1 - y0)) * (H - T - B);
    const hist = hc.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join("");
    let hlen = 0; for (let i = 1; i < hc.length; i++) hlen += Math.hypot(X(i) - X(i - 1), Y(hc[i]) - Y(hc[i - 1]));
    const tx = X(hc.length - 1), ty = Y(now);
    const grid = [0, 1, 2, 3, 4].map((g) => y0 + (y1 - y0) * g / 4);
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.innerHTML = `
      ${grid.map((v) => `<line class="g" x1="${L}" x2="${W - R + 4}" y1="${Y(v)}" y2="${Y(v)}"/><text x="${W - R + 8}" y="${Y(v) + 4}">${esc(fmt(v, f))}</text>`).join("")}
      <text x="${L}" y="${H - 8}">${esc(dWords(hd[0]))}</text>
      <text x="${X(hc.length + days.length - 1)}" y="${H - 8}" text-anchor="end">${esc(dWords(days[days.length - 1].date))}</text>
      <path class="band" d=""/><path class="mid" d=""/>
      <path class="hist" d="${hist}" style="--len:${hlen.toFixed(0)}"/>
      <g class="today" transform="translate(${tx},0)"><line y1="${T - 6}" y2="${H - B}"/><text y="${H - 8}" text-anchor="middle">Today</text></g>
      <circle class="last" cx="${tx}" cy="${ty}" r="5"/>
      <line class="cur" y1="${T}" y2="${H - B}" visibility="hidden"/><circle class="curdot" r="5" visibility="hidden"/>
      <rect class="hit" x="${tx}" y="0" width="${L + PW - tx}" height="${H}" fill="transparent"/>`;
    const band = svg.querySelector(".band"), mid = svg.querySelector(".mid");
    const bandPath = (n) => {
      if (!n) return ["", ""];
      const up = days.slice(0, n).map((d, i) => `L${X(hc.length + i).toFixed(1)},${Y(d.high).toFixed(1)}`).join("");
      const dn = days.slice(0, n).map((d, i) => `L${X(hc.length + i).toFixed(1)},${Y(d.low).toFixed(1)}`).reverse().join("");
      const m = days.slice(0, n).map((d, i) => `L${X(hc.length + i).toFixed(1)},${Y(d.mid).toFixed(1)}`).join("");
      return [`M${tx},${ty}${up}${dn}Z`, `M${tx},${ty}${m}`];
    };
    const geo = { X, Y, tx, hcN: hc.length, days, svg };
    st.geo = geo;
    if (!animate || REDUCED) {
      svg.classList.add("done");
      const [b, m] = bandPath(days.length); band.setAttribute("d", b); mid.setAttribute("d", m);
      wire(geo); readout(st.h - 1); return;
    }
    svg.classList.remove("done"); svg.classList.add("play"); wire(geo);
    const t0 = performance.now(), D1 = 900, D2 = 300, D3 = 1400;
    const step = (now) => {
      const t = now - t0;
      if (t > D1 + D2) {
        const k = Math.min(1, (t - D1 - D2) / D3), n = Math.max(1, Math.ceil((1 - (1 - k) ** 2) * days.length));
        const [b, m] = bandPath(n); band.setAttribute("d", b); mid.setAttribute("d", m);
        readout(n - 1, true);
        if (k >= 1) { svg.classList.add("done"); readout(st.h - 1); return; }
      }
      st.raf = requestAnimationFrame(step);
    };
    st.raf = requestAnimationFrame(step);
  }

  function wire(g) {
    const hit = g.svg.querySelector(".hit"), cur = g.svg.querySelector(".cur"), dot = g.svg.querySelector(".curdot");
    const at = (ev) => {
      const r = g.svg.getBoundingClientRect(), x = ((ev.touches ? ev.touches[0].clientX : ev.clientX) - r.left) * (g.svg.viewBox.baseVal.width / r.width);
      let best = 0, bd = Infinity; g.days.forEach((d, i) => { const dd = Math.abs(g.X(g.hcN + i) - x); if (dd < bd) { bd = dd; best = i; } });
      const d = g.days[best];
      cur.setAttribute("x1", g.X(g.hcN + best)); cur.setAttribute("x2", g.X(g.hcN + best)); cur.setAttribute("visibility", "visible");
      dot.setAttribute("cx", g.X(g.hcN + best)); dot.setAttribute("cy", g.Y(d.mid)); dot.setAttribute("visibility", "visible");
      readout(best);
    };
    hit.addEventListener("pointermove", at); hit.addEventListener("pointerdown", at);
    hit.addEventListener("touchmove", (e) => { e.preventDefault(); at(e); }, { passive: false });
    hit.addEventListener("pointerleave", () => { cur.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); readout(st.h - 1); });
  }

  /* one line that always agrees with the chart: date, middle price, range, chance */
  function readout(i, opening) {
    const f = st.f, { days, last } = series(), d = days[Math.min(i, days.length - 1)];
    const ch = d.mid / last - 1;
    const p = Math.round(d.p_up * 100);
    st.el.querySelector(".qf-read").innerHTML = `
      <div class="qf-day">${esc(dWords(d.date))} · ${d.day} market day${d.day > 1 ? "s" : ""} ahead · from the close of ${esc(fmt(last, f))} on ${esc(dWords(f.as_of))}${st.live && Math.abs(st.live / last - 1) > 1e-4 ? ` · now ${esc(fmt(st.live, f))}` : ""}</div>
      <div class="qf-nums"><span class="qf-lbl">Most likely</span> <b class="qf-mid">${esc(fmt(d.mid, f))}</b> <span class="${Math.abs(ch) < 0.005 ? "flat" : ch > 0 ? "up" : "down"}">${Math.abs(ch) < 0.005 ? "≈ no change" : pctS(ch)}</span>
        <span class="qf-rng">8 in 10: ${esc(fmt(d.low, f))} – ${esc(fmt(d.high, f))}</span>
        <span class="qf-p">${p} in 100 chance of higher <small>(from the ${HZ[d.p_from]} forecast)</small></span></div>
      ${opening ? "" : `<div class="qf-say">${esc(daySentence(d, last))}</div>`}`;
  }
  function daySentence(d, last) {
    const f = st.f, h = st.f.horizons[String(d.p_from)];
    const sure = Math.abs(d.p_up - 0.5) < 0.04 ? "close to a coin toss" : Math.abs(d.p_up - 0.5) < 0.08 ? "a slight lean" : "a lean";
    return `On ${dWords(d.date)}, ${f.name} will most likely be between ${fmt(d.low, f)} and ${fmt(d.high, f)}. ` +
           `Chance it ends higher than the last close: ${Math.round(d.p_up * 100)} in 100, ${sure}` + (h?.record?.beats_best_rule === false ? ", and the model's up-or-down call has not beaten a simple rule." : ".")
           + (h?.p_up_came_true != null ? ` When it gave a chance like this before, on markets it had never seen, the price rose ${Math.round(h.p_up_came_true * 100)} times in 100.` : "");
  }

  function explain() {
    const f = st.f, h = f.horizons[String(st.h)], s = h.sentences, box = st.el.querySelector(".qf-explain");
    if (st.view === "simple") {
      const blocks = [["Likely range (8 times in 10)", s.range], ["How sure", s.sure], ["What ₹10,000 could become", s.money], ["Three strongest reasons", s.reasons],
                      ["What could make it wrong", s.wrong], ["Track record", s.record]];
      box.innerHTML = `<p class="qf-honest">${esc(s.honest)}</p><p class="qf-note">About the next ${HZ[st.h]}:</p><ol class="qf-steps">${blocks.map(([t, x]) => `<li><b>${esc(t)}</b><span>${esc(x)}</span></li>`).join("")}</ol>
        <p class="qf-note">This is a statistical forecast, not advice. Prices to the close on ${esc(dWords(f.as_of))} · models trained ${esc(f.trained || "")}.</p>`;
      return;
    }
    const rows = [1, 5, 20].map((k) => { const x = f.horizons[String(k)], r = x.record || {};
      return `<tr><td>${HZ[k]}</td><td class="r">${(x.p_up * 100).toFixed(1)}%</td><td class="r">${(x.base_rate * 100).toFixed(1)}%</td>
        <td class="r">${esc(fmt(x.low, f))}</td><td class="r">${esc(fmt(x.mid, f))}</td><td class="r">${esc(fmt(x.high, f))}</td>
        <td class="r">${r.right_per_100 ?? "—"} / ${r.best_rule_per_100 ?? "—"}</td><td class="r">${r.range80_holds_pct ?? "—"}%</td></tr>`; }).join("");
    box.innerHTML = `<div class="qf-scroll"><table class="qf-t"><thead><tr><th>Ahead</th><th class="r">P(up)</th><th class="r">Base rate</th><th class="r">10%</th><th class="r">50%</th><th class="r">90%</th><th class="r">Right/100 vs best rule</th><th class="r">80% range held</th></tr></thead><tbody>${rows}</tbody></table></div>
      <h4>Feature pushes, ${HZ[st.h]} model (log-odds, after shrinkage)</h4>
      <table class="qf-t"><tbody>${(h.reasons || []).map((r) => `<tr><td>${esc(r.feature)}</td><td>${esc(r.words)}</td><td class="r ${r.push > 0 ? "up" : "down"}">${r.push > 0 ? "▲ +" : "▼ −"}${Math.abs(r.push).toFixed(4)}</td></tr>`).join("") || `<tr><td>No breakdown for this model.</td></tr>`}</tbody></table>
      <p class="qf-note">${esc(f.method)} Daily volatility ${(f.sigma_daily * 100).toFixed(2)}%. Track record: sealed final test on ${esc(String(h.record?.markets ?? 21))} markets never used in training or model choice, 2020-2026. Models: ${esc(JSON.stringify(f.models?.[String(st.h)] || {}))}.</p>`;
  }

  /* a live price moves the "now" dot smoothly; the forecast itself stays on the close the model used */
  function live(price, ticker) {
    if (!st || !price || !isFinite(price) || (ticker && ticker !== st.f.ticker) || !document.body.contains(st.el)) return;
    const from = st.live || st.f.last_price, t0 = performance.now();
    if (Math.abs(price - from) / from < 1e-6) return;
    if (REDUCED) { st.live = price; draw(false); return; }
    const go = (now) => { const k = Math.min(1, (now - t0) / 600); st.live = from + (price - from) * (1 - (1 - k) ** 3); draw(false); if (k < 1) requestAnimationFrame(go); };
    requestAnimationFrame(go);
  }
  window.QF = { render, live };
})();
