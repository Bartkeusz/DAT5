/* Łowca Cen - service worker: push notifications + static asset cache.
   API responses are never cached: prices must always come from the network. */

const CACHE = 'lowca-cen-v1';
const STATIC_ASSETS = [
  '/',
  '/static/app.js',
  '/static/style.css',
  '/manifest.json',
  '/static/icons/icon-180.png',
  '/static/icons/icon-192.png',
  '/static/icons/icon-512.png',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(STATIC_ASSETS)).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== 'GET' || url.origin !== self.location.origin) return;

  // Always network for the API - stale prices would be worse than no prices.
  if (url.pathname.startsWith('/api/')) return;

  // Static assets: cache first, refresh in the background.
  event.respondWith(
    caches.match(event.request).then((cached) => {
      const network = fetch(event.request)
        .then((response) => {
          if (response && response.status === 200) {
            const copy = response.clone();
            caches.open(CACHE).then((cache) => cache.put(event.request, copy));
          }
          return response;
        })
        .catch(() => cached);
      return cached || network;
    })
  );
});

/* --------------------------------------------------------------- push */
self.addEventListener('push', (event) => {
  let payload = {};
  try {
    payload = event.data ? event.data.json() : {};
  } catch (error) {
    payload = { title: 'Łowca Cen', body: event.data ? event.data.text() : '' };
  }

  const title = payload.title || '🔥 Łowca Cen';
  const options = {
    body: payload.body || '',
    icon: '/static/icons/icon-192.png',
    badge: '/static/icons/icon-192.png',
    tag: payload.tag || 'lowca-cen',
    renotify: true,
    data: { url: payload.url || '/' },
    actions: [{ action: 'open', title: 'Otwórz ofertę' }],
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const target = (event.notification.data && event.notification.data.url) || '/';
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clientList) => {
      // Reuse an open window when the notification points back at the app.
      const sameOrigin = target.startsWith('/') || target.startsWith(self.location.origin);
      if (sameOrigin) {
        for (const client of clientList) {
          if ('focus' in client) return client.focus();
        }
      }
      return self.clients.openWindow(target);
    })
  );
});
