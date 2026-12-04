// The bell's breakage set (S11): each fault is one snippet of static/app.js swapped in a copy under the container's own
// /tmp; the copy is run by bell.test.mjs. Nothing is written to the tree (it is mounted read-only). Exit 0 only when every
// fault is caught and none is stale. Run by hand, like tests/tools/reds.py:
//   docker run --rm --network none --memory 1g --memory-swap 1g -v <repo>/services/pocket:/app:ro -w /app node:20-alpine \
//     node tests/js/reds.mjs
import { spawnSync } from "node:child_process";
import { cpSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const SRC = readFileSync(new URL("../../static/app.js", import.meta.url), "utf8");
const TEST = new URL("./bell.test.mjs", import.meta.url);

const FAULTS = [
  // the start
  ["J1 the wait is 30 s", "START_WAIT_MS = 10000", "START_WAIT_MS = 30000"],
  ["J2 the wait is unbounded", "Promise.race([install().catch(() => false), timeUp])", "Promise.race([install().catch(() => false)])"],
  ["J3 the key is loaded after the wait", "    loadKey();                                           // first", "    /* later */ // first"],
  ["J6 a late worker never brings the bell alive", "    show(sub ? \"on\" : \"off\");                            // past", "    if (state === \"starting\") show(sub ? \"on\" : \"off\"); // past"],
  ["J8 a Safari tab registers", "if (!supported()) return show(\"home\");", ""],
  ["J16 nothing is said at 10 s", "if (!up) show(registration ? \"silent\" : \"worker\");", ""],
  ["J17 a refused install is not caught", "install().catch(() => false)", "install()"],
  ["J18 the two causes swapped", "registration ? \"silent\" : \"worker\"", "registration ? \"worker\" : \"silent\""],
  ["J19 a failed start counts as up", "install().catch(() => false)", "install().catch(() => true)"],
  ["J20 a start that worked is overwritten", "    return true;\n  }\n\n  async function start()", "  }\n\n  async function start()"],
  ["K4 the registration before the worker is ready", "registration = await navigator.serviceWorker.ready;", "registration = { pushManager: {} };"],
  ["K7b blocked never registers", "    show(\"starting\");\n", "    show(\"starting\"); if (state === \"blocked\") return;\n"],
  ["K10 the scope is the whole site", "{ scope: \"./\" }", "{ scope: \"/\" }"],
  // which phone it is
  ["K6 the push check off", "(\"PushManager\" in window) && ", ""],
  ["K7 the worker check off", "(\"serviceWorker\" in navigator) && ", ""],
  ["K12 the iPhone's own flag ignored", " || window.navigator.standalone === true", ""],
  ["K12b the display-mode query ignored", "window.matchMedia(\"(display-mode: standalone)\").matches || ", ""],
  // the views
  ["K5 blocked does not win over starting", "next !== \"home\" && Notification.permission === \"denied\"", "next !== \"home\" && next !== \"starting\" && Notification.permission === \"denied\""],
  ["K9 blocked does not win over the worker's words", "next !== \"home\" && Notification.permission === \"denied\"", "next !== \"home\" && next !== \"worker\" && Notification.permission === \"denied\""],
  ["K9b blocked never shown", "Notification.permission === \"denied\") next = \"blocked\";", "false) next = \"blocked\";"],
  ["J5 the worker's words are gone", "worker: \"Notifications cannot start: the app's worker did not install — reopen the app\"", "worker: \"\""],
  ["J5b the silent phone's words are gone", "silent: \"Notifications cannot start: the phone did not answer — reopen the app\"", "silent: \"\""],
  ["J10 a stuck bell stays clickable", "bell.disabled = next !== \"on\" && next !== \"off\";", "bell.disabled = next === \"blocked\" || next === \"home\";"],
  ["J11 no words while starting", "starting: \"Starting notifications…\"", "starting: \"\""],
  ["K8 the starting label", "starting: \"Notifications are starting\"", "starting: \"\""],
  ["K13 the worker label", "worker: \"Notifications cannot start\",\n", "worker: \"\",\n"],
  ["K13b the silent label", "silent: \"Notifications cannot start\",\n", "silent: \"\",\n"],
  ["K15 pressed is never true", "next === \"on\" ? \"true\" : \"false\"", "\"false\""],
  // the tap
  ["J4 the tap asks for the subscription first", "let permission = Notification.permission;", "await registration.pushManager.getSubscription(); let permission = Notification.permission;"],
  ["J9 the tap waits for the key", "      loadKey();\n      return null;", "      await loadKey();\n      return null;"],
  ["J9b the key is not tried again", "      loadKey();\n      return null;", "      return null;"],
  ["J12 an error's words swallowed", "say(e.message || \"That did not work — try again\");", "say(\"\");"],
  ["J13 no DELETE when turned off", "await send(\"DELETE\", { endpoint });", ""],
  ["J13b not unsubscribed on the phone", "await sub.unsubscribe();", ""],
  ["J14 userVisibleOnly off", "userVisibleOnly: true", "userVisibleOnly: false"],
  ["J15 no POST after subscribe", "await send(\"POST\", sub.toJSON());", ""],
  ["J21 on before the server has it", "    await send(\"POST\", sub.toJSON());", "    show(\"on\"); await send(\"POST\", sub.toJSON());"],
  ["J22 the server's refusal ignored", "throw new Error(text);", ""],
  ["K11 the tap's guard off", "if (!registration || bell.disabled) return;", ""],
  ["K14 Don't Allow still subscribes", "if (permission !== \"granted\") return \"off\";", ""],
  ["K16 the bell stays grey after a tap", "    bell.disabled = false;\n    if (next) show(next);", "    if (next) show(next);"],
  ["K17 the tap's outcome is not shown", "    if (next) show(next);", ""],
  ["K18 asked again though allowed", "if (permission === \"default\") permission", "permission"],
];

let caught = 0, bad = 0;
for (const [name, from, to] of FAULTS) {
  const text = SRC.replace(from, () => to);
  if (text === SRC) { console.log("STALE  " + name); bad += 1; continue; }
  const dir = mkdtempSync(join(tmpdir(), "bell-"));
  mkdirSync(join(dir, "static")); mkdirSync(join(dir, "tests", "js"), { recursive: true });
  writeFileSync(join(dir, "static", "app.js"), text);
  cpSync(TEST, join(dir, "tests", "js", "bell.test.mjs"));
  const run = spawnSync("node", ["--test", join(dir, "tests", "js", "bell.test.mjs")], { encoding: "utf8", timeout: 60000 });
  if (run.status === 0) { console.log("MISSED " + name); bad += 1; } else { caught += 1; console.log("caught " + name); }
}
console.log(`caught ${caught} / ${FAULTS.length}`);
process.exit(bad ? 1 : 0);
