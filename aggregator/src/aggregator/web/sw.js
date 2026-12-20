"use strict";
// Caches only the static shell so the page opens offline. The API is never cached or answered from here.
const SHELL = "shell-v4"; // bump when the panel files change, so an old copy is dropped
const FILES = ["/", "/static/app.js", "/static/style.css", "/static/icon-192.png"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(SHELL).then((c) => c.addAll(FILES)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== SHELL).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/")) {
    return; // the browser handles it: nothing from the API is ever stored
  }
  event.respondWith(fetch(event.request).catch(() => caches.match(event.request)));
});
