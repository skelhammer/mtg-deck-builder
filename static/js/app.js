/* MTG Deck Builder: small progressive enhancements. Every page works without this file. */
(function () {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private mode */ } },
  };

  function toast(text, kind) {
    $$(".toast").forEach(old => old.remove());
    const t = document.createElement("div");
    t.className = "toast" + (kind ? " toast-" + kind : ""); t.setAttribute("role", "status"); t.textContent = text;
    document.body.appendChild(t);
    setTimeout(() => t.remove(), kind === "error" ? 4500 : 2600);
  }

  /* ---- motion: pictures fade in once loaded, lists rise in order, cards tilt toward the pointer ---- */
  const FADE = ".pimg img, .cardgrid li > a img, .mimg img, .vthumb img, .binder img, .deckcard img, .arthero img, .cmdopt img, .cardpeek img, .dhead-art img";
  const RISE = [".pgroups", ".cardgrid", ".decklist", ".binders", ".tiles", ".versions", ".cmdpick", ".stats"];
  function reveal(img) {
    if (img.classList.contains("in")) return;
    const done = () => img.classList.add("in");
    if (img.complete && img.naturalWidth) done();
    else { img.addEventListener("load", done, { once: true }); img.addEventListener("error", done, { once: true }); }
  }
  function settle(root) {
    if (root.matches && root.matches(FADE)) reveal(root);
    $$(FADE, root).forEach(reveal);
    RISE.forEach(sel => $$(sel, root).forEach(list => {
      let i = 0;
      [...list.children].forEach(el => {
        if (el.matches(".pgroup")) $$(".pcard", el).forEach(c => c.style.setProperty("--i", i++));
        else el.style.setProperty("--i", i++);
      });
    }));
  }
  settle(document);
  new MutationObserver(list => list.forEach(m => m.addedNodes.forEach(n => { if (n.nodeType === 1) settle(n); })))
    .observe(document.body, { childList: true, subtree: true });

  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const finePointer = matchMedia("(hover: hover) and (pointer: fine)");
  const TILT = ".pimg, .cardgrid li > a, .mimg .tilt, .deck-mode-grid .dc-pic, .deckcard, .binder, .cmdopt";
  let tiltEl = null, tiltEvent = null, tiltFrame = 0;
  function untilt(el) {
    el.classList.remove("tilting");
    ["--rx", "--ry", "--mx", "--my"].forEach(p => el.style.removeProperty(p));
  }
  function tiltNow() {
    tiltFrame = 0;
    if (!tiltEl || !tiltEvent) return;
    const b = tiltEl.getBoundingClientRect();
    if (!b.width || !b.height) return;
    const x = Math.min(1, Math.max(0, (tiltEvent.clientX - b.left) / b.width));
    const y = Math.min(1, Math.max(0, (tiltEvent.clientY - b.top) / b.height));
    const max = tiltEl.matches(".deckcard, .binder, .cmdopt") ? 4 : tiltEl.matches(".pimg") ? 9 : 13;
    tiltEl.style.setProperty("--rx", ((0.5 - y) * max * 2).toFixed(2) + "deg");
    tiltEl.style.setProperty("--ry", ((x - 0.5) * max * 2).toFixed(2) + "deg");
    tiltEl.style.setProperty("--mx", (x * 100).toFixed(1) + "%");
    tiltEl.style.setProperty("--my", (y * 100).toFixed(1) + "%");
  }
  document.addEventListener("pointermove", e => {
    if (e.pointerType !== "mouse" || calm.matches || !finePointer.matches) return;
    const el = e.target.closest ? e.target.closest(TILT) : null;
    if (el !== tiltEl) {
      if (tiltEl) untilt(tiltEl);
      tiltEl = el;
      if (el) el.classList.add("tilting");
    }
    tiltEvent = e;
    if (tiltEl && !tiltFrame) tiltFrame = requestAnimationFrame(tiltNow);
  }, { passive: true });
  document.addEventListener("pointerleave", () => { if (tiltEl) untilt(tiltEl); tiltEl = null; });

  /* Animate a change to the page where the browser can (switching deck views and modes). */
  const smoothly = change => (document.startViewTransition && !calm.matches ? document.startViewTransition(change) : change());

  /* ---- light / dark ---- */
  $$("[data-theme-toggle]").forEach(b => b.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("theme", next); } catch (e) { /* ignore */ }
  }));

  /* ---- card picture on hover (rows only; pictures enlarge in place) ---- */
  const peek = $("#cardPeek");
  let peekTimer = null, hideTimer = null, token = 0;
  function showPeek(row) {
    const url = row.dataset.img;
    if (!peek || !url || row.closest(".deck-mode-grid, .deck-mode-stack")) return;
    const tok = ++token;
    const foil = foilOf(row);
    peek.classList.toggle("foilfx", !!foil);
    peek.classList.toggle("etched", foil === "etched");
    const place = () => {
      if (tok !== token) return;
      let img = peek.querySelector("img");
      if (!img) { peek.innerHTML = '<img alt="">'; img = peek.querySelector("img"); }
      if (img.getAttribute("src") !== url) img.src = url;
      img.alt = row.dataset.name || "";
      const b = row.getBoundingClientRect(), w = 230, h = 320;
      const right = b.right + 12 + w > innerWidth;
      peek.style.left = Math.max(8, Math.min(innerWidth - w - 8, right ? b.left - w - 12 : b.right + 12)) + "px";
      peek.style.top = Math.max(8, Math.min(innerHeight - h - 8, b.top - 60)) + "px";
      peek.hidden = false;
    };
    if (peek.hidden) { place(); return; }
    const pre = new Image(); pre.src = url;
    (pre.decode ? pre.decode() : Promise.resolve()).catch(() => {}).then(place);
  }
  function hidePeek(now) {
    clearTimeout(peekTimer); clearTimeout(hideTimer); token++;
    if (!peek) return;
    if (now) { peek.hidden = true; return; }
    hideTimer = setTimeout(() => { peek.hidden = true; }, 140);
  }

  /* ---- card details pop-up (fetched ahead of time while the pointer rests on a card) ---- */
  const modal = $("#cardModal");
  const panels = new Map();
  function getPanel(url) {
    if (!panels.has(url)) {
      const p = fetch(url, { headers: { "X-Requested-With": "fetch" } })
        .then(r => { if (!r.ok) throw new Error(r.status); return r.text(); })
        .then(html => {
          const m = html.match(/<img[^>]+src="([^"]+)"/);
          if (m) new Image().src = m[1].replace(/&amp;/g, "&");  // warm the big picture too
          return html;
        });
      p.catch(() => panels.delete(url));
      panels.set(url, p);
    }
    return panels.get(url);
  }
  let prefetchTimer = null;
  document.addEventListener("pointerover", e => {
    const el = e.target.closest ? e.target.closest("[data-panel]") : null;
    clearTimeout(prefetchTimer);
    if (el) prefetchTimer = setTimeout(() => getPanel(el.dataset.panel).catch(() => {}), 110);
  });
  /* Foil look: a card shown from a foil copy (data-foil="foil" or "etched", or a deck's foil card). */
  const foilOf = el => (el && (el.dataset.foil || (el.matches(".dc.foil") ? "foil" : ""))) || "";
  function setFoil(card, finish) {
    $$(".mimg .tilt", card).forEach(t => { t.classList.toggle("foilfx", !!finish); t.classList.toggle("etched", finish === "etched"); });
    $$("[data-foil-toggle]", card).forEach(b => b.setAttribute("aria-pressed", String(!!finish)));
  }
  document.addEventListener("click", e => {
    const b = e.target.closest && e.target.closest("[data-foil-toggle]");
    if (!b) return;
    const card = b.closest(".mcard"), on = b.getAttribute("aria-pressed") !== "true";
    setFoil(card, on ? b.dataset.foilToggle : "");
  });
  /* What the pop-up's card is: a deck card (its slot) or a collection copy, for switching versions. */
  let modalCtx = {};
  const ctxOf = el => {
    const w = el && el.closest(".dcw"), deckEl = el && el.closest("#deckView");
    if (w) return { slot: w.dataset.slot, locked: deckEl && !deckEl.classList.contains("editing") };
    return el && el.dataset.owned ? { copy: el.dataset.owned } : {};
  };
  async function openCard(url, foil) {
    if (!modal) return false;
    const slot = $(".mslot", modal);
    slot.innerHTML = '<p class="status"><span class="spinner"></span> Loading…</p>';
    modal.hidden = false;
    document.body.style.overflow = "hidden";
    try {
      slot.innerHTML = await getPanel(url);
      if (foil) setFoil(slot, foil);
    } catch (e) {
      slot.innerHTML = '<p class="errbox">Could not load this card. <a href="' + url.replace(/panel\/(\?.*)?$/, "") + '">Open its page</a>.</p>';
    }
    $(".mbox", modal).focus?.();
    return true;
  }
  function closeCard() {
    if (modal && !modal.hidden) { modal.hidden = true; document.body.style.overflow = ""; browse = null; $(".mdeck", modal).hidden = true; }
  }
  /* Flip through a deck's cards in the pop-up: arrows, arrow keys or a swipe. */
  let browse = null;
  function browseTo(i) {
    if (!browse || i < 0 || i >= browse.list.length) return;
    browse.i = i;
    const nav = $(".mnav", modal);
    nav.hidden = false;
    $("[data-modal-pos]", nav).textContent = `${i + 1} / ${browse.list.length}`;
    $('[data-modal-step="-1"]', nav).disabled = i === 0;
    $('[data-modal-step="1"]', nav).disabled = i === browse.list.length - 1;
    browse.slot = slotOf(browse.list[i]);
    modalCtx = ctxOf(browse.list[i]);
    fillDeckBar(browse.list[i]);
    openCard(browse.list[i].dataset.panel, foilOf(browse.list[i]));
  }
  const slotOf = card => { const w = card.closest(".dcw"); return w ? w.dataset.slot : null; };
  /* In the pop-up, a deck card gets its count and a remove button (when the deck is unlocked). */
  function fillDeckBar(card) {
    const bar = modal && $(".mdeck", modal);
    if (!bar) return;
    const w = card && card.closest(".dcw"), deckEl = card && card.closest("#deckView");
    bar.hidden = !w;
    if (!w) return;
    const label = document.createElement("span");
    label.textContent = "In this deck";
    bar.replaceChildren(label);
    if (deckEl.classList.contains("editing")) {
      $$(".dc-edit form", w).forEach(f => bar.append(f.cloneNode(true)));
    } else {
      const b = document.createElement("button");
      b.type = "button"; b.className = "btn sm"; b.textContent = "Unlock to change";
      b.addEventListener("click", () => { const lock = $("[data-lock]", deckEl); if (lock) lock.click(); setTimeout(() => fillDeckBar(card), 150); });
      const n = document.createElement("b");
      n.textContent = "×" + (card.dataset.q || 1);
      bar.append(n);
      if (card.dataset.tg) {
        const t = document.createElement("span");
        t.className = "dc-tags";
        card.dataset.tg.split("|").forEach(x => { const i = document.createElement("i"); i.textContent = x; t.append(i); });
        bar.append(t);
      }
      bar.append(b);
    }
  }
  /* After an edit swaps the page in, keep the pop-up on the same card (or the next one if it left the deck). */
  function refreshBrowse() {
    if (!browse || !modal || modal.hidden) return;
    const pane = $('#deckView [data-pane="cards"]');
    const list = pane ? $$("[data-card]", pane).filter(c => c.offsetParent !== null) : [];
    if (!list.length) { closeCard(); return; }
    const i = list.findIndex(c => slotOf(c) === browse.slot);
    browse.list = list;
    if (i < 0) { browseTo(Math.min(browse.i, list.length - 1)); return; }
    browse.i = i;
    $("[data-modal-pos]", modal).textContent = `${i + 1} / ${list.length}`;
    fillDeckBar(list[i]);
  }
  function browseFrom(el) {
    const root = el.closest("[data-pane]");
    const list = root ? $$("[data-card]", root).filter(c => c.offsetParent !== null) : [];
    if (!modal || list.length < 2) return false;
    browse = { list, i: list.indexOf(el) };
    browseTo(browse.i);
    return true;
  }
  if (modal) {
    modal.addEventListener("click", e => {
      if (e.target === modal || e.target.closest("[data-modal-close]")) closeCard();
      const step = e.target.closest("[data-modal-step]");
      if (step && browse) browseTo(browse.i + Number(step.dataset.modalStep));
    });
    let x0 = null, y0 = null;
    modal.addEventListener("touchstart", e => { x0 = e.touches[0].clientX; y0 = e.touches[0].clientY; }, { passive: true });
    modal.addEventListener("touchend", e => {
      if (x0 === null || !browse) return;
      const dx = e.changedTouches[0].clientX - x0, dy = e.changedTouches[0].clientY - y0;
      if (Math.abs(dx) > 60 && Math.abs(dx) > 1.5 * Math.abs(dy)) browseTo(browse.i + (dx < 0 ? 1 : -1));
      x0 = null;
    }, { passive: true });
  }
  document.addEventListener("keydown", e => {
    if (e.key === "Escape") closeCard();
    const flip = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (flip && browse && modal && !modal.hidden && !e.target.matches("input, select, textarea")) {
      e.preventDefault(); browseTo(browse.i + flip);
    }
  });

  function bindCards(root) {
    $$("[data-panel]", root).forEach(el => {
      el.addEventListener("click", e => {
        if (e.ctrlKey || e.metaKey || e.shiftKey || e.button === 1) return;  // new tab: follow the link
        e.preventDefault(); hidePeek(true);
        if (!(el.matches(".dc") && browseFrom(el))) {
          browse = null;
          modalCtx = ctxOf(el);
          if (modal) { $(".mnav", modal).hidden = true; fillDeckBar(null); }
          openCard(el.dataset.panel, foilOf(el));
        }
      });
      if (el.classList.contains("pcard")) return;
      el.addEventListener("mouseenter", () => {
        clearTimeout(peekTimer); clearTimeout(hideTimer);
        peekTimer = setTimeout(() => { if (el.matches(":hover")) showPeek(el); }, peek && !peek.hidden ? 0 : 150);
      });
      el.addEventListener("mouseleave", () => hidePeek(false));
    });
  }
  bindCards(document);
  /* Copy buttons: data-copy names the element whose text (or value) to copy. Over plain http
     (a phone on the home network) the clipboard API is off, so copy through a hidden text box. */
  function copyText(text, done) {
    const fallback = () => {
      const t = document.createElement("textarea");
      t.value = text; t.setAttribute("readonly", ""); t.style.cssText = "position:fixed;top:0;left:0;opacity:0";
      document.body.append(t); t.select();
      let ok = false;
      try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
      t.remove();
      toast(ok ? done : "Couldn't copy: select the text instead");
    };
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(() => toast(done), fallback);
    else fallback();
  }
  document.addEventListener("click", e => {
    const b = e.target.closest && e.target.closest("[data-copy]");
    if (!b) return;
    const src = $(b.dataset.copy);
    if (!src) return;
    copyText((src.value !== undefined ? src.value : src.textContent).trim(), b.dataset.copied || "Copied");
  });
  /* For page scripts (the playtester): show a card's details in the pop-up. */
  window.mtgOpenCard = url => { browse = null; if (modal) { $(".mnav", modal).hidden = true; fillDeckBar(null); } openCard(url); };

  /* ---- filter boxes over a list (e.g. a card's printings) ---- */
  document.addEventListener("input", e => {
    const input = e.target;
    if (!input.matches || !input.matches("input[data-filter]")) return;
    const q = input.value.trim().toLowerCase();
    $$(input.dataset.filter).forEach(el => el.classList.toggle("findoff", !!q && !(el.dataset.find || "").includes(q)));
  });

  /* ---- versions: every printing of the pop-up's card; for a deck card or a collection copy,
     tapping Normal or Foil on one switches it there ---- */
  async function showVersions(btn, keepScroll) {
    const box = btn.closest(".mslot") || btn.closest("main"), card = btn.closest(".mcard");
    const old = box && $(".mversions", box);
    if (old && !keepScroll) { old.remove(); btn.setAttribute("aria-expanded", "false"); return; }
    const q = new URLSearchParams({ shown: btn.dataset.shown || "", next: location.pathname + location.search });
    if (box.matches(".mslot") && modalCtx.slot) { q.set("slot", modalCtx.slot); if (modalCtx.locked) q.set("locked", "1"); }
    else if (box.matches(".mslot") && modalCtx.copy) q.set("copy", modalCtx.copy);
    btn.classList.add("busy");
    try {
      const r = await fetch(btn.dataset.versions + "?" + q, { headers: { "X-Requested-With": "fetch" } });
      if (!r.ok) throw new Error(r.status);
      const t = document.createElement("div");
      t.innerHTML = await r.text();
      const list = t.firstElementChild;
      if (old) old.replaceWith(list); else card.after(list);
      btn.setAttribute("aria-expanded", "true");
      if (!keepScroll) list.scrollIntoView({ behavior: calm.matches ? "auto" : "smooth", block: "start" });
    } catch (err) { toast("Couldn't load the versions"); }
    finally { btn.classList.remove("busy"); }
  }
  document.addEventListener("click", async e => {
    const v = e.target.closest && e.target.closest("[data-versions]");
    if (v) { showVersions(v); return; }
    const show = e.target.closest && e.target.closest("[data-version-show]");
    if (!show || !modal || !show.closest(".mslot")) return;
    const slot = $(".mslot", modal);
    try {
      const t = document.createElement("div");
      t.innerHTML = await getPanel(show.dataset.versionShow);
      const fresh = t.querySelector(".mcard");
      if (!fresh) return;
      $(".mcard", slot).replaceWith(fresh);
      $$(".vtile.current", slot).forEach(r => r.classList.remove("current"));
      show.closest(".vtile").classList.add("current");
      const btn = $("[data-versions]", fresh);
      if (btn) btn.setAttribute("aria-expanded", "true");
      $(".mbox", modal).scrollTo({ top: 0, behavior: calm.matches ? "auto" : "smooth" });
    } catch (err) { toast("Couldn't load that version"); }
  });
  document.addEventListener("input", e => {
    if (!e.target.matches("[data-vfilter]")) return;
    const words = e.target.value.toLowerCase().split(/\s+/).filter(Boolean);
    $$(".vtile", e.target.closest(".mversions, .vpickbox")).forEach(r => { r.hidden = !words.every(w => r.dataset.vtext.includes(w)); });
  });

  /* The edit page: Change version opens the pictures; picking one fills the form (Save keeps it). */
  document.addEventListener("click", e => {
    const t = e.target.closest && e.target.closest("[data-version-toggle]");
    if (t) {
      const dlg = document.getElementById(t.getAttribute("aria-controls"));
      if (dlg && dlg.showModal) { dlg.showModal(); const f = $(".vfilter", dlg); if (f && !matchMedia("(pointer: coarse)").matches) f.focus(); }
      return;
    }
    const shut = e.target.closest && e.target.closest("[data-version-close]");
    if (shut) { shut.closest("dialog").close(); return; }
    if (e.target.matches && e.target.matches("dialog.vpickbox")) { e.target.close(); return; }  // a click on the backdrop
    const pick = e.target.closest && e.target.closest("[data-pick]");
    if (!pick) return;
    const form = $("form.stack"), field = form && form.querySelector('[name="printing"]');
    if (!field) return;
    field.value = pick.dataset.pick;
    const img = $("[data-version-img]"), label = $("[data-version-label]");
    if (img && pick.dataset.img) img.src = pick.dataset.img;
    if (label) label.textContent = pick.dataset.label;
    $$(".vtile.current").forEach(r => r.classList.remove("current"));
    pick.closest(".vtile").classList.add("current");
    const dlg = pick.closest("dialog");
    if (dlg) dlg.close();
    toast("Version picked: press Save to keep it");
  });

  /* ---- editing in place: forms marked data-live post in the background and swap in the new page ---- */
  let liveBusy = false;
  document.addEventListener("submit", async e => {
    const form = e.target;
    const ask = (e.submitter && e.submitter.dataset.confirm) || form.dataset.confirm;
    if (ask && !confirm(ask)) { e.preventDefault(); return; }
    if (!form.matches("form[data-live]") || !window.fetch || !window.DOMParser) return;
    e.preventDefault();
    if (liveBusy) return;
    liveBusy = true;
    const data = new FormData(form);
    if (e.submitter && e.submitter.name) data.set(e.submitter.name, e.submitter.value);
    const refocus = form.dataset.refocus, action = form.getAttribute("action");
    form.classList.add("busy");
    try {
      const r = await fetch(form.action, { method: "POST", body: data, credentials: "same-origin" });
      const doc = new DOMParser().parseFromString(await r.text(), "text/html");
      const next = doc.querySelector("main"), cur = $("main");
      if (!r.ok || !next || !cur) throw new Error(r.status);
      $$(".messages li", next).forEach(li => toast(li.textContent.trim(), (li.className.match(/msg-(\w+)/) || [])[1]));
      $$(".messages", next).forEach(m => m.remove());
      $$("img", next).forEach(img => img.classList.add("in"));
      next.dataset.static = "";
      const samePage = new URL(r.url).pathname === location.pathname;
      const y = scrollY;
      cur.replaceWith(next);
      document.title = doc.title;
      if (r.url !== location.href) history.pushState(null, "", r.url);
      scrollTo(0, samePage ? y : 0);
      wire(next);
      if (form.hasAttribute("data-close-modal")) closeCard(); else refreshBrowse();
      if (refocus) {
        const again = [...$$("form", next)].find(f => f.getAttribute("action") === action);
        const field = again && again.querySelector(`[name="${refocus}"]`);
        if (field) field.focus({ preventScroll: true });
      }
    } catch (err) {
      form.removeAttribute("data-live");
      form.requestSubmit ? form.requestSubmit(e.submitter) : form.submit();  // fall back to a normal post
    } finally {
      liveBusy = false;
      form.classList.remove("busy");
    }
  });
  document.addEventListener("change", e => {
    const el = e.target;
    if (el.form && el.form.matches("[data-autosubmit]")) el.form.requestSubmit();
    if (el.matches("select[data-newname]")) {
      el.classList.toggle("isnew", el.value === "__new__");
      if (el.value === "__new__") { const box = el.nextElementSibling; if (box) box.focus(); }
    }
    if (el.matches("[data-select-all]")) $$('input[name="copy"]').forEach(b => { b.checked = el.checked; });
    if (el.matches('[data-select-all], input[name="copy"]')) countPicked();
  });
  function countPicked() {
    const bar = $("[data-bulk-count]");
    if (!bar) return;
    const n = $$('input[name="copy"]:checked').length;
    bar.textContent = n ? `${n} selected` : "Tick cards to move or remove them";
    bar.closest(".bulkbar").classList.toggle("on", n > 0);
  }

  /* ---- card name box with suggestions (pictures, arrow keys, Enter) ---- */
  let sugTimer = null, sugSeq = 0;
  function sugRender(box, cards) {
    const list = $(".suggest-list", box);
    list.innerHTML = "";
    cards.forEach(c => {
      const b = document.createElement("button");
      b.type = "button"; b.className = "sopt"; b.setAttribute("role", "option");
      b.dataset.id = c.id; b.dataset.name = c.name;
      b.innerHTML = (c.img ? '<img alt="" width="34" height="47">' : "<i></i>") + "<span><b></b><small></small></span>";
      if (c.img) b.querySelector("img").src = c.img;
      b.querySelector("b").textContent = c.name;
      b.querySelector("small").textContent = c.type;
      list.appendChild(b);
    });
    list.hidden = !cards.length;
    box.dataset.active = "-1";
  }
  function sugPick(box, opt) {
    $("[data-suggest]", box).value = opt.dataset.name;
    $('input[name="card"]', box).value = opt.dataset.id;
    $(".suggest-list", box).hidden = true;
  }
  document.addEventListener("input", e => {
    const input = e.target;
    if (!input.matches || !input.matches("[data-suggest]")) return;
    const box = input.closest(".suggest");
    $('input[name="card"]', box).value = "";
    clearTimeout(sugTimer);
    const q = input.value.trim();
    if (q.length < 2) { $(".suggest-list", box).hidden = true; return; }
    const seq = ++sugSeq;
    sugTimer = setTimeout(() => {
      fetch(input.dataset.suggest + "?q=" + encodeURIComponent(q), { credentials: "same-origin" })
        .then(r => r.json()).then(d => { if (seq === sugSeq) sugRender(box, d.cards || []); }).catch(() => {});
    }, 110);
  });
  document.addEventListener("keydown", e => {
    const input = e.target;
    if (!input.matches || !input.matches("[data-suggest]")) return;
    const box = input.closest(".suggest"), list = $(".suggest-list", box), opts = $$(".sopt", list);
    if (list.hidden || !opts.length) return;
    let i = +box.dataset.active;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      i = (i + (e.key === "ArrowDown" ? 1 : -1) + opts.length) % opts.length;
    } else if (e.key === "Enter" && i >= 0) {
      e.preventDefault(); sugPick(box, opts[i]); return;
    } else if (e.key === "Escape") {
      list.hidden = true; return;
    } else return;
    box.dataset.active = i;
    opts.forEach((o, k) => o.classList.toggle("on", k === i));
    opts[i].scrollIntoView({ block: "nearest" });
  });
  document.addEventListener("click", e => {
    const opt = e.target.closest && e.target.closest(".sopt");
    if (opt) { const box = opt.closest(".suggest"); sugPick(box, opt); $("[data-suggest]", box).focus(); return; }
    $$(".suggest-list").forEach(l => { if (!l.closest(".suggest").contains(e.target)) l.hidden = true; });
  });

  window.addEventListener("popstate", () => location.reload());  // pages swapped in place have no history of their own

  /* Set up what a freshly swapped-in part of the page needs. */
  function wire(root) {
    bindCards(root);
    countPicked();
    initDeck();
  }

  /* ---- deck view: tabs (Cards, Stats, Test, Info), card display modes, highlights, editing ---- */
  let deckListeners = null;  // page-wide listeners of the current deck page, dropped when an edit swaps it out
  initDeck();
  function initDeck() {
  const deck = $("#deckView");
  if (deck && !deck.dataset.ready) {
    deck.dataset.ready = "1";
    if (deckListeners) deckListeners.abort();
    deckListeners = new AbortController();
    const off = { signal: deckListeners.signal };

    /* The lock: unlocked, the deck can be edited right here (add cards, change counts, remove). */
    const lockKey = "deckEdit:" + deck.dataset.deck;
    const setLock = open => {
      deck.classList.toggle("editing", open);
      $$("[data-lock]", deck).forEach(b => {
        b.setAttribute("aria-pressed", String(open));
        b.title = open ? "Lock the deck (done editing)" : "Unlock to edit the deck here";
        b.setAttribute("aria-label", b.title);
      });
      store.set(lockKey, open ? "1" : "");
    };
    setLock(store.get(lockKey, "") === "1");
    $$("[data-lock]", deck).forEach(b => b.addEventListener("click", () => {
      const open = !deck.classList.contains("editing");
      smoothly(() => setLock(open));
      if (open) { setView("cards", true); const add = $(".dadd input[data-suggest]", deck); if (add && matchMedia("(hover: hover)").matches) add.focus({ preventScroll: true }); }
      toast(open ? "Unlocked: change the deck right here" : "Locked");
    }));

    /* Select mode: tap cards to tick them, then move, tag or remove them together. */
    const selBar = $(".selbar", deck);
    if (selBar) {
      const picked = () => $$(".dcw.picked", deck);
      const count = () => { $("[data-sel-n]", selBar).textContent = picked().length; };
      const setSelect = on => {
        deck.classList.toggle("selecting", on);
        selBar.hidden = !on;
        if (!on) picked().forEach(w => w.classList.remove("picked"));
        count();
      };
      $$("[data-select]", deck).forEach(b => b.addEventListener("click", () => { setSelect(!deck.classList.contains("selecting")); setView("cards", true); }));
      $("[data-sel-done]", selBar).addEventListener("click", () => setSelect(false));
      $("[data-sel-all]", selBar).addEventListener("click", () => {
        const shown = $$(".dcw", deck).filter(w => w.offsetParent !== null);
        const all = shown.every(w => w.classList.contains("picked"));
        shown.forEach(w => w.classList.toggle("picked", !all));
        count();
      });
      deck.addEventListener("click", e => {
        if (!deck.classList.contains("selecting")) return;
        const w = e.target.closest && e.target.closest(".dcw");
        if (!w || e.target.closest(".dc-edit")) return;
        e.preventDefault(); e.stopPropagation();
        w.classList.toggle("picked");
        count();
      }, true);
      const action = $("select[name=action]", selBar), tag = $("input[name=tag]", selBar);
      action.addEventListener("change", () => { tag.hidden = !["tag", "untag"].includes(action.value); if (!tag.hidden) tag.focus(); });
      selBar.addEventListener("submit", e => {
        $$("input[name=slot]", selBar).forEach(i => i.remove());
        const ids = picked().map(w => w.dataset.slot);
        if (!ids.length) { e.preventDefault(); e.stopImmediatePropagation(); toast("Tap some cards first"); return; }
        if (action.value === "remove" && !confirm(`Remove ${ids.length} card${ids.length === 1 ? "" : "s"} from the deck?`)) { e.preventDefault(); e.stopImmediatePropagation(); return; }
        ids.forEach(id => { const i = document.createElement("input"); i.type = "hidden"; i.name = "slot"; i.value = id; selBar.append(i); });
      });
    }

    const MODES = ["list", "grid", "compact", "stack"];
    const setMode = mode => {
      MODES.forEach(m => deck.classList.remove("deck-mode-" + m));
      deck.classList.add("deck-mode-" + mode);
      $$("[data-mode]", deck).forEach(b => b.setAttribute("aria-pressed", String(b.dataset.mode === mode)));
      store.set("deckMode", mode);
    };
    setMode(MODES.includes(store.get("deckMode", "list")) ? store.get("deckMode", "list") : "list");
    $$("[data-mode]", deck).forEach(b => b.addEventListener("click", () => smoothly(() => setMode(b.dataset.mode))));

    const TABS = ["cards", "stats", "test", "info"];
    const setView = (view, push) => {
      if (!TABS.includes(view)) view = "cards";
      $$("[data-pane]", deck).forEach(p => { p.hidden = p.dataset.pane !== view; });
      $$("[data-view]", deck).forEach(b => b.setAttribute("aria-selected", String(b.dataset.view === view)));
      if (push) history.replaceState(null, "", view === "cards" ? location.pathname + location.search : "#" + view);
      if (view === "test" && dealFirst) dealFirst();
    };
    $$("[data-view]", deck).forEach(b => b.addEventListener("click", () => smoothly(() => setView(b.dataset.view, true))));
    $$("[data-tab-link]", deck).forEach(a => a.addEventListener("click", e => {
      e.preventDefault();
      smoothly(() => setView(a.dataset.tabLink, true));
      $(".dtabs", deck).scrollIntoView({ block: "start", behavior: calm.matches ? "auto" : "smooth" });
    }));

    /* Draw odds: hypergeometric chance of seeing at least N of some cards by a turn. */
    const odds = $("[data-odds]", deck);
    if (odds) {
      const cards = JSON.parse($("#oddsData").textContent);
      const size = cards.reduce((a, c) => a + c.q, 0);
      const lf = [0];
      for (let i = 1; i <= 200; i++) lf[i] = lf[i - 1] + Math.log(i);
      const choose = (n, k) => (k < 0 || k > n) ? -Infinity : lf[n] - lf[k] - lf[n - k];
      const exactly = (N, K, n, k) => Math.exp(choose(K, k) + choose(N - K, n - k) - choose(N, n));
      const atLeast = (N, K, n, need) => { let p = 0; for (let k = need; k <= Math.min(n, K); k++) p += exactly(N, K, n, k); return Math.min(1, p); };
      const pct = p => p >= 0.995 && p < 1 ? ">99%" : p > 0 && p < 0.005 ? "<1%" : Math.round(p * 100) + "%";
      const get = k => $(`[data-o="${k}"]`, odds);
      const count = what => cards.filter(c => what === "land" ? c.l : what.startsWith("role:") ? c.r.includes(what.slice(5)) : c.n === what.slice(5)).reduce((a, c) => a + c.q, 0);
      const bars = (el, items, scale = 1) => { el.innerHTML = items.map(([label, p]) => `<div class="ob" title="${label}: ${pct(p)}"><i style="height:${Math.max(2, Math.round(p / scale * 56))}px"></i><em>${pct(p)}</em><span>${label}</span></div>`).join(""); };
      const run = () => {
        const need = Math.max(1, +get("need").value || 1), turn = Math.max(1, +get("turn").value || 1), onDraw = get("draw").value === "1";
        const K = count(get("what").value), seen = n => Math.min(size, 7 + n - 1 + (onDraw ? 1 : 0));
        $("[data-o-out]", odds).textContent = pct(atLeast(size, K, seen(turn), need));
        $("[data-o-detail]", odds).textContent = `${K} of ${size} cards · ${seen(turn)} seen by turn ${turn}`;
        bars($("[data-o-turns]", odds), Array.from({ length: 10 }, (_, i) => [`T${i + 1}`, atLeast(size, K, seen(i + 1), need)]));
      };
      const lands = count("land");
      const hand = Array.from({ length: 8 }, (_, k) => [String(k), exactly(size, lands, 7, k)]);
      bars($("[data-o-hand]", odds), hand, Math.max(...hand.map(h => h[1])) || 1);
      odds.addEventListener("input", run);
      odds.addEventListener("change", run);
      run();
    }

    /* Find box and filters: a card shows when it matches the box and every filter set. */
    const find = $("#deckFind"), filters = $(".dfilters", deck), fToggle = $("[data-filters-toggle]", deck);
    const num = v => (v === "" || v == null ? null : +v);
    const applyFilters = () => {
      const q = find ? find.value.trim().toLowerCase() : "";
      const f = filters ? new FormData(filters) : new FormData();
      const get = k => (f.get(k) || "").toString().trim().toLowerCase();
      const colors = f.getAll("color");
      const want = {
        type: get("type"), text: get("text"), rarity: get("rarity"), set: get("set"), artist: get("artist"),
        tag: (f.get("tag") || "").toString(), own: get("own"),
        mvmin: num(get("mvmin")), mvmax: num(get("mvmax")), pmin: num(get("pmin")), pmax: num(get("pmax")),
      };
      const active = Object.values(want).filter(v => v !== "" && v !== null).length + (colors.length ? 1 : 0);
      const ok = el => {
        const d = el.dataset;
        if (q && !d.find.includes(q)) return false;
        if (want.type && !(d.tl || "").includes(want.type)) return false;
        if (want.text && !(d.text || "").includes(want.text)) return false;
        if (want.rarity && d.r !== want.rarity) return false;
        if (want.set && (d.set || "") !== want.set) return false;
        if (want.artist && !(d.artist || "").includes(want.artist)) return false;
        if (want.tag && !(d.tg || "").split("|").includes(want.tag)) return false;
        if (want.own && !el.classList.contains("st-" + want.own)) return false;
        const mv = +d.mvn || 0, price = d.price === undefined ? null : +d.price;
        if (want.mvmin !== null && mv < want.mvmin) return false;
        if (want.mvmax !== null && mv > want.mvmax) return false;
        if (want.pmin !== null && (price === null || price < want.pmin)) return false;
        if (want.pmax !== null && (price === null || price > want.pmax)) return false;
        if (colors.length) {
          const cc = d.cc || "";
          if (!colors.some(c => c === "C" ? !cc && d.mv !== "land" : cc.includes(c))) return false;
        }
        return true;
      };
      let shown = 0;
      $$("[data-card]", deck).forEach(el => { const on = ok(el); el.classList.toggle("findoff", !on); if (on) shown += +el.dataset.q || 1; });
      $$(".dgroup", deck).forEach(g => g.classList.toggle("findoff", !$$("[data-card]:not(.findoff)", g).length));
      if (fToggle) {
        const b = $("[data-fcount]", fToggle);
        b.hidden = !active; b.textContent = active;
        fToggle.classList.toggle("on", !!active);
      }
      if (filters) $("[data-fsummary]", filters).textContent = active || q ? `${shown} card${shown === 1 ? "" : "s"} match` : "";
    };
    if (find) find.addEventListener("input", applyFilters);
    if (filters) {
      filters.addEventListener("input", applyFilters);
      filters.addEventListener("change", applyFilters);
      filters.addEventListener("reset", () => setTimeout(applyFilters));
    }
    if (fToggle) fToggle.addEventListener("click", () => {
      const open = filters.hidden;
      filters.hidden = !open;
      fToggle.setAttribute("aria-expanded", String(open));
      if (open) { const first = $("select, input", filters); if (first && matchMedia("(hover: hover)").matches) first.focus({ preventScroll: true }); }
    });


    /* Sample hand: shuffle the main deck (no commander, no sideboard), draw 7, London mulligan, draw. */
    const handOut = $("[data-hand-out]", deck), handInfo = $("[data-hand-info]", deck);
    let dealFirst = null;
    if (handOut) {
      const pool = JSON.parse($("#handData").textContent).flatMap(c => Array.from({ length: c.q }, () => c));
      let library = [], hand = [], mulligans = 0;
      const shuffle = a => { for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };
      const tile = c => {
        const a = document.createElement("a");
        a.className = "pcard"; a.href = c.panel.replace(/panel\/$/, ""); a.dataset.panel = c.panel; a.setAttribute("aria-label", c.n);
        const box = document.createElement("span"); box.className = "pimg";
        if (c.img) { const img = document.createElement("img"); img.src = c.img; img.alt = ""; img.width = 244; img.height = 340; box.append(img); }
        else { const t = document.createElement("span"); t.textContent = c.n; box.append(t); }
        a.append(box);
        return a;
      };
      const render = () => {
        handOut.replaceChildren(...hand.map(tile));
        bindCards(handOut);
        const lands = hand.filter(c => c.l).length;
        handInfo.textContent = `${hand.length} in hand · ${lands} land${lands === 1 ? "" : "s"} · ${library.length} left in library` +
          (mulligans ? ` · mulligan ${mulligans}: put ${mulligans} on the bottom` : "");
      };
      const deal = () => { library = shuffle(pool.slice()); hand = library.splice(0, 7); render(); };
      dealFirst = () => { if (!hand.length && pool.length) deal(); };
      $$("[data-hand]", deck).forEach(b => b.addEventListener("click", () => {
        if (b.dataset.hand === "new") { mulligans = 0; deal(); }
        else if (b.dataset.hand === "mulligan") { mulligans = Math.min(mulligans + 1, 6); deal(); }
        else if (library.length) { hand.push(library.shift()); render(); }
      }));
    }

    /* Subtypes: pick which card type's subtypes to list. */
    $$("[data-subtypes] select", deck).forEach(sel => sel.addEventListener("change", () => {
      $$("[data-subtype]", sel.closest("[data-subtypes]")).forEach(d => { d.hidden = d.dataset.subtype !== sel.value; });
    }));

    /* Highlights: a chart bar, color, job, type or rules line lights up its cards. Hover previews,
       a click keeps it lit; from the Stats or Info tab a click jumps to the cards. */
    let pinned = null;
    const matches = (el, hl) => {
      const k = hl.split(":")[0], v = hl.slice(k.length + 1);
      if (k === "tag") return (el.dataset.tg || "").split("|").includes(v);
      if (k === "mv") return el.dataset.mv === v;
      if (k === "c") return v === "M" ? (el.dataset.cc || "").length > 1 : v === "C" ? el.dataset.mv !== "land" && !(el.dataset.cc || "") : (el.dataset.c || "").includes(v);
      if (k === "t") return el.dataset.t === v;
      if (k === "role") return (el.dataset.roles || "").split(" ").includes(v);
      if (k === "p") return (el.dataset.p || "").split(" ").includes(v);
      if (k === "gc") return !!el.dataset.gc;
      return el.dataset.r === v;
    };
    const cardsPane = $('[data-pane="cards"]', deck);
    const show = hl => {
      deck.classList.toggle("hlon", !!hl);
      $$("[data-hl]", deck).forEach(e => {
        e.classList.toggle("hlsrc", e.dataset.hl === hl);
        e.classList.toggle("hlpin", e.dataset.hl === pinned);
        e.setAttribute("aria-pressed", String(e.dataset.hl === pinned));
      });
      $$("[data-card]", deck).forEach(el => el.classList.toggle("hl", !!hl && matches(el, hl)));
      $$(".dgroup", deck).forEach(g => g.classList.toggle("hlnone", !!hl && !$$("[data-card].hl", g).length));
      deck.classList.toggle("hlpinned", !!pinned && hl === pinned);
      if (hlBar) {
        hlBar.hidden = !(pinned && hl === pinned);
        const src = $$("[data-hl]", deck).find(e => e.dataset.hl === pinned);
        const n = $$("[data-card].hl", deck).reduce((a, el) => a + (+el.dataset.q || 1), 0);
        if (pinned && src) $("[data-hl-label]", hlBar).textContent = labelOf(src) + " · " + n + " card" + (n === 1 ? "" : "s");
      }
    };
    const hlBar = $(".hlbar", deck);
    const COLOR_WORDS = { W: "White", U: "Blue", B: "Black", R: "Red", G: "Green", M: "Multicolor", C: "Colorless" };
    const labelOf = el => {
      const k = el.dataset.hl.split(":")[0], v = el.dataset.hl.slice(k.length + 1);
      if (k === "tag") return "Tagged “" + v + "”";
      if (k === "mv") return v === "land" ? "Lands" : "Mana value " + (v === "7" ? "7+" : v);
      if (k === "c") return COLOR_WORDS[v] + " cards";
      if (k === "gc") return "Game Changers";
      const head = el.querySelector("b") && k === "p" ? el.querySelector("b") : el.querySelector("span") || el;
      const text = [...head.childNodes].filter(n => n.nodeType === 3 || !n.classList.contains("jfind")).map(n => n.textContent).join("");
      return text.trim().slice(0, 60) || v;
    };
    if (hlBar) $("[data-hl-clear]", hlBar).addEventListener("click", () => { pinned = null; show(null); });
    const toggle = (hl, el) => {
      const away = cardsPane && !cardsPane.contains(el);
      pinned = away ? hl : pinned === hl ? null : hl;
      if (away) {
        setView("cards", true);
        show(pinned);
        const target = $("[data-card].hl", deck);
        if (target) target.scrollIntoView({ block: "center", behavior: calm.matches ? "auto" : "smooth" });
        return;
      }
      show(pinned);
    };
    $$("[data-hl]", deck).forEach(el => {
      if (!el.matches("a, button")) { el.tabIndex = 0; el.setAttribute("role", "button"); }
      const inCards = cardsPane && cardsPane.contains(el);
      if (inCards) {
        el.addEventListener("mouseenter", () => show(el.dataset.hl));
        el.addEventListener("focus", () => show(el.dataset.hl));
        el.addEventListener("mouseleave", () => show(pinned));
        el.addEventListener("blur", () => show(pinned));
      }
      el.addEventListener("click", e => { if (e.target.closest(".jfind")) return; e.preventDefault(); toggle(el.dataset.hl, el); });
      el.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(el.dataset.hl, el); } });
    });
    document.addEventListener("keydown", e => { if (e.key === "Escape" && pinned && (!modal || modal.hidden)) { pinned = null; show(null); } }, off);
    const pie = $(".pie[data-arcs]", deck);
    if (pie && pie.dataset.arcs) {
      const arcs = pie.dataset.arcs.split(",").map(x => { const [k, a, b] = x.split(":"); return { k, a: +a, b: +b }; });
      const at = e => {
        const r = pie.getBoundingClientRect(), dx = e.clientX - r.left - r.width / 2, dy = e.clientY - r.top - r.height / 2;
        const deg = (Math.atan2(dx, -dy) * 180 / Math.PI + 360) % 360, hit = arcs.find(o => deg >= o.a && deg < o.b);
        return hit ? "c:" + hit.k : null;
      };
      pie.style.cursor = "pointer";
      pie.addEventListener("mousemove", e => show(at(e) || pinned));
      pie.addEventListener("mouseleave", () => show(pinned));
      pie.addEventListener("click", e => { const hl = at(e); if (hl) toggle(hl, pie); });
    }

    setView(location.hash.slice(1));
    addEventListener("hashchange", () => setView(location.hash.slice(1)), off);
  }
  }
})();

