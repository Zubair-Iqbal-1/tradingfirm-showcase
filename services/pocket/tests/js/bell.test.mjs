// The bell's behaviour, run for real (fix-list P17; review mails 014 and 017): static/app.js itself is loaded into a
// node vm with a stand-in document, navigator and clock — no browser, no network, no dependency (node's own runner).
//   node --test tests/js/bell.test.mjs            its breakage set: tests/js/reds.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const SRC = readFileSync(new URL("../../static/app.js", import.meta.url), "utf8");
const WORKER_WORDS = "Notifications cannot start: the app's worker did not install — reopen the app";
const SILENT_WORDS = "Notifications cannot start: the phone did not answer — reopen the app";
const ADDRESS = "https://web.push.apple.com/x";

// One page: the permission and what the prompt answers, how the phone says "Home Screen app" (`media` = the display-mode
// query, `standalone` = the iPhone's own flag), the worker's fate ("ready" | "never" | "reject" | "throws" | "late":
// `ready` resolves for "ready" and "late" only), what register() does (`registers`: "ok" | "reject" | "throws" |
// "hang"; by default "reject" / "throws" with those two workers, else "ok" — mail 036 B1 parts the two), what the push
// manager answers ("answers" | "rejects" | "hangs" | "late"), the push-key answer ("offline" | "hang" | "late" or an
// answer), what a POST of the subscription meets (`post`: "ok" | "refused" | "offline"); `log` records every call in
// the order it happened, `sent` every POSTed body, `timers` every timer (fired by the test, never by a clock).
function page({ permission = "default", answer = "granted", media = true, standalone = media, worker = "ready",
                registers = worker === "reject" || worker === "throws" ? worker : "ok",
                push = true, serviceWorker = true, asked = "answers", key = { ok: true, body: { key: "BAAA" } },
                subscription = null, subscribeFails = false, postFails = false, post = postFails ? "refused" : "ok",
                notification = true } = {}) {
  const log = [];
  const sent = [];
  const timers = [];
  const listeners = {};
  const bell = { disabled: false, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; },
                 addEventListener(name, fn) { listeners[name] = fn; } };
  const words = { textContent: "" };
  let sub = subscription;
  let lateReady, lateAnswer, lateKey;
  const reg = {
    pushManager: {
      getSubscription() {
        log.push("getSubscription");
        if (asked === "rejects") return Promise.reject(new Error("InvalidStateError"));
        if (asked === "hangs") return new Promise(() => {});
        if (asked === "late") return new Promise((resolve) => { lateAnswer = () => resolve(sub); });
        return Promise.resolve(sub);
      },
      async subscribe(options) {
        log.push("subscribe");
        if (subscribeFails) throw new Error("subscribe refused");
        assert.equal(options.userVisibleOnly, true);
        assert.ok(options.applicationServerKey.length > 0);
        sub = { toJSON: () => ({ endpoint: ADDRESS }), endpoint: ADDRESS,
                unsubscribe: async () => { log.push("unsubscribe"); sub = null; return true; } };
        return sub;
      },
    },
  };
  const ready = worker === "ready" ? Promise.resolve(reg)
    : worker === "late" ? new Promise((resolve) => { lateReady = () => resolve(reg); }) : new Promise(() => {});
  const navigator = { standalone };
  if (serviceWorker) {
    navigator.serviceWorker = {
      register(path, options) {
        log.push(`register ${path} ${options.scope}`);
        if (registers === "throws") throw new Error("synchronously");
        if (registers === "hang") return new Promise(() => {});                 // offline: the update check never ends
        return registers === "reject" ? Promise.reject(new Error("no install")) : Promise.resolve();
      },
      get ready() { return ready; },
    };
  }
  const window = { matchMedia: (query) => ({ matches: media && query === "(display-mode: standalone)" }), navigator };
  if (push) window.PushManager = class {};
  const context = {
    document: { getElementById: (id) => (id === "bell" ? bell : words) },
    navigator, window,
    Notification: {
      get permission() { return permission; },
      requestPermission: async () => { log.push("requestPermission"); permission = answer; return permission; },
    },
    fetch: async (path, options) => {
      log.push(`fetch ${options && options.method ? options.method + " " : ""}${path}`);
      if (path === "push-key") {
        if (key === "offline") throw new Error("network");
        if (key === "hang") return new Promise(() => {});
        if (key === "late") return new Promise((resolve) => {
          lateKey = () => resolve({ ok: true, json: async () => ({ key: "BAAA" }) }); });
        return { ok: key.ok, json: async () => key.body };
      }
      if (options.method === "POST") sent.push(JSON.parse(options.body));
      if (options.method === "POST" && post === "offline") throw new TypeError("Load failed");
      return post === "refused" ? { ok: false, json: async () => ({ error: "Not saved: too many requests" }) }
        : { ok: true, json: async () => ({}) };
    },
    setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; },
    atob: (text) => Buffer.from(text, "base64").toString("binary"),
    Uint8Array, Promise,
  };
  if (!notification) delete context.Notification;          // fix-list P23: a Home Screen app with no Notification object
  vm.runInNewContext(SRC, context);
  return { bell, words, log, sent, timers, lateReady: () => lateReady(), lateAnswer: () => lateAnswer(),
           lateKey: () => lateKey(),
           tap: () => listeners.click(),
           tenSeconds: () => { const t = timers.filter((x) => x.ms === 10000); assert.equal(t.length, 1); t[0].fn(); } };
}

