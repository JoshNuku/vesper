/* Keeps a copy of the app itself for offline use, and shows notifications.
   API replies are private, so they are never stored here. */
const CACHE = 'vesper-1';
const APP = ['/', '/style.css', '/safe.js', '/titles.js', '/ui.js', '/notify.js', '/app.js', '/manifest.webmanifest', '/images/icon-192.png',
  '/about', '/terms', '/privacy', '/page.js', '/images/logo.svg'];
const LIBRARIES = ['https://www.gstatic.com', 'https://fonts.gstatic.com', 'https://fonts.googleapis.com'];
const SLOW_MS = 4000;

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(APP)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(caches.keys()
    .then(names => Promise.all(names.filter(n => n !== CACHE).map(n => caches.delete(n))))
    .then(() => self.clients.claim()));
});

/* The newest version if the server answers in time, otherwise our copy. The
   host sleeps when idle and can take half a minute to wake up. */
async function appFile(request, key) {
  const cache = await caches.open(CACHE);
  const saved = await cache.match(key);
  const fresh = fetch(request).then(res => {
    if (res.ok) cache.put(key, res.clone());
    return res;
  });
  if (!saved) return fresh;
  const tooSlow = new Promise(resolve => setTimeout(resolve, SLOW_MS, saved));
  return Promise.race([fresh, tooSlow]).catch(() => saved);
}

/* Fonts and the sign-in library have versioned addresses, so one copy lasts. */
async function library(url) {
  const cache = await caches.open(CACHE);
  const saved = await cache.match(url);
  if (saved) return saved;
  const res = await fetch(url, { mode: 'cors', credentials: 'omit' });
  if (res.ok) cache.put(url, res.clone());
  return res;
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== 'GET') return;
  if (LIBRARIES.includes(url.origin)) {
    event.respondWith(library(request.url));
  } else if (url.origin === self.location.origin && APP.includes(url.pathname)) {
    event.respondWith(appFile(request, url.pathname));
  }
});

self.addEventListener('push', (event) => {
  const alert = event.data ? event.data.json() : {};
  event.waitUntil(Promise.all([
    self.registration.showNotification(alert.title || 'Vesper', {
      body: alert.body || '',
      icon: '/images/icon-192.png',
      badge: '/images/badge-96.png',
      data: { url: alert.url || '/' }
    }),
    self.clients.matchAll({ type: 'window' }).then(pages => pages.forEach(p => p.postMessage({ type: 'alert' })))
  ]));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const url = new URL(event.notification.data.url, self.location.origin);
  if (url.origin !== self.location.origin) return;
  event.waitUntil((async () => {
    const [page] = await self.clients.matchAll({ type: 'window' });
    if (!page) return self.clients.openWindow(url.href);
    await page.focus().catch(() => {});
    page.postMessage({ type: 'open', url: url.pathname + url.search });
  })());
});
