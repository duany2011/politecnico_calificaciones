/* PWA v1: solo se guardan recursos PÚBLICOS. Nunca caché de calificaciones,
   pantallas de usuarios, sesión, API, fotos personales ni respuestas de formularios. */
const CACHE_NAME = "plinio-publico-v1";
const PUBLIC_ASSETS = [
  "/static/css/style.css",
  "/static/img/logo_institucional.png",
  "/static/pwa/icon-192.png",
  "/static/pwa/icon-512.png",
  "/static/pwa/icon-maskable-512.png",
  "/static/pwa/install.js",
  "/static/pwa/offline.html"
];
const PUBLIC_PATHS = new Set(PUBLIC_ASSETS);

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => cache.addAll(PUBLIC_ASSETS))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(
      keys.filter((key) => key.startsWith("plinio-publico-") && key !== CACHE_NAME)
        .map((key) => caches.delete(key))
    )).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // Jamás guardar el contenido de páginas autenticadas. Sin conexión,
  // ofrecer únicamente una página genérica, sin información personal.
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req).catch(async () =>
        (await caches.match("/static/pwa/offline.html")) ||
        new Response("Sin conexión. Conéctate para consultar calificaciones.", {
          status: 503, headers: { "Content-Type": "text/plain; charset=utf-8" }
        })
      )
    );
    return;
  }

  // Lista explícita: no se permite caché de ninguna otra URL.
  if (!PUBLIC_PATHS.has(url.pathname)) return;
  event.respondWith(
    caches.match(req).then((cached) => cached || fetch(req))
  );
});
