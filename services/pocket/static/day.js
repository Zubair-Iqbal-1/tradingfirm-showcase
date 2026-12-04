// PocketTrading — the day page (mail 021 items 1, 2 and 5): today's feed, refreshed each minute while the page is open,
// and earlier days by the arrows. Every address is relative (this link's own /k/<token>/ path, R5); every word from the
// feed is put in with textContent, never as markup. Times are the phone's own, with the distance to that day's open (R7).
// When the phone cannot reach the app, the worker answers with the last saved copy of the day and this page says
// "Offline — last update HH:MM" above it, never as if it were fresh.
"use strict";

(function () {
  const $ = (id) => document.getElementById(id);
  const sectionsEl = $("sections");
  const updatedEl = $("updated");
  const banner = $("banner");
  const prevBtn = $("prev");
  const nextBtn = $("next");
  const dayDate = $("day-date");
  const dayLabel = $("day-label");
  const REFRESH_MS = 60000;
  const STALE_MS = 3 * 60000;              // today's copy older than this, while its day is live: "· N min ago", amber
  const AMBER_STATES = ["Crash", "Falling now", "Choppy"];
  const BLUE_STATES = ["Recovering"];
  const TIME = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false });
  const DAY = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric",
                                                 timeZone: "UTC" });
  const SHORT = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short" });
  let shown = null;                        // the day shown (YYYY-MM-DD); null = today, refreshed each minute
  let drawn = null;                        // the feed on screen
  let busy = false;

  // ── words and times ───────────────────────────────────────────────────────────────────────────────────────────────
  function hhmm(iso) {
    const d = new Date(iso);
    return isNaN(d.getTime()) ? "" : TIME.format(d);
  }

  function distance(iso, openIso) {
    // both times cut to the minute first, so the distance matches the clock shown beside it (mail 027 item 1):
  // a scan at 14:33:40 on a 15:30 open reads "14:33 · 57 min before open", never 56
  const minutes = Math.floor(Date.parse(iso) / 60000) - Math.floor(Date.parse(openIso) / 60000);
    if (!isFinite(minutes)) return "";
    if (minutes === 0) return "at the open";
    const a = Math.abs(minutes);
    const text = a < 60 ? a + " min" : Math.floor(a / 60) + " h " + String(a % 60).padStart(2, "0") + " min";
    return text + (minutes > 0 ? " after open" : " before open");
  }

  function when(iso, openIso) {
    const d = distance(iso, openIso);
    return hhmm(iso) + (d ? " · " + d : "");
  }

  // A time on another calendar day than the shown day's open (the state carried over the night, a night change) gets
  // its date and no distance: "Mon 23 Nov, 21:38".
  function stamp(iso, openIso) {
    const at = new Date(iso);
    if (at.toDateString() === new Date(openIso).toDateString()) return when(iso, openIso);
    return dateWords(SHORT, at) + ", " + hhmm(iso);
  }

  const STATES = ["Crash", "Falling now", "Recovering", "Choppy", "Normal", "Calm"];
  function stateWords(state) { return STATES.includes(state) ? state : "Market state: " + state; }

  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

  // The board's "Thu 3 Dec 2026" (Intl writes "Thu, 3 Dec 2026"): the parts, joined with spaces.
  function dateWords(format, d) {
    return format.formatToParts(d).filter((p) => p.type !== "literal").map((p) => p.value).join(" ");
  }

  const LABELS = { today: "Today", yesterday: "Yesterday", last_trading_day: "Last trading day",
                   last_session: "Last session" };

  function label(feed) {
    if (feed.label === "ago") return plural(feed.agoSessions, "trading day ago", "trading days ago");
    return LABELS[feed.label] || "";
  }

  function tone(state) {
    return AMBER_STATES.includes(state) ? "amber" : BLUE_STATES.includes(state) ? "blue" : "";
  }

  // ── building blocks ───────────────────────────────────────────────────────────────────────────────────────────────
  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function add(parent, ...children) {
    for (const child of children) if (child) parent.appendChild(child);
    return parent;
  }

  const SVG = "http://www.w3.org/2000/svg";
  function icon(paths) {
    const svg = document.createElementNS(SVG, "svg");
    for (const [k, v] of [["aria-hidden", "true"], ["width", "20"], ["height", "20"], ["viewBox", "0 0 24 24"],
                          ["fill", "none"], ["stroke", "currentColor"], ["stroke-width", "2"],
                          ["stroke-linecap", "round"], ["stroke-linejoin", "round"]]) svg.setAttribute(k, v);
    for (const d of paths) {
      const p = document.createElementNS(SVG, "path");
      p.setAttribute("d", d);
      svg.appendChild(p);
    }
    return svg;
  }

  // A section that could not be read: its words with the time of its last good read, amber (§2.4).
  function unreadable(name, s) {
    if (!s.unreadable) return null;
    const words = name + " not readable" + (s.readAt ? " since " + hhmm(s.readAt) : "");
    return el("p", "words amber", words);
  }

  // ── the sections ──────────────────────────────────────────────────────────────────────────────────────────────────
  function briefBox(feed) {
    const b = feed.brief;
    const stale = unreadable("Brief", b);
    if (b.status !== "ok") {
      const box = add(el("div", "card"), el("div", "kicker", "MARKET BRIEF"),
                      el("div", "words" + (b.amber ? " amber" : ""), b.words));
      return [stale, box];
    }
    const button = el("button", "card brief");
    button.type = "button";
    button.setAttribute("aria-expanded", "false");
    const main = add(el("div", "brief-main"), el("div", "kicker", "MARKET BRIEF · " + hhmm(b.at)),
                     el("div", "brief-line", b.line));
    const chevron = icon(["M9 6l6 6-6 6"]);
    chevron.setAttribute("class", "chevron grey");
    add(button, main, chevron);
    const more = el("div", "brief-more");
    more.hidden = true;
    if (b.direction) {
      add(more, el("div", "", "Direction: " + b.direction + (b.directionAt ? " · " + hhmm(b.directionAt) : "")));
      if (b.directionWhy) add(more, el("div", "grey", b.directionWhy));
    }
    if (b.text) add(more, el("div", "", b.text));
    if (b.note) add(more, el("div", "grey", b.note));
    main.appendChild(more);
    button.addEventListener("click", () => {                       // click only (P5): nothing opens on hover
      more.hidden = !more.hidden;
      button.setAttribute("aria-expanded", more.hidden ? "false" : "true");
    });
    return [stale, button];
  }

  function marketBox(feed) {
    const m = feed.market;
    const box = el("div", "card card-roomy");
    const today = feed.label === "today";
    const head = add(el("div", "row-between"), el("div", "kicker", "MARKET STATE"));
    if (m.status === "ok") {
      head.appendChild(el("div", "grey small", m.alerts ? plural(m.alerts, "alert", "alerts") + (today ? " today" : "")
        : (today ? "No alerts today" : "No alerts")));
    }
    add(box, head, unreadable("Market state", m));
    if (m.words) box.appendChild(el("div", "words" + (m.amber ? " amber" : ""), m.words));
    if (m.now) {
      const t = tone(m.now.state);
      const tile = el("div", "state-icon " + t);
      tile.appendChild(icon(t === "blue" ? ["M7 17L17 7", "M9 7h8v8"] : t === "amber" ? ["M7 7l10 10", "M17 9v8H9"]
        : ["M5 12h14"]));
      add(box, add(el("div", "state-now"), tile,
                   add(el("div", ""), el("div", "state-name", stateWords(m.now.state)),
                       el("div", "state-since", "since " + stamp(m.now.since, feed.open)))));
    }
    if (m.changes && m.changes.length) {
      const list = el("div", "changes");
      for (const c of m.changes) {
        const time = c.night ? dateWords(SHORT, new Date(c.at)) + ", " + hhmm(c.at) : hhmm(c.at);
        add(list, add(el("div", "change"), el("div", "change-time", time),
                      el("div", "change-state " + tone(c.state), stateWords(c.state)),
                      c.night ? null : el("div", "grey", distance(c.at, feed.open))));
      }
      box.appendChild(list);
    }
    if (m.newestAt) box.appendChild(el("div", "foot", "Last reading " + hhmm(m.newestAt)));
    return [box];
  }

  function tagWords(item) {
    const at = item.tagAt ? hhmm(item.tagAt) : "";
    return { rerun: "New · scan rerun " + at, asked: "New · asked " + at, again: "Again · " + at }[item.tag] || "";
  }

  function level(name, value, under) {
    return add(el("div", "level"), el("div", "level-name", name), el("div", "level-value", value),
               el("div", "level-pct", under));
  }

  function winnerCard(item) {
    const card = el("div", "card");
    const pills = el("div", "pills");
    if (item.tag) pills.appendChild(el("div", "pill " + (item.tag === "again" ? "grey" : "blue"), tagWords(item)));
    if (item.earningsInDays !== null && item.earningsInDays !== undefined) {
      const e = item.earningsInDays;
      pills.appendChild(el("div", "pill amber", e === 0 ? "Earnings today" : "Earnings in " + plural(e, "day", "days")));
    }
    if (pills.childNodes.length) card.appendChild(pills);
    const name = add(el("div", "name-line"), el("div", "ticker", item.ticker),
                     item.company ? el("div", "company", item.company) : null);
    add(card, add(el("div", "row-base"), name,
                  item.holdDays ? el("div", "grey small", "Hold up to " + plural(item.holdDays, "day", "days")) : null));
    if (!item.readable) {
      card.appendChild(el("div", "words", "Plan not readable"));
      return card;
    }
    add(card, add(el("div", "levels"), level("Entry", item.entry, "buy near"), level("Stop", item.stop, item.stopPct),
                  level("Target 1", item.t1, item.t1Pct),
                  level("Target 2", item.t2 || "—", item.t2 ? item.t2Pct : "none")));
    return card;
  }

  // Winners from more than one run get tabs (mail 029): "All · 4" first, then one per run in time order ("14:33 · 3",
  // a manual ask "Asked 18:10 · 1"). A tap shows only that run's cards. The choice is this page's own (never sent),
  // kept across the minute's refresh of the same day and back to "All" on another day.
  let winnersTab = null;                   // the chosen run's words; null = All
  let tabsDay = null;                      // the day that choice was made on

  function runWords(item) {
    return (item.runKind === "asked" ? "Asked " : "") + hhmm(item.runAt);
  }

  // [words, count] per run, earliest first; none when a card has no run time (a copy saved before mail 029) or there
  // is one run only.
  function runs(items) {
    if (!items.length || items.some((i) => !i.runAt || isNaN(Date.parse(i.runAt)))) return [];
    const seen = new Map();
    for (const item of [...items].sort((a, b) => Date.parse(a.runAt) - Date.parse(b.runAt))) {
      const words = runWords(item);
      seen.set(words, (seen.get(words) || 0) + 1);
    }
    return seen.size > 1 ? [...seen] : [];
  }

  function runTabs(items, cards) {
    const groups = runs(items);
    if (!groups.length) return null;
    if (winnersTab !== null && !groups.some(([words]) => words === winnersTab)) winnersTab = null;
    const row = el("div", "tabs");
    const buttons = [];
    const show = () => {
      for (const [b, words] of buttons) b.setAttribute("aria-pressed", words === winnersTab ? "true" : "false");
      items.forEach((item, i) => { cards[i].hidden = winnersTab !== null && runWords(item) !== winnersTab; });
    };
    for (const [words, n] of [[null, items.length], ...groups]) {
      const b = el("button", "tab", (words === null ? "All" : words) + " · " + n);
      b.type = "button";
      b.addEventListener("click", () => { winnersTab = words; show(); });     // click only (P5)
      buttons.push([b, words]);
      row.appendChild(b);
    }
    show();
    return row;
  }

  function winnersBox(feed) {
    const w = feed.winners;
    const out = [];
    const head = add(el("div", "section-head"),
                     add(el("div", "section-title", "Winners "), w.items.length ? el("span", "count", String(w.items.length)) : null));
    if (w.scanAt) head.appendChild(el("div", "grey small", (w.scanStopped ? "Scan stopped " : "Scan ") + when(w.scanAt, feed.open)));
    out.push(head, unreadable("Winners", w));
    if (tabsDay !== feed.day) winnersTab = null;
    tabsDay = feed.day;
    const cards = w.items.map(winnerCard);
    out.push(runTabs(w.items, cards), ...cards);
    if (w.words) out.push(add(el("div", "card"), el("div", "words" + (w.amber ? " amber" : ""), w.words)));
    if (w.endWords) {
      const words = w.endWords.replace("{at}", w.endAt ? hhmm(w.endAt) : "");
      out.push(el("p", "words" + (w.amber ? " amber" : ""), words));
    }
    return out;
  }

  function fallBox(feed) {
    const f = feed.fall;
    const out = [];
    const head = add(el("div", "section-head"),
                     add(el("div", "section-title", "Fall-day list "), f.items.length ? el("span", "count", String(f.items.length)) : null));
    if (f.ranAt) head.appendChild(el("div", "grey small", "Ran " + when(f.ranAt, feed.open)));
    out.push(head, unreadable("Fall-day list", f));
    if (f.items.length) {
      const card = el("div", "card");
      add(card, add(el("div", "fall-grid fall-head"), el("div", "", "Stock"), el("div", "", "Buy"),
                    el("div", "", "Target"), el("div", "", "Stop")));
      for (const t of f.items) {
        add(card, add(el("div", "fall-grid fall-row"), el("div", "", t.ticker), el("div", "", t.buy),
                      el("div", "", t.target), el("div", "", t.stop)));
      }
      card.appendChild(el("div", "foot", "Same-day trades: sell by the close, " + hhmm(f.closeAt) + "."));
      out.push(card);
    }
    if (f.words) out.push(add(el("div", "card"), el("div", "words" + (f.amber ? " amber" : ""), f.words)));
    return out;
  }

  // ── the page ──────────────────────────────────────────────────────────────────────────────────────────────────────
  function say(text) {
    banner.textContent = text || "";
    banner.hidden = !text;
  }

  function draw(feed, saved) {
    drawn = feed;
    const age = Date.now() - Date.parse(feed.builtAt);
    updatedEl.textContent = "Updated " + hhmm(feed.builtAt);
    updatedEl.className = "quiet small";
    if (feed.live && !saved && age > STALE_MS) {
      // counted on the minute like every distance (mail 027 item 1): "Updated 14:33" at 14:37:10 reads "4 min ago"
      const minutes = Math.floor(Date.now() / 60000) - Math.floor(Date.parse(feed.builtAt) / 60000);
      updatedEl.textContent += " · " + plural(minutes, "min ago", "min ago");
      updatedEl.className = "small updated-late";
    }
    say(saved ? "Offline — last update " + hhmm(feed.builtAt) : "");
    dayDate.textContent = dateWords(DAY, new Date(feed.day + "T12:00:00Z"));
    dayLabel.textContent = label(feed);
    prevBtn.disabled = !feed.prevDay;
    nextBtn.disabled = !feed.nextDay;
    const parts = [...briefBox(feed), ...marketBox(feed), ...winnersBox(feed), ...fallBox(feed)];
    sectionsEl.replaceChildren(...parts.filter(Boolean));
  }

  async function load(day) {
    if (busy) return;
    busy = true;
    prevBtn.disabled = true;
    nextBtn.disabled = true;
    try {
      let r;
      try {
        r = await fetch(day ? "feed?day=" + encodeURIComponent(day) : "feed",
                        { credentials: "omit", referrerPolicy: "no-referrer" });
      } catch (e) {
        r = null;
      }
      if (!r) {
        say(drawn ? "Offline — this day is not saved on this phone" : "Offline — no day saved on this phone yet");
        return;
      }
      let body = null;
      try { body = await r.json(); } catch (e) { body = null; }
      if (!r.ok || !body || !body.day) {
        say((body && body.error) || "The day could not be loaded — try again in a moment");
        return;
      }
      shown = body.live ? null : body.day;
      draw(body, r.headers.get("x-pocket-saved") === "1");
    } finally {
      busy = false;
      if (drawn) {
        prevBtn.disabled = !drawn.prevDay;
        nextBtn.disabled = !drawn.nextDay;
      }
    }
  }

  // ── the install card (mail 038 B3): in a browser tab, the steps to the Home Screen app and its bell ──────────────────
  // A friend who opens a link in a tab sees how to set it up alone; the Home Screen app never shows the card. Plain
  // words, no link and no picture.
  const INSTALL_LINES = [
    "iPhone (iOS 16.4 or later): open this page in Safari → Share → Add to Home Screen → open PocketTrading from the " +
      "Home Screen → tap the bell → Allow.",
    "Android: open it in Chrome → ⋮ → Install app (or Add to Home screen) → open it → tap the bell → Allow.",
    "Opened inside WhatsApp or Telegram? Open it in Safari or Chrome first.",
  ];

  function standalone() {                  // the same test as app.js's: the display-mode query or the iPhone's own flag
    return window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone === true;
  }

  function installCard() {
    // a page saved before the card (the worker can serve the old index.html beside a new day.js on the first slow open
    // after a deploy) has no #install: no card then, and the day still loads (reviewer M1)
    const card = $("install");
    if (!card) return;
    card.hidden = standalone();
    if (card.hidden) return;
    card.replaceChildren(el("div", "install-title", "Get notifications on this phone"),
                         ...INSTALL_LINES.map((line) => el("div", "grey", line)));
  }

  installCard();
  prevBtn.addEventListener("click", () => { if (drawn && drawn.prevDay) load(drawn.prevDay); });
  nextBtn.addEventListener("click", () => { if (drawn && drawn.nextDay) load(drawn.nextDay); });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && shown === null) load(null);
  });
  setInterval(() => { if (document.visibilityState === "visible" && shown === null) load(null); }, REFRESH_MS);
  load(null);
})();