// Ask AI: a suggested question fills the box.
document.addEventListener("click", e => {
  const chip = e.target.closest("[data-fill]");
  if (!chip) return;
  const box = chip.closest("form").querySelector("textarea");
  box.value = chip.dataset.fill;
  box.focus();
});

// Line charts: a crosshair snaps to the nearest point and a tooltip shows its date and value.
document.querySelectorAll("[data-linechart]").forEach(fig => {
  const plot = fig.querySelector(".plot"), svg = plot.querySelector("svg");
  const data = JSON.parse(fig.querySelector("script[type='application/json']").textContent);
  const cross = svg.querySelector(".cross"), dot = plot.querySelector(".dot.hover"), tip = plot.querySelector(".charttip");
  const width = svg.viewBox.baseVal.width;
  const hide = () => { cross.hidden = dot.hidden = tip.hidden = true; };
  plot.addEventListener("pointermove", e => {
    const box = svg.getBoundingClientRect();
    const x = (e.clientX - box.left) / box.width * width;
    let best = data[0];
    for (const p of data) if (Math.abs(p.x - x) < Math.abs(best.x - x)) best = p;
    cross.setAttribute("x1", best.x); cross.setAttribute("x2", best.x);
    dot.style.left = best.left + "%"; dot.style.top = best.top + "%";
    cross.hidden = dot.hidden = tip.hidden = false;
    tip.replaceChildren();
    for (const [tag, text] of [["span", best.date], ["b", best.value], ...(best.cards != null ? [["span", best.cards + " cards"]] : [])]) {
      const el = document.createElement(tag); el.textContent = text; tip.append(el);
    }
    const px = best.left / 100 * box.width + (box.left - plot.getBoundingClientRect().left);
    tip.style.left = (px + tip.offsetWidth + 16 > plot.clientWidth ? px - tip.offsetWidth - 12 : px + 12) + "px";
    tip.style.top = Math.max(0, best.top / 100 * box.height - 20) + "px";
  });
  plot.addEventListener("pointerleave", hide);
});
