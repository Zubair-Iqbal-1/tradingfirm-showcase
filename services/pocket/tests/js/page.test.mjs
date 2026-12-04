// The day page and the worker, run for real (mail 021 items 1, 2, 3 and 5): static/day.js and static/sw.js are loaded
// into a node vm with a stand-in document, cache and network — no browser, no network, no dependency.
//   docker run --rm --network none --memory 512m --memory-swap 512m -v "$PWD/services/pocket:/app:ro" -w /app \
//     node:20-alpine node --test tests/js/page.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";
import { webcrypto } from "node:crypto";

const DAY = readFileSync(new URL("../../static/day.js", import.meta.url), "utf8");
const SW = readFileSync(new URL("../../static/sw.js", import.meta.url), "utf8");
const settle = async () => { for (let i = 0; i < 20; i += 1) await new Promise((r) => setImmediate(r)); };

// ── a stand-in document ─────────────────────────────────────────────────────────────────────────────────────────────
class El {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.className = ""; this.own = "";
                     this.hidden = false; this.disabled = false; this.listeners = {}; this.type = ""; }
  set textContent(v) { this.own = String(v); this.children = []; }
  get textContent() { return [this.own, ...this.children.map((c) => c.textContent)].filter(Boolean).join(" "); }
  get childNodes() { return this.children; }
  appendChild(c) { this.children.push(c); return c; }
  replaceChildren(...cs) { this.children = cs; this.own = ""; }
  setAttribute(k, v) { this.attrs[k] = v; }
  addEventListener(name, fn) { this.listeners[name] = fn; }
}

// Every text on screen, in order, one entry per element that holds words of its own.
function texts(node, out = []) {
  if (node.own) out.push(node.own);
  for (const c of node.children) texts(c, out);
  return out;
}

const FEED = {
  v: 1, day: "2026-11-24", label: "today", agoSessions: 0, prevDay: "2026-11-23", nextDay: null, live: true,
  open: "2026-11-24T14:30:00+00:00", close: "2026-11-24T21:00:00+00:00", builtAt: "2026-11-24T22:52:00+00:00",
  brief: { status: "not_running", words: "Brief not running yet", amber: false, readAt: "x", unreadable: false },
  market: { status: "ok", words: null, amber: false, readAt: "2026-11-24T22:52:00+00:00", unreadable: true,
            newestAt: "2026-11-24T22:45:00+00:00", now: { state: "Recovering", since: "2026-11-24T16:35:00+00:00" },
            alerts: 2, changes: [{ at: "2026-11-25T01:15:00+00:00", state: "Choppy", night: true },
                                 { at: "2026-11-24T16:35:00+00:00", state: "Recovering", night: false },
                                 { at: "2026-11-24T15:10:00+00:00", state: "Falling now", night: false }] },
  winners: { status: "ok", words: null, amber: false, readAt: "x", unreadable: false, scanAt: "2026-11-24T14:02:00+00:00",
             scanStopped: false, endWords: null, endAt: null, items: [
               { ticker: "TSTA", company: "TSTA Ltd", holdDays: 5, entry: "48.20", stop: "45.90", stopPct: "−4.8%",
                 t1: "51.65", t1Pct: "+7.2%", t2: "54.00", t2Pct: "+12.0%", earningsInDays: 2, tag: null, tagAt: null,
                 readable: true },
               { ticker: "TSTB", company: "Example Corp", holdDays: 1, entry: "312.00", stop: "301.00", stopPct: "−3.5%",
                 t1: "328.50", t1Pct: "+5.3%", t2: null, t2Pct: null, earningsInDays: null, tag: "rerun",
                 tagAt: "2026-11-24T16:50:00+00:00", readable: true },
               { ticker: "BAD", company: null, holdDays: null, entry: null, stop: null, stopPct: null, t1: null,
                 t1Pct: null, t2: null, t2Pct: null, earningsInDays: null, tag: null, tagAt: null, readable: false }] },
  fall: { status: "ok", words: null, amber: false, readAt: "x", unreadable: false, ranAt: "2026-11-24T14:45:00+00:00",
          closeAt: "2026-11-24T21:00:00+00:00", items: [{ ticker: "TSTD", buy: "82.40", target: "83.00", stop: "80.90" }] },
};

