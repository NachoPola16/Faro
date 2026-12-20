"use strict";
// Read-only status panel. Everything from the API is written with textContent, never as HTML.

const TOKEN_KEY = "panel.token";
const STALE_AFTER_MS = 120000; // a state older than this is never shown as healthy
const REFRESH_MS = 30000;
const WORDS = {
  green: ["All good", "Everything is up and the sources are fresh."],
  amber: ["Attention", "Something needs a look, but nothing is down."],
  red: ["Problem", "Something is down or a critical alert is firing."],
  gray: ["No connection", "The panel cannot reach the aggregator."],
};

const $ = (id) => document.getElementById(id);
let token = localStorage.getItem(TOKEN_KEY);
let state = null;
let stateAt = 0; // when we last got a state, in ms
let lastEventId = null;
let streamAbort = null;
let backoff = 1000;
let offline = false; // the last refresh failed

const HEX = { green: "#4ade80", amber: "#fbbf24", red: "#f87171", gray: "#9ca3af" }; // favicon and browser bar colour
let view = {};

// Touch the DOM only when something changed: the hero is aria-live, so rewriting the same text would be read out again.
function setView(color, note, count) {
  const [word, defaultNote] = WORDS[color];
  const text = note || defaultNote;
  if (view.color !== color) {
    document.body.dataset.state = color;
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><circle cx="16" cy="16" r="14" fill="${HEX[color]}"/></svg>`;
    $("favicon").href = "data:image/svg+xml," + encodeURIComponent(svg);
    $("theme").content = HEX[color];
  }
  if (view.word !== word) $("hero-word").textContent = word;
  if (view.text !== text) $("hero-note").textContent = text;
  const title = (count ? "(" + count + ") " : "") + word + " · " + document.documentElement.dataset.name;
  if (document.title !== title) document.title = title;
  view = { color, word, text };
}

function lasted(iso) {
  const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (s < 60) return "under a minute";
  if (s < 3600) return Math.floor(s / 60) + " min";
  if (s < 86400) return Math.floor(s / 3600) + " h " + Math.floor((s % 3600) / 60) + " min";
  return Math.floor(s / 86400) + " d " + Math.floor((s % 86400) / 3600) + " h";
}

function ago(iso) {
  if (!iso) return "";
  const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (s < 60) return s + " s ago";
  if (s < 3600) return Math.floor(s / 60) + " min ago";
  if (s < 86400) return Math.floor(s / 3600) + " h ago";
  return Math.floor(s / 86400) + " d ago";
}

function row(tagText, tagClass, name, when) {
  const li = document.createElement("li");
  const tag = document.createElement("span");
  tag.className = "tag " + tagClass;
  tag.textContent = tagText;
  tag.hidden = !tagText;
  const n = document.createElement("span");
  n.className = "name";
  n.textContent = name;
  const w = document.createElement("span");
  w.className = "when";
  w.textContent = when;
  li.append(tag, n, w);
  return li;
}

function render() {
  if (!state) return;
  const age = Date.now() - stateAt;
  let color = state.overall;
  let note = null;
  let count = 0;
  if (offline || age > STALE_AFTER_MS) {
    color = "gray";
    note = (offline ? "Cannot reach the aggregator. " : "") + "Last update " + Math.round(age / 1000) + " s ago.";
  } else if (color === "red" || color === "amber") {
    const parts = [];
    if (state.down.length) parts.push(state.down.length + " down");
    const c = state.alerts.counts || {};
    if (c.critical) parts.push(c.critical + " critical");
    if (c.warning) parts.push(c.warning + " warning");
    const bad = Object.values(state.sources).filter((s) => s.freshness !== "current");
    if (bad.length) parts.push(bad.map((s) => s.name + " " + s.freshness).join(", "));
    count = state.down.length + (c.critical || 0) + (color === "amber" ? c.warning || 0 : 0);
    if (parts.length) note = parts.join(" · ");
  }
  if (color === "green" && state.overall_since) note = WORDS.green[1].replace(/\.$/, "") + " · for " + lasted(state.overall_since);
  else if ((color === "red" || color === "amber") && state.overall_since) {
    const when = new Date(state.overall_since).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    note = (note || WORDS[color][1]) + " · since " + when;
  }
  if (state.sources.demo) note = "DEMO DATA, not your systems. " + (note || "");
  setView(color, note, count);

  const down = $("down-list");
  down.replaceChildren(
    ...state.down.map((d) => row("", "down", d.name, d.source + (d.since ? " · since " + ago(d.since) : ""))),
  );
  $("down-count").textContent = state.down.length || "";
  const alerts = $("alerts-list");
  alerts.replaceChildren(
    ...state.alerts.recent.map((a) => {
      const over = a.state === "resolved";
      const li = row(over ? "resolved" : a.severity, over ? "resolved" : a.severity, a.title, a.source + " · " + ago(a.ts));
      li.classList.toggle("over", over);
      return li;
    }),
  );
  $("updated").textContent = "Updated " + new Date(stateAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  const total = Object.values(state.alerts.counts || {}).reduce((a, b) => a + b, 0);
  $("alerts-count").textContent = total || "";

  $("sources").replaceChildren(
    ...Object.values(state.sources).map((s) => {
      const li = document.createElement("li");
      li.className = s.freshness;
      const dot = document.createElement("span");
      dot.className = "dot";
      const text = document.createElement("span");
      const age = s.updated_at ? " · " + ago(s.updated_at) : "";
      text.textContent = s.name + (s.freshness === "current" ? age : " (" + s.freshness + ")" + age);
      li.append(dot, text);
      return li;
    }),
  );
}

function showTokenForm(error) {
  $("token-form").hidden = false;
  $("columns").hidden = true;
  $("forget").hidden = true;
  $("token-error").textContent = error || "";
  setView("gray", "Enter a read-only token to connect.", 0);
  $("token-input").focus();
}

function auth() {
  return { Authorization: "Bearer " + token };
}

async function refresh() {
  if (!token) return;
  try {
    const r = await fetch("/api/v1/state", { headers: auth(), cache: "no-store" });
    if (r.status === 401) return forget("That token was rejected.");
    if (!r.ok) throw new Error("HTTP " + r.status);
    state = await r.json();
    stateAt = Date.now();
    offline = false;
    render();
  } catch {
    offline = true; // never keep showing the last colour once the aggregator cannot be reached
    if (state) render();
    else setView("gray", "Cannot reach the aggregator.", 0);
  }
}

function forget(message) {
  token = null;
  state = null;
  localStorage.removeItem(TOKEN_KEY);
  if (streamAbort) streamAbort.abort();
  showTokenForm(message);
}

// EventSource cannot send an Authorization header, so the stream is read with fetch.
async function listen() {
  if (!token) return;
  streamAbort = new AbortController();
  const headers = auth();
  if (lastEventId) headers["Last-Event-ID"] = lastEventId;
  try {
    const r = await fetch("/api/v1/events", { headers, signal: streamAbort.signal });
    if (r.status === 401) return forget("That token was rejected.");
    if (!r.ok || !r.body) throw new Error("HTTP " + r.status);
    backoff = 1000;
    const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += value;
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const block = buf.slice(0, i);
        buf = buf.slice(i + 2);
        const id = block.split("\n").find((l) => l.startsWith("id: "));
        if (id) {
          lastEventId = id.slice(4);
          refresh();
        }
      }
    }
  } catch (e) {
    if (e.name === "AbortError") return;
  }
  if (!token) return;
  refresh(); // the stream dropped: find out right away whether the aggregator is still there
  setTimeout(listen, backoff);
  backoff = Math.min(backoff * 2, 30000);
}

async function loadLinks() {
  try {
    const r = await fetch("/api/v1/links", { headers: auth(), cache: "no-store" });
    if (!r.ok) return;
    const { links } = await r.json();
    $("links").replaceChildren(
      ...links.map((l) => {
        const a = document.createElement("a");
        a.href = l.url;
        a.textContent = l.name;
        a.rel = "noopener noreferrer";
        a.target = "_blank";
        return a;
      }),
    );
  } catch {
    /* links are optional */
  }
}

function start() {
  $("token-form").hidden = true;
  $("columns").hidden = false;
  $("forget").hidden = false;
  refresh();
  listen();
  loadLinks();
}

$("token-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const candidate = $("token-input").value.trim();
  const r = await fetch("/api/v1/state", { headers: { Authorization: "Bearer " + candidate } }).catch(() => null);
  if (!r) return ($("token-error").textContent = "Cannot reach the aggregator.");
  if (!r.ok) return ($("token-error").textContent = "That token was rejected.");
  token = candidate;
  localStorage.setItem(TOKEN_KEY, token);
  $("token-input").value = "";
  start();
});
$("forget").addEventListener("click", () => forget(""));
// Wall display: double-click the colour band, press "f" or use the footer button to go full screen and back.
// Full screen also keeps the screen awake (Wake Lock), so a wall tablet does not go dark.
let wake = null;
async function keepAwake() {
  if (!("wakeLock" in navigator) || wake || document.visibilityState !== "visible") return;
  try {
    wake = await navigator.wakeLock.request("screen");
    wake.addEventListener("release", () => (wake = null));
  } catch {
    wake = null; // refused (battery saver, no permission): the panel works the same
  }
}
function toggleFullscreen() {
  if (document.fullscreenElement) document.exitFullscreen();
  else document.documentElement.requestFullscreen().catch(() => {});
}
document.addEventListener("fullscreenchange", () => {
  const on = !!document.fullscreenElement;
  $("fullscreen").setAttribute("aria-pressed", String(on));
  $("fullscreen").textContent = on ? "Exit full screen" : "Full screen";
  if (on) keepAwake();
  else if (wake) wake.release().catch(() => {});
});
document.addEventListener("visibilitychange", () => document.fullscreenElement && keepAwake());
document.addEventListener("keydown", (e) => {
  if (e.key === "f" && !e.ctrlKey && !e.metaKey && !e.altKey && !["INPUT", "TEXTAREA"].includes(e.target.tagName)) toggleFullscreen();
});
$("band").addEventListener("dblclick", toggleFullscreen);
$("fullscreen").addEventListener("click", toggleFullscreen);

// Ambient touches for a panel left on all day.
function tickClock() {
  const now = new Date();
  const time = now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if ($("time").textContent !== time) $("time").textContent = time;
  const date = now.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" });
  if ($("date").textContent !== date) $("date").textContent = date;
  document.body.classList.toggle("night", now.getHours() >= 23 || now.getHours() < 7);
}
function nudge() {
  const px = () => Math.round((Math.random() * 2 - 1) * 5) + "px";
  document.documentElement.style.setProperty("--sx", px());
  document.documentElement.style.setProperty("--sy", px());
}
tickClock();
setInterval(tickClock, 5000);
setInterval(nudge, 5 * 60 * 1000);

document.documentElement.dataset.name = document.title;
setInterval(refresh, REFRESH_MS);
setInterval(render, 15000); // relative times and staleness
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
if (token) start();
else showTokenForm("");
