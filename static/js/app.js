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
  const TILT = ".pimg, .cardgrid li > a, .mimg .tilt, .deckcard, .binder, .cmdopt";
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
    if (!peek || !url) return;
    const tok = ++token;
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
  async function openCard(url) {
    if (!modal) return false;
    const slot = $(".mslot", modal);
    slot.innerHTML = '<p class="status"><span class="spinner"></span> Loading…</p>';
    modal.hidden = false;
    document.body.style.overflow = "hidden";
    try {
      slot.innerHTML = await getPanel(url);
    } catch (e) {
      slot.innerHTML = '<p class="errbox">Could not load this card. <a href="' + url.replace(/panel\/$/, "") + '">Open its page</a>.</p>';
    }
    $(".mbox", modal).focus?.();
    return true;
  }
  function closeCard() { if (modal && !modal.hidden) { modal.hidden = true; document.body.style.overflow = ""; } }
  if (modal) {
    modal.addEventListener("click", e => { if (e.target === modal || e.target.closest("[data-modal-close]")) closeCard(); });
  }
  document.addEventListener("keydown", e => { if (e.key === "Escape") closeCard(); });

  function bindCards(root) {
    $$("[data-panel]", root).forEach(el => {
      el.addEventListener("click", e => {
        if (e.ctrlKey || e.metaKey || e.shiftKey || e.button === 1) return;  // new tab: follow the link
        e.preventDefault(); hidePeek(true); openCard(el.dataset.panel);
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

  /* ---- filter boxes over a list (e.g. a card's printings) ---- */
  document.addEventListener("input", e => {
    const input = e.target;
    if (!input.matches || !input.matches("input[data-filter]")) return;
    const q = input.value.trim().toLowerCase();
    $$(input.dataset.filter).forEach(el => el.classList.toggle("findoff", !!q && !(el.dataset.find || "").includes(q)));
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
  }

  /* ---- deck view ---- */
  const deck = $("#deckView");
  if (deck) {
    const setMode = mode => {
      deck.classList.remove("deck-mode-list", "deck-mode-each", "deck-mode-stack");
      deck.classList.add("deck-mode-" + mode);
      $$("[data-mode]", deck).forEach(b => b.setAttribute("aria-pressed", String(b.dataset.mode === mode)));
      store.set("cardMode", mode);
    };
    setMode(["list", "each", "stack"].includes(store.get("cardMode", "list")) ? store.get("cardMode", "list") : "list");
    $$("[data-mode]", deck).forEach(b => b.addEventListener("click", () => smoothly(() => setMode(b.dataset.mode))));

    const setView = view => {
      $$("[data-pane]", deck).forEach(p => { p.hidden = p.dataset.pane !== view; });
      $$("[data-view]", deck).forEach(b => b.setAttribute("aria-pressed", String(b.dataset.view === view)));
      $$("[data-cards-only]", deck).forEach(el => { el.hidden = view !== "cards"; });
    };
    $$("[data-view]", deck).forEach(b => b.addEventListener("click", () => smoothly(() => setView(b.dataset.view))));
    setView("cards");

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

    const find = $("#deckFind");
    if (find) find.addEventListener("input", () => {
      const q = find.value.trim().toLowerCase();
      $$("[data-find]", deck).forEach(el => el.classList.toggle("findoff", !!q && !el.dataset.find.includes(q)));
    });

    $$("[data-copy]", deck).forEach(b => b.addEventListener("click", () => {
      const src = $(b.dataset.copy);
      navigator.clipboard.writeText(src.textContent).then(() => toast("Deck list copied"), () => toast("Couldn't copy: select the text instead"));
    }));

    /* Sample hand: shuffle the main deck (no commander, no sideboard), draw 7, London mulligan, draw. */
    const handOut = $("[data-hand-out]", deck), handInfo = $("[data-hand-info]", deck);
    if (handOut) {
      const pool = $$(".pgroups.each .pgroup", deck)
        .filter(g => !["Commander", "Sideboard"].includes(g.dataset.group))
        .flatMap(g => $$(".pcard", g));
      let library = [], hand = [], mulligans = 0;
      const shuffle = a => { for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };
      const render = () => {
        handOut.innerHTML = "";
        hand.forEach(t => {
          const c = t.cloneNode(true);
          c.classList.remove("hl", "findoff");
          $$("img", c).forEach(i => i.removeAttribute("loading"));
          handOut.appendChild(c);
        });
        bindCards(handOut);
        const lands = hand.filter(t => t.dataset.mv === "land").length;
        handInfo.textContent = `${hand.length} in hand · ${lands} land${lands === 1 ? "" : "s"} · ${library.length} left in library` +
          (mulligans ? ` · mulligan ${mulligans}: put ${mulligans} on the bottom` : "");
      };
      const deal = () => { library = shuffle(pool.slice()); hand = library.splice(0, 7); render(); };
      $$("[data-hand]", deck).forEach(b => b.addEventListener("click", () => {
        if (b.dataset.hand === "new") { mulligans = 0; deal(); }
        else if (b.dataset.hand === "mulligan") { mulligans = Math.min(mulligans + 1, 6); deal(); }
        else if (library.length) { hand.push(library.shift()); render(); }
      }));
      $$('[data-view="hand"]', deck).forEach(b => b.addEventListener("click", () => { if (!hand.length && pool.length) deal(); }));
    }

    /* Highlight from the charts: hovering a curve bar, a color or a rarity lights up its cards; a click keeps it lit. */
    let pinned = null;
    const matches = (el, hl) => {
      const [k, v] = hl.split(":");
      if (k === "mv") return el.dataset.mv === v;
      if (k === "c") return (el.dataset.c || "").includes(v);
      if (k === "t") return el.dataset.t === v;
      if (k === "role") return (el.dataset.roles || "").split(" ").includes(v);
      if (k === "p") return (el.dataset.p || "").split(" ").includes(v);
      if (k === "gc") return !!el.dataset.gc;
      return el.dataset.r === v;
    };
    const show = hl => {
      deck.classList.toggle("hlon", !!hl);
      $$("[data-hl]", deck).forEach(e => {
        e.classList.toggle("hlsrc", e.dataset.hl === hl);
        e.classList.toggle("hlpin", e.dataset.hl === pinned);
        e.setAttribute("aria-pressed", String(e.dataset.hl === pinned));
      });
      $$("[data-card]", deck).forEach(el => el.classList.toggle("hl", !!hl && matches(el, hl)));
    };
    const toggle = hl => { pinned = pinned === hl ? null : hl; show(pinned); };
    $$("[data-hl]", deck).forEach(el => {
      el.tabIndex = 0; el.setAttribute("role", "button");
      el.addEventListener("mouseenter", () => show(el.dataset.hl));
      el.addEventListener("focus", () => show(el.dataset.hl));
      el.addEventListener("mouseleave", () => show(pinned));
      el.addEventListener("blur", () => show(pinned));
      el.addEventListener("click", () => toggle(el.dataset.hl));
      el.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(el.dataset.hl); } });
    });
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
      pie.addEventListener("click", e => { const hl = at(e); if (hl) toggle(hl); });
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
  const data = JSON.parse(document.getElementById("chartdata").textContent);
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
    for (const [tag, text] of [["span", best.date], ["b", best.value], ["span", best.cards + " cards"]]) {
      const el = document.createElement(tag); el.textContent = text; tip.append(el);
    }
    const px = best.left / 100 * box.width + (box.left - plot.getBoundingClientRect().left);
    tip.style.left = (px + tip.offsetWidth + 16 > plot.clientWidth ? px - tip.offsetWidth - 12 : px + 12) + "px";
    tip.style.top = Math.max(0, best.top / 100 * box.height - 20) + "px";
  });
  plot.addEventListener("pointerleave", hide);
});