// How the phone says "Home Screen app" (as in bell.test.mjs): `media` = the display-mode query, `standalone` = the
// iPhone's own flag. The page's tests run as the Home Screen app unless they say otherwise.
function dayPage({ answers, media = true, standalone = media, without = [] }) {
  const ids = {};
  const document = {
    visibilityState: "visible", listeners: {},
    getElementById: (id) => (without.includes(id) ? null : (ids[id] = ids[id] || new El(id))),
    createElement: (tag) => new El(tag),
    createElementNS: (_ns, tag) => new El(tag),
    addEventListener(name, fn) { this.listeners[name] = fn; },
  };
  const asked = [];
  const fetch = async (path) => {
    asked.push(path);
    const a = answers.shift();
    if (a === "offline") throw new TypeError("Load failed");
    return { ok: a.status === 200, status: a.status, headers: { get: (k) => (a.headers || {})[k] || null },
             json: async () => a.body };
  };
  // the phone's own zone is fixed to Berlin for the times below (TZ is the container's; Intl reads the vm's)
  const window = { matchMedia: (query) => ({ matches: media && query === "(display-mode: standalone)" }),
                   navigator: { standalone } };
  vm.runInNewContext(DAY, { document, fetch, setInterval: () => 1, Intl, Date, encodeURIComponent, String, isNaN,
                            isFinite, Math, Map, window });
  return { ids, asked, document };
}

test("the day draws every section with the board's words, levels and percents", async () => {
  const p = dayPage({ answers: [{ status: 200, body: FEED }] });
  await settle();
  const seen = texts(p.ids.sections);
  for (const words of ["MARKET BRIEF", "Brief not running yet", "MARKET STATE", "2 alerts today", "Recovering",
                       "Market state not readable since 23:52", "Falling now", "Last reading 23:45",
                       "Winners ", "TSTA", "TSTA Ltd", "Hold up to 5 days", "48.20", "buy near", "−4.8%", "+7.2%",
                       "54.00", "+12.0%", "Earnings in 2 days", "New · scan rerun 17:50", "Hold up to 1 day", "—",
                       "none", "Plan not readable", "Fall-day list ", "TSTD", "82.40", "83.00", "80.90",
                       "Same-day trades: sell by the close, 22:00."]) {
    assert.ok(seen.includes(words), `missing: ${words}`);
  }
  assert.ok(seen.includes("since 17:35 · 2 h 05 min after open"));
  assert.ok(seen.includes("40 min after open"));                    // 16:10 Berlin on a 15:30 open
  assert.ok(seen.includes("Wed 25 Nov, 02:15"));                     // D13: tonight's change carries its date
  assert.ok(seen.includes("Scan 15:02 · 28 min before open"));
  assert.ok(seen.includes("Ran 15:45 · 15 min after open"));
  assert.equal(p.ids["day-date"].textContent, "Tue 24 Nov 2026");
  assert.equal(p.ids["day-label"].textContent, "Today");
  assert.equal(p.ids.prev.disabled, false);
  assert.equal(p.ids.next.disabled, true);                           // today: › is off
  assert.equal(p.ids.banner.hidden, true);
  assert.ok(!seen.some((t) => /Result|Target 1 hit|Stopped/.test(t)));   // mail 021: no result lines
});

test("with no connection the saved day is drawn under the offline banner, never as fresh", async () => {
  const p = dayPage({ answers: [{ status: 200, body: FEED, headers: { "x-pocket-saved": "1" } }] });
  await settle();
  assert.equal(p.ids.banner.hidden, false);
  assert.equal(p.ids.banner.textContent, "Offline — last update 23:52");
  assert.ok(texts(p.ids.sections).includes("TSTA"));
});

test("no connection and nothing saved: words, never a blank page", async () => {
  const p = dayPage({ answers: ["offline"] });
  await settle();
  assert.equal(p.ids.banner.textContent, "Offline — no day saved on this phone yet");
  assert.equal(p.ids.banner.hidden, false);
});

