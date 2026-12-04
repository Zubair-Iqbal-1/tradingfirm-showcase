// PocketTrading — the service worker (spec §5: its scope is this link's own /k/<token>/ path; it never fetches outside
// it). Two jobs:
//  1. Offline (mail 021 item 5, fix-list P31): the page shell and every day's feed are kept in this link's own cache
//     (named from a hash of the scope, never the token). The network is asked first; when it does not answer, the saved
//     copy is served — a feed marked "x-pocket-saved: 1", so the page says "Offline — last update HH:MM" and never shows
//     an old day as fresh. A cold start with no connection shows the saved day, never a blank screen. A 404 for the page
//     itself (the link switched off) empties the cache, so a switched-off link keeps nothing to show.
//  2. Notifications: every push shows one (Safari takes the permission away from a push that shows nothing, spec §14).
//     The text is written here, from the payload's instant, in the phone's own time zone (R7); each has its own tag (the
//     event's key, fix-list P14), so a second market change never replaces the first. The payload never carries the
//     link's token: a tap opens this worker's own scope (today).
"use strict";

const SHELL = ["", "app.css", "app.js", "day.js", "manifest.webmanifest", "icon-180.png"];
const SHELL_WAIT_MS = 4000;                // a phone with no connection gets the saved page after this, at most
const FEED_WAIT_MS = 20000;                // an earlier day is built on its first view: give it time
let cacheName = null;

async function cacheNameOf() {
  if (cacheName) return cacheName;
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(self.registration.scope)));
  cacheName = "pt-" + Array.from(digest.slice(0, 4), (b) => b.toString(16).padStart(2, "0")).join("");
  return cacheName;
}

// The cache key of a request this worker keeps, or null (push-key, the subscription writes: straight to the network).
function keyOf(request) {
  const scope = self.registration.scope;
  if (request.method !== "GET" || !request.url.startsWith(scope)) return null;
  const rest = request.url.slice(scope.length);
  if (rest === "" || rest === "index.html") return scope;               // only the page itself is kept as the page
  if (request.mode === "navigate") return null;                         // any other opened address: not kept
  if (SHELL.includes(rest) || rest === "feed" || /^feed\?day=\d{4}-\d{2}-\d{2}$/.test(rest)) return scope + rest;
  return null;
}

const FEEDS_KEPT = 40;                     // saved days on the phone: the newest 40 views, the oldest dropped first

async function prune(cache) {
  const feeds = (await cache.keys()).filter((r) => r.url.slice(self.registration.scope.length).startsWith("feed"));
  for (const old of feeds.slice(0, Math.max(0, feeds.length - FEEDS_KEPT))) await cache.delete(old);
}

function within(promise, ms) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("no answer in time")), ms);
    promise.then((v) => { clearTimeout(timer); resolve(v); }, (e) => { clearTimeout(timer); reject(e); });
  });
}

async function saved(cache, key) {
  const copy = await cache.match(key);
  if (!copy) return null;
  if (key === self.registration.scope || !key.slice(self.registration.scope.length).startsWith("feed")) return copy;
  const headers = new Headers(copy.headers);
  headers.set("x-pocket-saved", "1");
  return new Response(await copy.blob(), { status: 200, headers });
}

async function networkFirst(request, key) {
  const name = await cacheNameOf();
  const cache = await caches.open(name);
  const isFeed = key.slice(self.registration.scope.length).startsWith("feed");
  let answer = null;
  try {
    answer = await within(fetch(request), isFeed ? FEED_WAIT_MS : SHELL_WAIT_MS);
  } catch (e) {
    answer = null;                                       // no connection, or no answer in time
  }
  if (answer && answer.ok) {
    await cache.delete(key).catch(() => {});               // a fresh copy goes to the end of the order kept
    await cache.put(key, answer.clone()).catch(() => {});
    if (isFeed) await prune(cache).catch(() => {});
    return answer;
  }
  if (answer && answer.status === 404 && key === self.registration.scope) {
    await caches.delete(name);                           // the link is off: nothing stays to be shown
    return answer;
  }
  if (answer && answer.status < 500) return answer;      // the app's own words (a 422, a 429): shown as they are
  return (await saved(cache, key)) || answer || Response.error();
}

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(await cacheNameOf());
    await Promise.all(SHELL.map(async (rest) => {
      try {
        const r = await within(fetch(self.registration.scope + rest, { credentials: "omit" }), SHELL_WAIT_MS);
        if (r.ok) await cache.put(self.registration.scope + rest, r);
      } catch (e) { /* kept at the next visit with a connection */ }
    }));
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("fetch", (event) => {
  const key = keyOf(event.request);
  if (key) event.respondWith(networkFirst(event.request, key));
});

// ── notifications ───────────────────────────────────────────────────────────────────────────────────────────────────
function hhmm(iso) {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  return new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", hour12: false }).format(d);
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

function names(d) {
  return (d.names || []).join(", ") + (d.more ? ", +" + d.more + " more" : "");
}

// R7 / R6a: every notification carries the event's own time and its distance to the open.
function render(d) {
  const t = hhmm(d.at);
  if (d.kind === "test") return t ? "PocketTrading test · " + t : "PocketTrading test";
  const away = distance(d.at, d.open);
  const at = t + (away ? " · " + away : "");
  if (d.kind === "state") {
    if (d.late) return "Late: " + (d.known === false ? "Market state went " : "Market went ") + d.state + " at " + at;
    return (d.known === false ? "Market state: " : "Market: ") + d.state + " · " + at;
  }
  if (d.kind === "winners") {
    const n = (d.names || []).length + (d.more || 0);
    const head = n + (n === 1 ? " winner" : " winners");
    if (d.late) return "Late: " + head + (n === 1 ? " was" : " were") + " ready at " + at + ": " + names(d);
    return head + " ready: " + names(d) + " · " + at;
  }
  if (d.kind === "winner") return d.late ? "Late: New winner at " + at + ": " + names(d) : "New winner: " + names(d) + " · " + at;
  if (d.kind === "fall") return d.late ? "Late: Fall-day list at " + at + ": " + names(d) : "Fall-day list: " + names(d) + " · " + at;
  return "Open PocketTrading";
}

self.addEventListener("push", (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (e) { data = {}; }
  event.waitUntil(self.registration.showNotification("PocketTrading", {
    body: render(data || {}), tag: (data && (data.key || data.kind)) || "pocket", icon: "icon-180.png",
    badge: "icon-180.png",
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const scope = self.registration.scope;                 // this link's own /k/<token>/ — today
  event.waitUntil((async () => {
    const open = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const client of open) {
      if (client.url.startsWith(scope) && "focus" in client) {
        try { await client.navigate(scope); } catch (e) { /* a client that cannot navigate is still focused */ }
        return client.focus();
      }
    }
    return self.clients.openWindow(scope);
  })());
});