const settle = async () => { for (let i = 0; i < 12; i += 1) await new Promise((r) => setImmediate(r)); };

// What the person sees, in one value: the words, the bell's own label, pressed or not, grey or not.
const seen = (p) => ({ words: p.words.textContent, label: p.bell.attrs["aria-label"],
                       pressed: p.bell.attrs["aria-pressed"], grey: p.bell.disabled });
const ON = { words: "Notifications on", label: "Notifications are on", pressed: "true", grey: false };
const OFF = { words: "", label: "Notifications are off", pressed: "false", grey: false };
const BLOCKED = { words: "Blocked in Settings", label: "Notifications are blocked in Settings", pressed: "false", grey: true };
const HOME = { words: "Add to Home Screen for notifications", label: "Add to Home Screen for notifications",
               pressed: "false", grey: true };
const STARTING = { words: "Starting notifications…", label: "Notifications are starting", pressed: "false", grey: true };
const WORKER = { words: WORKER_WORDS, label: "Notifications cannot start", pressed: "false", grey: true };
const SILENT = { words: SILENT_WORDS, label: "Notifications cannot start", pressed: "false", grey: true };

test("a normal start loads the key first, installs the worker under its own path and shows the bell off", async () => {
  const p = page();
  await settle();
  assert.deepEqual(p.log, ["fetch push-key", "register sw.js ./", "getSubscription"]);
  assert.deepEqual(seen(p), OFF);
  p.tenSeconds();                                          // the timer of a start that worked changes nothing
  await settle();
  assert.deepEqual(seen(p), OFF);
});

test("a subscribed phone starts with the bell on", async () => {
  const p = page({ permission: "granted", subscription: { endpoint: ADDRESS } });
  await settle();
  assert.deepEqual(seen(p), ON);
});

test("the tap's first awaited call is the permission prompt, then subscribe at once, then the one POST", async () => {
  const p = page();
  await settle();
  p.log.length = 0;
  await p.tap();
  assert.deepEqual(p.log, ["requestPermission", "subscribe", "fetch POST subscription"]);
  assert.deepEqual(seen(p), ON);
});

test("a phone that allowed them before is not asked again", async () => {
  const p = page({ permission: "granted" });
  await settle();
  p.log.length = 0;
  await p.tap();
  assert.deepEqual(p.log, ["subscribe", "fetch POST subscription"]);
});