test("the arrows load the day before and come back to today", async () => {
  const before = { ...FEED, day: "2026-11-23", label: "yesterday", agoSessions: 1, live: false, prevDay: null,
                   nextDay: "2026-11-24" };
  const p = dayPage({ answers: [{ status: 200, body: FEED }, { status: 200, body: before }, { status: 200, body: FEED }] });
  await settle();
  p.ids.prev.listeners.click();
  await settle();
  assert.equal(p.ids["day-label"].textContent, "Yesterday");
  assert.equal(p.ids.prev.disabled, true);                           // the first day: ‹ is off
  p.ids.next.listeners.click();
  await settle();
  assert.deepEqual(p.asked, ["feed", "feed?day=2026-11-23", "feed?day=2026-11-24"]);
  assert.equal(p.ids["day-label"].textContent, "Today");
});

test("before today's first state the state carried over the night shows with its date; an unknown name in words",
     async () => {
  const morning = { ...FEED, market: { ...FEED.market, unreadable: false, alerts: 0, changes: [
    { at: "2026-11-24T06:00:00+00:00", state: "Panic", night: true }],
    now: { state: "Falling now", since: "2026-11-23T20:38:00+00:00" } } };
  const p = dayPage({ answers: [{ status: 200, body: morning }] });
  await settle();
  const seen = texts(p.ids.sections);
  assert.ok(seen.includes("since Mon 23 Nov, 21:38"), seen.join(" | "));   // Monday's close, not "today 21:38"
  assert.ok(seen.includes("Market state: Panic"));
  assert.ok(seen.includes("No alerts today"));
});

test("a distance counts from the minute shown: a scan at 14:33:40 is 57 min before a 15:30 open, never 56", async () => {
  // mail 027 item 1 (25.11 read "Scan 14:33 · 56 min before open"): 15:30 − 14:33 = 57
  const feed = { ...FEED, builtAt: "2026-11-24T13:40:00+00:00", winners: { ...FEED.winners,
    scanAt: "2026-11-24T13:33:40+00:00" }, market: { ...FEED.market, changes: [
    { at: "2026-11-24T14:29:59+00:00", state: "Choppy", night: false },          // 15:29:59 → "1 min before open"
    { at: "2026-11-24T15:10:59+00:00", state: "Falling now", night: false }] } };   // 16:10:59 → 40 min after
  const p = dayPage({ answers: [{ status: 200, body: feed }] });
  await settle();
  const seen = texts(p.ids.sections);
  assert.ok(seen.includes("Scan 14:33 · 57 min before open"), seen.join(" | "));
  assert.ok(seen.includes("1 min before open") && seen.includes("40 min after open"));
});

// ── the winners tabs (mail 029) ─────────────────────────────────────────────────────────────────────────────────────
function all(node, keep, out = []) {
  if (keep(node)) out.push(node);
  for (const c of node.children) all(c, keep, out);
  return out;
}
const tabsOf = (p) => all(p.ids.sections, (n) => n.className === "tab");
const cardsOf = (p) => all(p.ids.sections, (n) => n.className === "card" && /Entry|Plan not readable/.test(n.textContent));
const visible = (p) => cardsOf(p).filter((c) => !c.hidden)
  .map((c) => all(c, (n) => n.className === "ticker")[0].textContent);

const ITEM = { company: null, holdDays: 5, entry: "48.20", stop: "45.90", stopPct: "−4.8%", t1: "51.65", t1Pct: "+7.2%",
               t2: null, t2Pct: null, earningsInDays: null, readable: true };
const THREE_RUNS = { ...FEED, winners: { ...FEED.winners, items: [
  { ...ITEM, ticker: "TSTA", tag: null, tagAt: null, runAt: "2026-11-24T14:02:00+00:00", runKind: "scan" },
  { ...ITEM, ticker: "TSTC", tag: null, tagAt: null, runAt: "2026-11-24T14:02:00+00:00", runKind: "scan" },
  { ...ITEM, ticker: "TSTB", tag: "rerun", tagAt: "2026-11-24T16:50:00+00:00", runAt: "2026-11-24T16:50:00+00:00",
    runKind: "scan" },
  { ...ITEM, ticker: "TSTF", tag: "asked", tagAt: "2026-11-24T17:10:00+00:00", runAt: "2026-11-24T17:10:00+00:00",
    runKind: "asked" }] } };

