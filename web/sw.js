/* Keeps a copy of the app itself for offline use, and shows notifications.
   API replies are private, so they are never stored here. */
const CACHE = 'vesper-__VERSION__'; // the server fills this in, and it changes with every update
const APP = ['/', '/style.css', '/safe.js', '/titles.js', '/ui.js', '/notify.js', '/social.js', '/watched.js', '/admin.js', '/app.js', '/manifest.webmanifest', '/images/icon-192.png',
  '/about', '/terms', '/privacy', '/page.js', '/images/logo.svg'];
const LIBRARIES = ['https://fonts.gstatic.com', 'https://fonts.googleapis.com'];

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(APP)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(caches.keys()
    .then(names => Promise.all(names.filter(n => n !== CACHE).map(n => caches.delete(n))))
    .then(() => self.clients.claim()));
});

/* Our own copy straight away, because the host can take a minute to wake up.
   Every update has a new version above, so the browser fetches the whole set
   again in the background and the next visit uses it. */
async function appFile(key) {
  const cache = await caches.open(CACHE);
  const saved = await cache.match(key);
  if (saved) return saved;
  const fresh = await fetch(key);
  if (fresh.ok) cache.put(key, fresh.clone());
  return fresh;
}

/* Fonts have versioned addresses, so one copy lasts. */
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
  } else if (url.origin === self.location.origin && (APP.includes(url.pathname) || url.pathname.startsWith('/images/avatars/'))) {
    event.respondWith(appFile(url.pathname));
  } else if (url.origin === self.location.origin && /^\/(t|join)\//.test(url.pathname)) {
    event.respondWith(appFile('/')); // shared links open the app, which reads the address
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