test("the prompt answered Don't Allow: nothing is subscribed, nothing is sent, the bell says Blocked in Settings", async () => {
  const p = page({ answer: "denied" });
  await settle();
  p.log.length = 0;
  await p.tap();
  assert.deepEqual(p.log, ["requestPermission"]);
  assert.deepEqual(seen(p), BLOCKED);
});

test("the prompt closed without an answer: nothing is subscribed and the bell stays off and usable", async () => {
  const p = page({ answer: "default" });
  await settle();
  p.log.length = 0;
  await p.tap();
  assert.deepEqual(p.log, ["requestPermission"]);
  assert.deepEqual(seen(p), OFF);
});

// Mail 036 B1 changed this test: register() no longer decides, `ready` does. Until then a refusing register() said the
// words at once; with no active worker they now come at the 10 seconds, as for any worker that never becomes ready.
for (const [registers, how] of [["reject", "refuses"], ["throws", "throws at once"], ["hang", "never answers"]]) {
  test(`a register that ${how} and no active worker: starting, then the worker words at 10 seconds`, async () => {
    const p = page({ worker: "never", registers });
    await settle();
    assert.deepEqual(seen(p), STARTING);
    p.tenSeconds();
    await settle();
    assert.deepEqual(seen(p), WORKER);
  });
}

// Mail 036 B1, the iPhone look of 29.11: offline, register() rejected or never answered, while the worker installed before
// was active and served the saved page — the bell said the worker did not install. Now `ready` decides.
// Mail 036 B2: after `links off` then `on` the server has no row while the phone keeps its subscription and shows on.
// A phone's own subscription, as the push manager hands it over (`toJSON` is what the page sends); `hold` keeps its
// unsubscribe at work until the test lets it go.
const phoneSub = (log, hold = null) => ({
  endpoint: ADDRESS, toJSON: () => ({ endpoint: ADDRESS, keys: { p256dh: "P", auth: "A" } }),
  unsubscribe: async () => { log.push("unsubscribe"); if (hold) await hold; return true; } });

for (const [registers, how] of [["reject", "rejects"], ["hang", "never answers"], ["throws", "throws"]]) {
  for (const [phone, view, name] of [[false, OFF, "off"], [true, ON, "on"]]) {
    test(`offline, a register that ${how} beside an active worker: the bell is ${name}, never the worker words`,
      async () => {
        const p = page({ registers, key: "offline", permission: phone ? "granted" : "default",
                         subscription: phone ? phoneSub([]) : null });
        await settle();
        assert.deepEqual(seen(p), view);
        p.tenSeconds();
        await settle();
        assert.deepEqual(seen(p), view);
        assert.deepEqual(p.sent, []);                      // no key, so nothing sent (reviewer M3: a real subscription)
      });
  }
}

test("offline, a tap on the bell says there is no connection and the bell stays off and usable", async () => {
  const p = page({ registers: "hang", key: "offline" });
  await settle();
  await p.tap();
  assert.deepEqual(seen(p), { ...OFF, words: "No connection — try again in a moment" });
});

test("a start with a subscription on the phone sends it once, with the bell on", async () => {
  const log = [];
  const p = page({ permission: "granted", subscription: phoneSub(log) });
  await settle();
  assert.deepEqual(p.log, ["fetch push-key", "register sw.js ./", "getSubscription", "fetch POST subscription"]);
  assert.deepEqual(p.sent, [{ endpoint: ADDRESS, keys: { p256dh: "P", auth: "A" } }]);
  assert.deepEqual(seen(p), ON);
  p.tenSeconds();
  await settle();
  assert.equal(p.sent.length, 1);                          // once a start
});

for (const [post, how] of [["offline", "with no connection"], ["refused", "refused by the server (a link that is off)"]]) {
  test(`a start's send ${how} fails quietly: the bell still shows on, with its own words`, async () => {
    const p = page({ permission: "granted", subscription: phoneSub([]), post });
    await settle();
    assert.equal(p.sent.length, 1);
    assert.deepEqual(seen(p), ON);
  });
}