test("winners from three times get tabs: All first, then each time in order with its count", async () => {
  const p = dayPage({ answers: [{ status: 200, body: THREE_RUNS }, { status: 200, body: THREE_RUNS },
                                { status: 200, body: { ...THREE_RUNS, day: "2026-11-23", live: false } }] });
  await settle();
  const tabs = tabsOf(p);
  assert.deepEqual(tabs.map((t) => t.textContent), ["All · 4", "15:02 · 2", "17:50 · 1", "Asked 18:10 · 1"]);
  assert.deepEqual(tabs.map((t) => t.attrs["aria-pressed"]), ["true", "false", "false", "false"]);
  assert.deepEqual(visible(p), ["TSTA", "TSTC", "TSTB", "TSTF"]);          // "All" is the default: every card
  assert.ok(texts(p.ids.sections).includes("New · scan rerun 17:50"));   // the card's own tag stays
  tabs[1].listeners.click();
  assert.deepEqual(visible(p), ["TSTA", "TSTC"]);
  tabs[3].listeners.click();
  assert.deepEqual(visible(p), ["TSTF"]);
  assert.deepEqual(tabs.map((t) => t.attrs["aria-pressed"]), ["false", "false", "false", "true"]);
  p.document.listeners.visibilitychange();                             // the minute's refresh of the same day
  await settle();
  assert.deepEqual(visible(p), ["TSTF"]);                               // the choice is kept
  assert.equal(tabsOf(p)[3].attrs["aria-pressed"], "true");
  p.ids.prev.listeners.click();                                        // another day: back to All
  await settle();
  assert.deepEqual(visible(p), ["TSTA", "TSTC", "TSTB", "TSTF"]);
  assert.equal(tabsOf(p)[0].attrs["aria-pressed"], "true");
  assert.deepEqual(p.asked, ["feed", "feed", "feed?day=2026-11-23"]);  // a tab asks the server nothing
});

test("winners of one time only, or a copy saved before the tabs, draw no tabs", async () => {
  const one = { ...THREE_RUNS, winners: { ...THREE_RUNS.winners, items: THREE_RUNS.winners.items.slice(0, 2) } };
  for (const body of [one, FEED]) {                                    // FEED's cards carry no run time
    const p = dayPage({ answers: [{ status: 200, body }] });
    await settle();
    assert.deepEqual(tabsOf(p), []);
    assert.ok(cardsOf(p).length >= 2 && cardsOf(p).every((c) => !c.hidden));
  }
});

// Mail 038 B3: a friend who opens the link in a browser tab gets the steps to set it up alone.
const INSTALL = ["Get notifications on this phone",
  "iPhone (iOS 16.4 or later): open this page in Safari → Share → Add to Home Screen → open PocketTrading from the " +
    "Home Screen → tap the bell → Allow.",
  "Android: open it in Chrome → ⋮ → Install app (or Add to Home screen) → open it → tap the bell → Allow.",
  "Opened inside WhatsApp or Telegram? Open it in Safari or Chrome first."];

test("in a browser tab the install card shows its steps above the day; the day is drawn as usual", async () => {
  const p = dayPage({ answers: [{ status: 200, body: FEED }], media: false, standalone: false });
  await settle();
  assert.equal(p.ids.install.hidden, false);
  assert.deepEqual(texts(p.ids.install), INSTALL);
  assert.ok(texts(p.ids.sections).includes("TSTA"));
});

test("a page saved before the card (no #install beside a new day.js) still draws the day, never a blank page", async () => {
  const p = dayPage({ answers: [{ status: 200, body: FEED }], media: false, standalone: false, without: ["install"] });
  await settle();
  assert.ok(texts(p.ids.sections).includes("TSTA"));
  assert.equal(p.ids["day-label"].textContent, "Today");
});

