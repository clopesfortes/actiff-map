// Service worker ACTIFF : rend le site installable et ouvrable même sans connexion.
// Il ne met jamais en cache les données (Supabase) ni les tuiles de la carte.
const VERSION = "actiff-v3";
const SHELL = ["./", "mentions.html", "a-propos.html", "a-propos.css", "fonts/lora-latin-600-normal.woff2", "fonts/lora-latin-700-normal.woff2", "fonts/inter-latin-400-normal.woff2", "fonts/inter-latin-600-normal.woff2", "manifest.json", "icons/icon-192.png"];
const LIBS = [
  "https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css",
  "https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js",
  "https://cdnjs.cloudflare.com/ajax/libs/leaflet.markercluster/1.5.3/MarkerCluster.min.css",
  "https://cdnjs.cloudflare.com/ajax/libs/leaflet.markercluster/1.5.3/MarkerCluster.Default.min.css",
  "https://cdnjs.cloudflare.com/ajax/libs/leaflet.markercluster/1.5.3/leaflet.markercluster.min.js"
];
const remember = (req, res) => { if (res && res.ok) { const copy = res.clone(); caches.open(VERSION).then(c => c.put(req, copy)); } return res; };

self.addEventListener("install", e => {
  e.waitUntil(caches.open(VERSION).then(async c => {
    await Promise.all(SHELL.concat(LIBS).map(u => c.add(u).catch(() => {})));
  }).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== VERSION).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin === self.location.origin) {            // notre site : réseau d'abord, cache en secours
    e.respondWith(fetch(req).then(res => remember(req, res)).catch(() => caches.match(req).then(r => r || caches.match("./"))));
  } else if (url.hostname === "cdnjs.cloudflare.com") { // bibliothèques de la carte : cache d'abord
    e.respondWith(caches.match(req).then(r => r || fetch(req).then(res => remember(req, res))));
  }                                                     // le reste (données, tuiles) : aucune interception
});