test("a start with no subscription on the phone sends nothing", async () => {
  const p = page({ permission: "granted" });
  await settle();
  assert.deepEqual(p.sent, []);
  assert.deepEqual(seen(p), OFF);
});

test("a key that comes after the bell shows on: the start's send waits for it, then goes once", async () => {
  const p = page({ permission: "granted", subscription: phoneSub([]), key: "late" });
  await settle();
  assert.deepEqual(seen(p), ON);
  assert.deepEqual(p.sent, []);                            // the bell never waits on the network
  p.lateKey();
  await settle();
  assert.equal(p.sent.length, 1);
});

test("a key that comes while a tap is still at work sends nothing: the tap decides (reviewer M3)", async () => {
  let release;
  const hold = new Promise((resolve) => { release = resolve; });
  const p = page({ permission: "granted", subscription: phoneSub([], hold), key: "late" });
  await settle();
  assert.deepEqual(seen(p), ON);
  const tapping = p.tap();                                 // off: held inside unsubscribe, the bell grey and still "on"
  await settle();
  assert.equal(p.bell.disabled, true);
  p.lateKey();
  await settle();
  assert.deepEqual(p.sent, []);
  release();
  await tapping;
  assert.deepEqual(seen(p), OFF);
});

test("a key that comes after the bell was tapped off sends nothing: the start's send is for a bell that is on", async () => {
  const log = [];
  const p = page({ permission: "granted", subscription: phoneSub(log), key: "late" });
  await settle();
  assert.deepEqual(seen(p), ON);
  await p.tap();                                           // off: unsubscribe and the DELETE, no key needed
  assert.deepEqual(seen(p), OFF);
  p.lateKey();
  await settle();
  assert.deepEqual(p.sent, []);
  assert.ok(p.log.includes("fetch DELETE subscription"));
});

test("a worker that never becomes ready: at 10 seconds the bell is grey with its words, and a tap does nothing", async () => {
  const p = page({ worker: "never" });
  await settle();
  assert.equal(p.log[0], "fetch push-key");                // the key is loaded all the same
  assert.deepEqual(seen(p), STARTING);
  p.tenSeconds();
  await settle();
  assert.deepEqual(seen(p), WORKER);
  p.log.length = 0;
  await p.tap();
  assert.deepEqual(p.log, []);
});

test("a worker that becomes ready after the 10 seconds brings the bell alive by itself", async () => {
  const p = page({ worker: "late" });
  await settle();
  p.tenSeconds();
  await settle();
  assert.deepEqual(seen(p), WORKER);
  p.lateReady();
  await settle();
  assert.deepEqual(seen(p), OFF);
});

test("a push manager that refuses to answer: grey with words at once, and no tap", async () => {
  const p = page({ asked: "rejects" });
  await settle();
  assert.deepEqual(seen(p), SILENT);
  p.log.length = 0;
  await p.tap();
  assert.deepEqual(p.log, []);
});

test("a push manager that never answers: grey with words at 10 seconds", async () => {
  const p = page({ asked: "hangs" });
  await settle();
  assert.deepEqual(seen(p), STARTING);
  p.tenSeconds();
  await settle();
  assert.deepEqual(seen(p), SILENT);
});

test("a push manager that answers after the 10 seconds brings the bell alive by itself", async () => {
  const p = page({ asked: "late", permission: "granted", subscription: { endpoint: ADDRESS } });
  await settle();
  p.tenSeconds();
  await settle();
  assert.deepEqual(seen(p), SILENT);
  p.lateAnswer();
  await settle();
  assert.deepEqual(seen(p), ON);
});

test("blocked in Settings is grey, and the worker still installs (the offline copy needs it)", async () => {
  const p = page({ permission: "denied" });
  await settle();
  assert.deepEqual(seen(p), BLOCKED);
  assert.ok(p.log.includes("register sw.js ./"));
});

test("blocked in Settings is what it says while the worker starts, and after the 10 seconds", async () => {
  const p = page({ permission: "denied", worker: "never" });
  await settle();
  assert.deepEqual(seen(p), BLOCKED);
  p.tenSeconds();
  await settle();
  assert.deepEqual(seen(p), BLOCKED);
});

