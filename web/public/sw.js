// Visaly service worker: the app shell works offline-first; data (/api) always goes to the Mac.
const SHELL = "visaly-shell-v1";
self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(["/", "/manifest.webmanifest", "/icon.svg"])));
  self.skipWaiting();
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== SHELL).map((k) => caches.delete(k)))));
  self.clients.claim();
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api")) return;
  if (url.pathname.startsWith("/assets/")) {
    // content-hashed files never change: cache first
    e.respondWith(caches.match(e.request).then((hit) => hit || fetch(e.request).then((res) => {
      const copy = res.clone(); caches.open(SHELL).then((c) => c.put(e.request, copy)); return res;
    })));
    return;
  }
  // pages: network first, fall back to the cached shell when the Mac's server is off
  e.respondWith(fetch(e.request).then((res) => {
    if (e.request.mode === "navigate") { const copy = res.clone(); caches.open(SHELL).then((c) => c.put("/", copy)); }
    return res;
  }).catch(() => caches.match(e.request).then((hit) => hit || caches.match("/"))));
});