for (const [media, standalone, how] of [[true, false, "the display-mode query"], [false, true, "the iPhone's own flag"]]) {
  test(`the Home Screen app (${how}) never shows the install card`, async () => {
    const p = dayPage({ answers: [{ status: 200, body: FEED }], media, standalone });
    await settle();
    assert.equal(p.ids.install.hidden, true);
    assert.deepEqual(texts(p.ids.install), []);
  });
}

test("the app's own words are shown when it cannot serve a day", async () => {
  const p = dayPage({ answers: [{ status: 503, body: { error: "the day is being read — try again in a moment" } }] });
  await settle();
  assert.equal(p.ids.banner.textContent, "the day is being read — try again in a moment");
});

// ── the worker ──────────────────────────────────────────────────────────────────────────────────────────────────────
const SCOPE = "https://pocket.example/k/TOKEN/";

function worker(network) {
  const handlers = {};
  const stores = {};
  const shown = [];
  const urlOf = (k) => (typeof k === "string" ? k : k.url);
  const caches = {
    open: async (name) => (stores[name] = stores[name] || new Map(),
      { match: async (k) => stores[name].get(urlOf(k)), put: async (k, r) => { stores[name].set(urlOf(k), r); },
        keys: async () => [...stores[name].keys()].map((url) => ({ url })),
        delete: async (k) => stores[name].delete(urlOf(k)) }),
    delete: async (name) => delete stores[name],
  };
  const self = {
    registration: { scope: SCOPE, showNotification: async (title, options) => shown.push({ title, ...options }) },
    addEventListener: (name, fn) => { handlers[name] = fn; },
    skipWaiting: async () => {}, clients: { claim: async () => {} },
  };
  const fetch = async (request) => network(typeof request === "string" ? request : request.url);
  vm.runInNewContext(SW, { self, caches, fetch, crypto: webcrypto, TextEncoder, Headers, Response, Promise,
                           setTimeout, clearTimeout, Intl, Date, Uint8Array, Array, String, isNaN, isFinite, Math });
  async function get(url, mode = "cors") {
    let answer;
    handlers.fetch({ request: { url, method: "GET", mode }, respondWith: (p) => { answer = p; } });
    return answer ? await answer : "not handled";
  }
  async function push(payload) {
    let done;
    handlers.push({ data: { json: () => payload }, waitUntil: (p) => { done = p; } });
    await done;
    return shown[shown.length - 1];
  }
  return { get, push, stores };
}

test("the worker keeps the page and the day, and serves them marked when the network is gone", async () => {
  let online = true;
  const w = worker(async (url) => {
    if (!online) throw new TypeError("offline");
    return new Response(url.endsWith("feed") ? JSON.stringify(FEED) : "<html>", { status: 200 });
  });
  assert.equal((await w.get(SCOPE, "navigate")).status, 200);
  assert.equal((await w.get(SCOPE + "feed")).status, 200);
  online = false;
  const page = await w.get(SCOPE, "navigate");
  assert.equal(await page.text(), "<html>");                        // a cold start offline: the saved page, not blank
  const saved = await w.get(SCOPE + "feed");
  assert.equal(saved.headers.get("x-pocket-saved"), "1");
  assert.equal(JSON.parse(await saved.text()).day, "2026-11-24");
  assert.equal(await w.get(SCOPE + "push-key"), "not handled");      // the key and the writes are never cached
  assert.equal(await w.get("https://elsewhere.example/feed"), "not handled");
});

test("only the page itself is kept as the page, and at most 40 saved days stay", async () => {
  const w = worker(async (url) => new Response(url.includes("feed") ? JSON.stringify({ day: url.slice(-10) }) : "<html>",
                                               { status: 200 }));
  await w.get(SCOPE, "navigate");
  assert.equal(await w.get(SCOPE + "feed", "navigate"), "not handled");   // opening `feed` directly: never the page
  for (let i = 0; i < 45; i += 1) {
    await w.get(SCOPE + "feed?day=2026-" + String(10 + Math.floor(i / 28)).padStart(2, "0") + "-"
                + String(1 + (i % 28)).padStart(2, "0"));
  }
  const kept = [...Object.values(w.stores)[0].keys()];
  assert.equal(kept.filter((k) => k.includes("feed")).length, 40);
  assert.ok(kept.includes(SCOPE) && !kept.includes(SCOPE + "feed?day=2026-10-01"));   // the oldest views went first
});