test("a Safari tab (not the Home Screen app) says to add it, and registers nothing", async () => {
  const p = page({ media: false });
  await settle();
  assert.deepEqual(seen(p), HOME);
  assert.deepEqual(p.log, ["fetch push-key"]);
});

test("a Home Screen app with push but no Notification object gets words, never a blank bell (P23)", async () => {
  const p = page({ notification: false });
  await settle();
  assert.deepEqual(seen(p), HOME);
  assert.deepEqual(p.log, ["fetch push-key"]);
});

test("the iPhone's own flag alone makes it the Home Screen app", async () => {
  const p = page({ media: false, standalone: true });
  await settle();
  assert.deepEqual(seen(p), OFF);
});

test("the display-mode query alone makes it the Home Screen app", async () => {
  const p = page({ media: true, standalone: null });      // null: a phone without the flag (undefined takes the default)
  await settle();
  assert.deepEqual(seen(p), OFF);
});

for (const [missing, options] of [["push", { push: false }], ["workers", { serviceWorker: false }]]) {
  test(`a phone without ${missing} gets the grey bell and nothing is registered`, async () => {
    const p = page(options);
    await settle();
    assert.deepEqual(seen(p), HOME);
    assert.deepEqual(p.log, ["fetch push-key"]);
  });
}

test("a tap with no key yet never waits for the network: it answers at once, and the key is tried again behind it", async () => {
  const p = page({ key: "hang" });
  await settle();
  p.log.length = 0;
  const outcome = await Promise.race([p.tap().then(() => "answered"), settle().then(() => "stuck")]);
  assert.equal(outcome, "answered");
  assert.equal(p.words.textContent, "One moment — try again");
  assert.equal(p.bell.disabled, false);
  assert.deepEqual(p.log, ["fetch push-key"]);             // started for the next tap, awaited by nobody
});

test("a tap with no key yet asks for nothing and keeps its words on screen", async () => {
  const p = page({ key: "offline" });
  await settle();
  p.log.length = 0;
  await p.tap();
  assert.equal(p.words.textContent, "No connection — try again in a moment");
  assert.deepEqual(p.log, ["fetch push-key"]);
});

test("a server without keys says its own words", async () => {
  const p = page({ key: { ok: false, body: { error: "Notifications are not set up on this server yet" } } });
  await settle();
  await p.tap();
  assert.equal(p.words.textContent, "Notifications are not set up on this server yet");
});

test("a tap on a bell that is on unsubscribes, tells the server and shows it off", async () => {
  const p = page({ permission: "granted", subscription: { endpoint: ADDRESS,
                   unsubscribe: async () => { p.log.push("unsubscribe"); return true; } } });
  await settle();
  p.log.length = 0;
  await p.tap();
  assert.deepEqual(p.log, ["getSubscription", "unsubscribe", "fetch DELETE subscription"]);
  assert.deepEqual(seen(p), OFF);
});

test("a subscribe the phone refuses shows its words and the bell stays usable", async () => {
  const p = page({ subscribeFails: true });
  await settle();
  await p.tap();
  assert.equal(p.words.textContent, "subscribe refused");
  assert.equal(p.bell.disabled, false);
  assert.equal(p.bell.attrs["aria-pressed"], "false");
});

test("a subscription the server did not save is never shown as on", async () => {
  const p = page({ postFails: true });
  await settle();
  await p.tap();
  assert.equal(p.words.textContent, "Not saved: too many requests");
  assert.equal(p.bell.attrs["aria-pressed"], "false");
  assert.equal(p.bell.disabled, false);
});

test("a tap while the first one is still at work does nothing", async () => {
  const p = page();
  await settle();
  p.log.length = 0;
  await Promise.all([p.tap(), p.tap()]);
  assert.deepEqual(p.log, ["requestPermission", "subscribe", "fetch POST subscription"]);
});
