(() => {
  "use strict";
  const rail = document.getElementById("report-sidebar");
  const nav = document.getElementById("report-toc");
  const toggle = rail.querySelector(".toc-toggle");
  const locationLabel = toggle.querySelector(".toc-location");
  const links = Array.from(nav.querySelectorAll("a[href^='#']"));
  const sections = links.map(link => document.getElementById(link.hash.slice(1)));
  const desktop = window.matchMedia("(min-width: 720px)");
  if (!links.length || sections.some(section => !section)) return;

  let active = -1;
  let frame = 0;
  function revealActive() {
    if (active === -1 || !nav.clientHeight) return;
    const link = links[active].getBoundingClientRect();
    const bounds = nav.getBoundingClientRect();
    if (link.top < bounds.top) nav.scrollTop += link.top - bounds.top;
    else if (link.bottom > bounds.bottom) nav.scrollTop += link.bottom - bounds.bottom;
  }
  function readPosition() {
    frame = 0;
    const marker = desktop.matches ? 26 : rail.getBoundingClientRect().height + 20;
    let index = 0;
    for (let i = 1; i < sections.length; i++) {
      if (sections[i].getBoundingClientRect().top > marker) break;
      index = i;
    }
    const doc = document.scrollingElement;
    if (doc && doc.scrollTop > 0 && doc.scrollHeight - doc.clientHeight - doc.scrollTop < 2) {
      index = sections.length - 1;
    }
    if (index === active) return;
    if (active >= 0) links[active].removeAttribute("aria-current");
    active = index;
    links[index].setAttribute("aria-current", "location");
    locationLabel.textContent = sections[index].querySelector("h2").textContent;
    revealActive();
  }
  function scheduleRead() {
    if (!frame) frame = requestAnimationFrame(readPosition);
  }
  function setOpen(open) {
    toggle.setAttribute("aria-expanded", String(open));
    if (open) revealActive();
  }
  function isOpen() {
    return !desktop.matches && toggle.getAttribute("aria-expanded") === "true";
  }
  toggle.addEventListener("click", () => setOpen(!isOpen()));
  nav.addEventListener("click", event => {
    const link = event.target.closest("a[href]");
    if (!link || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    if (isOpen()) {
      setOpen(false);
      document.getElementById(link.hash.slice(1)).focus({preventScroll: true});
    }
    scheduleRead();
  });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && isOpen()) {
      setOpen(false);
      toggle.focus({preventScroll: true});
    }
  });
  function closeOutside(event) {
    if (isOpen() && !rail.contains(event.target)) setOpen(false);
  }
  document.addEventListener("pointerdown", closeOutside);
  document.addEventListener("focusin", closeOutside);
  desktop.addEventListener("change", () => { setOpen(false); scheduleRead(); });
  window.addEventListener("scroll", scheduleRead, {passive: true});
  window.addEventListener("resize", scheduleRead);
  window.addEventListener("hashchange", scheduleRead);
  window.addEventListener("pageshow", scheduleRead);
  window.addEventListener("load", scheduleRead);
  if (window.ResizeObserver) {
    new ResizeObserver(scheduleRead).observe(document.getElementById("report-content"));
  }
  document.body.classList.add("report-ready");
  readPosition();
})();