test("a switched-off link's 404 empties the saved copy", async () => {
  let status = 200;
  const w = worker(async () => new Response("<html>", { status }));
  await w.get(SCOPE, "navigate");
  assert.equal(Object.keys(w.stores).length, 1);
  status = 404;
  assert.equal((await w.get(SCOPE, "navigate")).status, 404);
  assert.equal(Object.keys(w.stores).length, 0);
});

test("every notification's words, late ones marked, each with its own tag", async () => {
  const w = worker(async () => new Response("", { status: 200 }));
  const base = { v: 1, open: "2026-11-24T14:30:00+00:00", late: false };
  const cases = [
    [{ ...base, key: "state:12", kind: "state", at: "2026-11-24T15:10:00+00:00", state: "Falling now", known: true },
     "Market: Falling now · 16:10 · 40 min after open"],
    [{ ...base, key: "state:13", kind: "state", at: "2026-11-24T15:10:00+00:00", state: "Falling now", known: true,
       late: true }, "Late: Market went Falling now at 16:10 · 40 min after open"],
    [{ ...base, key: "state:14", kind: "state", at: "2026-11-24T15:10:00+00:00", state: "Panic", known: false },
     "Market state: Panic · 16:10 · 40 min after open"],
    [{ ...base, key: "winners:2026-11-24:first", kind: "winners", at: "2026-11-24T14:02:00+00:00",
       names: ["TSTA", "TSTC", "TSTB"], more: 0 }, "3 winners ready: TSTA, TSTC, TSTB · 15:02 · 28 min before open"],
    [{ ...base, key: "winners:x", kind: "winners", at: "2026-11-24T14:02:00+00:00", names: ["TSTA", "TSTC", "TSTB"],
       more: 0, late: true }, "Late: 3 winners were ready at 15:02 · 28 min before open: TSTA, TSTC, TSTB"],
    [{ ...base, key: "winners:z", kind: "winners", at: "2026-11-24T14:02:00+00:00",
       names: Array.from({ length: 12 }, (_, i) => "T" + i), more: 3 },
     "15 winners ready: T0, T1, T2, T3, T4, T5, T6, T7, T8, T9, T10, T11, +3 more · 15:02 · 28 min before open"],
    [{ ...base, key: "winner:2026-11-24:TSTB", kind: "winner", at: "2026-11-24T16:50:00+00:00", names: ["TSTB"], more: 0 },
     "New winner: TSTB · 17:50 · 2 h 20 min after open"],                // 16:50 − 14:30 UTC = 140 min
    [{ ...base, key: "fall:2026-11-24", kind: "fall", at: "2026-11-24T14:45:00+00:00", names: ["TSTD", "TSTE"], more: 0 },
     "Fall-day list: TSTD, TSTE · 15:45 · 15 min after open"],
    [{ ...base, key: "fall:y", kind: "fall", at: "2026-11-24T14:45:00+00:00", names: ["TSTD"], more: 0, late: true },
     "Late: Fall-day list at 15:45 · 15 min after open: TSTD"],
    // mail 027 item 1: a time with seconds counts from the minute shown — 15:30 − 14:33 = 57, never 56
    [{ ...base, key: "winners:s", kind: "winners", at: "2026-11-24T13:33:40+00:00", names: ["TSTH"], more: 0 },
     "1 winner ready: TSTH · 14:33 · 57 min before open"],
  ];
  for (const [payload, body] of cases) {
    const n = await w.push(payload);
    assert.equal(n.body, body);
    assert.equal(n.tag, payload.key);                                 // fix-list P14: one tag per event
    assert.equal(n.title, "PocketTrading");
  }
});
