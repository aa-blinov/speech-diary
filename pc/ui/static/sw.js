// Minimal service worker: makes the dashboard installable on the home screen.
// Nothing is cached on purpose - the diary is live data and stale rows are worse
// than a short wait.
self.addEventListener('install', (e) => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', () => {});
