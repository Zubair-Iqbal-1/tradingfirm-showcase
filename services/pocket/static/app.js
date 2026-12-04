// PocketTrading — the page's script (chunk 1: the bell). Every address is relative, so it stays under this link's own
// /k/<token>/ path; nothing is fetched from anywhere else (R5).
//
// Apple's tap rule (review mail 014): Safari counts the permission prompt and pushManager.subscribe() as work of the
// tap that started them, and every await before them eats into that. So the push key is fetched when the page starts,
// and in the tap the FIRST awaited call is Notification.requestPermission() (while it is still "default"), then
// subscribe() at once with the key already in hand. Nothing else is awaited before them.
"use strict";

(function () {
  const bell = document.getElementById("bell");
  const words = document.getElementById("bell-words");
  let registration = null;
  let appKey = null;                     // the VAPID public key as bytes, fetched at start, never in the tap
  let keyLoaded = null;                  // the start's own key load (a promise that never rejects)
  let keyWords = "";
  let state = "home";                    // on | off | blocked | home | starting | worker | silent — what the bell shows
  const START_WAIT_MS = 10000;           // past it the bell says what did not start (fix-list P17)

  function say(text) { words.textContent = text || ""; }

  function standalone() {
    return window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone === true;
  }

  function supported() {
    // fix-list P23: a Home Screen app with PushManager but no Notification object would throw in show(); it gets the
    // "Add to Home Screen" words instead of a blank, clickable bell
    return ("serviceWorker" in navigator) && ("PushManager" in window) && typeof Notification !== "undefined"
      && standalone();
  }

  function keyBytes(b64) {
    const pad = "=".repeat((4 - (b64.length % 4)) % 4);
    const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(raw, (c) => c.charCodeAt(0));
  }

  function show(next) {
    // the bell's views (spec §7): on, off, blocked in Settings, not on the Home Screen, starting, and the two that say
    // why it cannot start. Blocked wins over all but "home" (a Safari tab on an iPhone has no Notification at all).
    if (next !== "home" && Notification.permission === "denied") next = "blocked";
    state = next;
    bell.disabled = next !== "on" && next !== "off";     // grey with its words, never a dead button (W3)
    bell.setAttribute("aria-pressed", next === "on" ? "true" : "false");
    bell.setAttribute("aria-label", {
      on: "Notifications are on", off: "Notifications are off",
      blocked: "Notifications are blocked in Settings", home: "Add to Home Screen for notifications",
      starting: "Notifications are starting", worker: "Notifications cannot start",
      silent: "Notifications cannot start",
    }[next]);
    say({ on: "Notifications on", off: "", blocked: "Blocked in Settings",
          home: "Add to Home Screen for notifications", starting: "Starting notifications…",
          worker: "Notifications cannot start: the app's worker did not install — reopen the app",
          silent: "Notifications cannot start: the phone did not answer — reopen the app" }[next]);
  }

  async function loadKey() {
    try {
      const r = await fetch("push-key", { credentials: "omit", referrerPolicy: "no-referrer" });
      const body = await r.json();
      if (!r.ok) { keyWords = body.error || "Notifications are not set up on this server yet"; return; }
      appKey = keyBytes(body.key);
      keyWords = "";
    } catch (e) {
      keyWords = "No connection — try again in a moment";
    }
  }

  async function send(method, body) {
    const r = await fetch("subscription", {
      method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      credentials: "omit", referrerPolicy: "no-referrer",
    });
    if (!r.ok) {
      let text = "The server did not save it";
      try { text = (await r.json()).error || text; } catch (e) { /* the words stay */ }
      throw new Error(text);
    }
  }

  // A tap's work; each returns the view it ends in, or nothing when the words it said stay on screen. The tap asks the
  // phone nothing more after it: a question that fails or never answers could only undo what the tap just did.
  async function turnOn() {
    if (!appKey) {                       // no key yet: never fetched inside the tap — say so, fetch for the next tap
      say(keyWords || "One moment — try again");
      loadKey();
      return null;
    }
    let permission = Notification.permission;
    if (permission === "default") permission = await Notification.requestPermission();   // the tap's first await
    if (permission !== "granted") return "off";          // "denied" shows as blocked (show)
    const sub = await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: appKey });
    await send("POST", sub.toJSON());
    return "on";
  }

  async function turnOff() {
    const sub = await registration.pushManager.getSubscription();
    if (!sub) return "off";
    const endpoint = sub.endpoint;
    await sub.unsubscribe();
    await send("DELETE", { endpoint });
    return "off";
  }

  bell.addEventListener("click", async () => {
    if (!registration || bell.disabled) return;
    const turningOn = state !== "on";
    bell.disabled = true;
    let next = null;
    try {
      next = turningOn ? await turnOn() : await turnOff();
    } catch (e) {
      say(e.message || "That did not work — try again");
    }
    bell.disabled = false;
    if (next) show(next);
  });

  async function resend(sub) {
    // mail 036 B2: the server can lose this phone's row (`links off` then `on`, a restored database) while the phone keeps
    // its subscription and its bell shows on. Each start sends it once again; the save is an upsert that keeps a row's
    // first time under its link (mail 037), so no notification is lost by it. Only while the bell is on and no tap is at
    // work; a failure (offline, a link that is off) changes nothing on screen: the bell stays as the phone has it.
    await keyLoaded;
    if (!appKey || state !== "on" || bell.disabled) return;
    try { await send("POST", sub.toJSON()); } catch (e) { /* said nowhere: the next start sends it again */ }
  }

  async function install() {
    // subscribe() needs an active worker (reviewer M5): waited for here, at start — never inside the tap. Mail 036 B1:
    // register() checks for an update over the network, so offline an iPhone rejects it or never answers, though the
    // worker installed before is active and has just served this page. So register() only starts here and its failure
    // is caught; `ready` decides, and the active worker resolves it. With no active worker it never resolves (it never
    // rejects), and the start's 10 s end in the "worker" words.
    try {
      navigator.serviceWorker.register("sw.js", { scope: "./" }).catch(() => {});
    } catch (e) { /* a register that throws at once: `ready` still decides */ }
    registration = await navigator.serviceWorker.ready;
    const sub = await registration.pushManager.getSubscription();
    show(sub ? "on" : "off");                            // past the 10 s too: the bell comes alive by itself
    if (sub) resend(sub);                                // not awaited: the bell never waits on the network
    return true;
  }

  async function start() {
    keyLoaded = loadKey();                               // first: a stuck worker never keeps the key back (P17)
    if (!supported()) return show("home");               // a Safari tab: "Add to Home Screen for notifications"
    show("starting");
    const timeUp = new Promise((resolve) => setTimeout(resolve, START_WAIT_MS));
    const up = await Promise.race([install().catch(() => false), timeUp]);      // whatever fails or hangs in it: words
    if (!up) show(registration ? "silent" : "worker");
  }

  start();
})();
