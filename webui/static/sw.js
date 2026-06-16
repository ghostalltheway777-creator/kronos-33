// Minimal service worker — kræves for PWA-installation + push-notifikationer.
// Network-first: Kronos er live data (WebSocket), så vi cacher ikke aggressivt.
// VERSION bumpes når frontend ændres, så en gammel (evt. cache-first) worker
// tvinges ud og ikke serverer forældet kode på mobilen.
const VERSION = "kronos-v3-2026-06-14";

self.addEventListener("install", (e) => self.skipWaiting());

self.addEventListener("activate", (e) => e.waitUntil((async () => {
  // Ryd ALLE gamle caches — så en tidligere version aldrig kan servere
  // forældet index.html/JS, der fik appen til at hænge på "Afbrudt".
  const keys = await caches.keys();
  await Promise.all(keys.map((k) => caches.delete(k)));
  await self.clients.claim();
})()));

self.addEventListener("fetch", (e) => {
  // Altid frisk fra nettet; kun hvis nettet er HELT nede falder vi tilbage til cache.
  e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});

// Push-notifikationer — virker selv når appen er lukket
self.addEventListener("push", (e) => {
  let data = { title: "Kronos 33", body: "" };
  try { data = e.data.json(); } catch (err) {}
  e.waitUntil(self.registration.showNotification(data.title, {
    body: data.body,
    icon: "/static/icon-192.png",
    badge: "/static/icon-192.png",
    vibrate: [200, 100, 200],
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  e.waitUntil(clients.matchAll({ type: "window" }).then((list) => {
    for (const c of list) { if ("focus" in c) return c.focus(); }
    return clients.openWindow("/");
  }));
});
