// Service worker de MiTube: guarda solo la interfaz (HTML, CSS, JS e iconos) para poder
// abrir la app sin conexión. Nunca atiende /api: ni audio, ni video, ni datos de la cuenta.
// El servidor escribe aquí la versión y la lista de archivos (server/estaticos.py).
const VERSION = '__VERSION__';
const INTERFAZ = ['__INTERFAZ__'];
const CACHE = `mitube-${VERSION}`;

self.addEventListener('install', (e) => {
  e.waitUntil((async () => {
    const cache = await caches.open(CACHE);
    // 'reload': directo del servidor, sin pasar por la caché del navegador
    await cache.addAll(INTERFAZ.map((url) => new Request(url, { cache: 'reload' })));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (e) => {
  e.waitUntil((async () => {
    for (const nombre of await caches.keys()) {
      if (nombre.startsWith('mitube-') && nombre !== CACHE) await caches.delete(nombre);
    }
    await self.clients.claim();
    for (const c of await self.clients.matchAll({ type: 'window' })) c.postMessage({ version: VERSION });
  })());
});

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin || url.pathname.startsWith('/api/')) return;
  if (e.request.mode === 'navigate' && url.pathname === '/') e.respondWith(pagina(e.request));
  else if (url.pathname.startsWith('/v/') || url.pathname.startsWith('/icons/')) e.respondWith(guardado(e.request));
});

// La página se pide siempre al servidor: así una versión nueva llega al recargar.
// La copia guardada solo se usa sin conexión o si el servidor no responde.
async function pagina(request) {
  try {
    const res = await fetch(request);
    if (res.status < 500) return res;
  } catch { /* sin conexión */ }
  return (await caches.match('/')) || Response.error();
}

async function guardado(request) {
  return (await caches.match(request)) || fetch(request);
}
