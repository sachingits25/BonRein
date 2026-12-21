/* Shared by Bonrein (/) and World View (/world): the Bonrein | World View switch and the circular page transition.
   The pages' own click handlers still do the navigation (they save where you were first); this only adds the motion. */
(() => {
  const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const wipe = document.createElement("div");
  wipe.id = "sx-wipe";
  document.body.appendChild(wipe);

  // arriving from the other half: start covered, then open a circle from where the click happened
  try {
    const w = JSON.parse(sessionStorage.getItem("sx-wipe") || "null");
    sessionStorage.removeItem("sx-wipe");
    if (w && Date.now() - w.at < 8000 && !REDUCED) {
      wipe.style.setProperty("--x", w.x + "px"); wipe.style.setProperty("--y", w.y + "px");
      wipe.classList.add("out");
      requestAnimationFrame(() => requestAnimationFrame(() => wipe.classList.add("gone")));
      setTimeout(() => wipe.classList.remove("out", "gone"), 900);
    }
  } catch { /* storage blocked: no transition */ }

  function placePill(sw) {
    const on = sw.querySelector("a.on"), pill = sw.querySelector(".pill");
    if (!on || !pill) return;
    pill.style.left = on.offsetLeft + "px"; pill.style.width = on.offsetWidth + "px";
  }
  document.querySelectorAll(".sx-switch").forEach((sw) => {
    if (!sw.querySelector(".pill")) sw.insertAdjacentHTML("afterbegin", '<i class="pill" aria-hidden="true"></i>');
    placePill(sw);
    document.fonts && document.fonts.ready.then(() => placePill(sw));
    addEventListener("resize", () => placePill(sw));
  });

  // leaving: slide the pill, grow the circle from the click, then let the page's own handler navigate
  document.addEventListener("click", (e) => {
    const a = e.target.closest(".sx-switch a, a[data-sx]");
    if (!a || a.classList.contains("on") || a.dataset.go || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
    e.preventDefault(); e.stopImmediatePropagation();
    const sw = a.closest(".sx-switch");
    if (sw) { sw.querySelectorAll("a").forEach((x) => x.classList.toggle("on", x === a)); placePill(sw); }
    const x = e.clientX || innerWidth / 2, y = e.clientY || 60;
    try { sessionStorage.setItem("sx-wipe", JSON.stringify({ x, y, at: Date.now() })); } catch {}
    const go = () => { a.dataset.go = "1"; a.click(); delete a.dataset.go; };
    if (REDUCED) { go(); return; }
    wipe.style.setProperty("--x", x + "px"); wipe.style.setProperty("--y", y + "px");
    wipe.classList.remove("out", "gone"); void wipe.offsetWidth; wipe.classList.add("go");
    setTimeout(go, 430);
    setTimeout(() => wipe.classList.remove("go"), 3000);  // in case navigation was cancelled
  }, true);
})();
