/* Playtester: a solo "goldfish" game with a deck, all in the browser. */
(() => {
  const table = document.getElementById("playTable");
  if (!table) return;
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const pool = JSON.parse($("#playCards").textContent);
  const tokens = JSON.parse($("#playTokens").textContent);
  const startLife = +table.dataset.life || 20;
  const ZONES = ["library", "hand", "battlefield", "lands", "graveyard", "exile", "command"];
  const NAMES = { library: "Library", hand: "Hand", battlefield: "Battlefield", lands: "Lands", graveyard: "Graveyard", exile: "Exile", command: "Command zone" };
  let z = {}, turn = 1, life = startLife, uid = 0, mulligans = 0;

  const shuffle = a => { for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };
  const make = c => ({ ...c, id: ++uid, tapped: false, counters: 0 });
  const note = text => { $("[data-note]", table).textContent = text || ""; };

  function newGame(keepMulligans) {
    z = Object.fromEntries(ZONES.map(k => [k, []]));
    for (const c of pool) for (let i = 0; i < c.q; i++) (c.cmd ? z.command : z.library).push(make(c));
    shuffle(z.library);
    z.hand = z.library.splice(0, 7);
    if (!keepMulligans) { mulligans = 0; turn = 1; life = startLife; }
    note(mulligans ? `Mulligan ${mulligans}: put ${mulligans} card${mulligans === 1 ? "" : "s"} from your hand on the bottom.` : "");
    render();
  }

  const where = card => ZONES.find(k => z[k].includes(card));
  function move(card, to, bottom) {
    const from = where(card);
    if (!from) return;
    z[from].splice(z[from].indexOf(card), 1);
    if (card.token && !["battlefield", "lands"].includes(to)) { render(); return; }  // tokens stop existing
    card.tapped = false;
    if (!["battlefield", "lands"].includes(to)) card.counters = 0;
    if (to === "battlefield" && card.l) to = "lands";
    if (to === "library") bottom ? z.library.push(card) : z.library.unshift(card);
    else z[to].push(card);
    render();
  }
  function draw(n = 1) {
    for (let i = 0; i < n; i++) {
      if (!z.library.length) { note("Your library is empty."); break; }
      z.hand.push(z.library.shift());
    }
    render();
  }

  function cardEl(card, zone) {
    const el = document.createElement("button");
    el.type = "button";
    el.className = "pc" + (card.tapped ? " tapped" : "") + (card.token ? " token" : "");
    el.title = card.n;
    el.setAttribute("aria-label", card.n + (card.tapped ? ", tapped" : "") + (card.counters ? `, ${card.counters} counters` : ""));
    if (card.img) { const img = document.createElement("img"); img.src = card.img; img.alt = ""; img.loading = "lazy"; el.append(img); }
    else { const s = document.createElement("span"); s.className = "pcname"; s.textContent = card.n; el.append(s); }
    if (card.counters) { const b = document.createElement("b"); b.className = "pcount"; b.textContent = (card.counters > 0 ? "+" : "") + card.counters; el.append(b); }
    el.addEventListener("click", e => openMenu(card, zone, el, e));
    if (zone === "battlefield" || zone === "lands") el.addEventListener("dblclick", () => { card.tapped = !card.tapped; closeMenu(); render(); });
    return el;
  }

  function render() {
    for (const k of ["hand", "battlefield", "lands", "command"]) {
      const box = $(`[data-zone="${k}"]`, table);
      box.replaceChildren(...z[k].map(c => cardEl(c, k)));
      if (k === "battlefield" && !z.battlefield.length) box.innerHTML = '<p class="pempty">Tap a card in your hand to play it.</p>';
    }
    $('[data-zone-box="command"]', table).hidden = !pool.some(c => c.cmd);
    const set = (k, v) => $$(`[data-count="${k}"]`, table).forEach(b => { b.textContent = v; });
    set("library", z.library.length); set("library2", z.library.length); set("graveyard", z.graveyard.length);
    set("exile", z.exile.length); set("hand", z.hand.length); set("lands", z.lands.length);
    $("[data-turn]", table).textContent = turn;
    $("[data-life]", table).textContent = life;
    if (dialog.open) showPile(dialog.dataset.pile);
  }

  /* The card menu: what you can do with a card where it is. */
  const menu = $(".pmenu", table);
  function closeMenu() { menu.hidden = true; }
  function openMenu(card, zone, el, e) {
    e.stopPropagation();
    const acts = [];
    const add = (label, fn) => acts.push([label, fn]);
    if (zone === "hand") {
      const spell = /\b(Instant|Sorcery)\b/.test((card.t || "").split(" // ")[0]);
      add(card.l ? "Play land" : "Cast", () => move(card, spell ? "graveyard" : "battlefield"));
      add("Discard", () => move(card, "graveyard"));
      add("Exile", () => move(card, "exile"));
      add("Put on top of library", () => move(card, "library"));
      add("Put on the bottom", () => move(card, "library", true));
    } else if (zone === "battlefield" || zone === "lands") {
      add(card.tapped ? "Untap" : "Tap", () => { card.tapped = !card.tapped; render(); });
      add("Add a +1/+1 counter", () => { card.counters++; render(); });
      if (card.counters) add("Remove a counter", () => { card.counters--; render(); });
      if (!card.token) add("Return to hand", () => move(card, "hand"));
      add(card.token ? "Remove token" : "To graveyard", () => move(card, card.cmd ? "command" : "graveyard"));
      add("Exile", () => move(card, card.cmd ? "command" : "exile"));
      if (!card.token) add("Put on top of library", () => move(card, "library"));
      if (!card.token) add("Make a copy (token)", () => { z.battlefield.push({ ...make(card), token: true, cmd: false }); render(); });
    } else if (zone === "command") {
      add("Cast", () => { card.casts = (card.casts || 0) + 1; move(card, "battlefield"); if (card.casts > 1) note(`Commander tax: ${card.n} cost ${2 * (card.casts - 1)} more to cast this time.`); });
    } else {
      add("Return to hand", () => move(card, "hand"));
      add("Put onto the battlefield", () => move(card, "battlefield"));
      add("Put on top of library", () => move(card, "library"));
      if (zone !== "exile") add("Exile", () => move(card, "exile"));
      if (zone !== "graveyard") add("To graveyard", () => move(card, "graveyard"));
    }
    if (card.panel) add("Card details", () => window.mtgOpenCard && window.mtgOpenCard(card.panel));
    const head = document.createElement("p");
    head.textContent = card.n;
    menu.replaceChildren(head, ...acts.map(([label, fn]) => {
      const b = document.createElement("button");
      b.type = "button"; b.setAttribute("role", "menuitem"); b.textContent = label;
      b.addEventListener("click", ev => { ev.stopPropagation(); closeMenu(); fn(); });
      return b;
    }));
    menu.hidden = false;
    const r = el.getBoundingClientRect(), t = table.getBoundingClientRect();
    const w = menu.offsetWidth, h = menu.offsetHeight;
    let left = r.left - t.left + r.width / 2 - w / 2, top = r.top - t.top - h - 6;
    if (top + t.top < 8) top = r.bottom - t.top + 6;
    left = Math.max(4, Math.min(left, t.width - w - 4));
    menu.style.left = left + "px"; menu.style.top = top + "px";
    $("button", menu).focus({ preventScroll: true });
  }
  document.addEventListener("click", e => { if (!menu.hidden && !menu.contains(e.target)) closeMenu(); });
  document.addEventListener("keydown", e => {
    if (e.key === "Escape") { closeMenu(); return; }
    if (e.target.closest("input, select, textarea") || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "d" || e.key === "D") draw();
    else if (e.key === "n" || e.key === "N") nextTurn();
    else if (e.key === "u" || e.key === "U") untapAll();
  });

  /* Library, graveyard and exile: open them to see and move their cards. */
  const dialog = $(".ppiles", table);
  function showPile(k) {
    dialog.dataset.pile = k;
    const list = k === "library" ? z.library : z[k];
    $("[data-pile-title]", dialog).textContent = `${NAMES[k]} · ${list.length}` + (k === "library" ? " (top first)" : "");
    const box = $("[data-pile-list]", dialog);
    box.replaceChildren(...list.map(c => cardEl(c, k)));
    if (!list.length) box.innerHTML = '<p class="pempty">Nothing here.</p>';
  }
  $$("[data-pile]", table).forEach(b => b.addEventListener("click", () => {
    if (b.dataset.pile === "library" && !confirm("Look through your library? (Shuffle it after.)")) return;
    showPile(b.dataset.pile);
    dialog.showModal();
  }));
  dialog.addEventListener("click", e => { if (e.target === dialog) dialog.close(); });

  const untapAll = () => { [...z.battlefield, ...z.lands].forEach(c => { c.tapped = false; }); render(); };
  const nextTurn = () => { turn++; [...z.battlefield, ...z.lands].forEach(c => { c.tapped = false; }); note(""); draw(); };
  $$("[data-act]", table).forEach(b => b.addEventListener("click", () => {
    const a = b.dataset.act;
    if (a === "next") nextTurn();
    else if (a === "draw") draw();
    else if (a === "untap") untapAll();
    else if (a === "shuffle") { shuffle(z.library); note("Library shuffled."); render(); }
    else if (a === "mulligan") { mulligans = Math.min(mulligans + 1, 6); newGame(true); }
    else if (a === "new") newGame();
  }));
  $$("[data-life-step]", table).forEach(b => b.addEventListener("click", () => { life += +b.dataset.lifeStep; render(); }));
  const tokenPick = $("[data-token]", table);
  if (tokenPick) tokenPick.addEventListener("change", () => {
    const t = tokens[+tokenPick.value];
    if (t) { z.battlefield.push({ ...make({ n: t.n, img: t.img, l: false, t: t.t }), token: true }); render(); }
    tokenPick.value = "";
  });

  newGame();
})();
