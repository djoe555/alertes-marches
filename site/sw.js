// Ancien service worker de l'adresse principale : l'appli est maintenant dans /app/.
// Celui-ci se désinstalle tout seul pour que le site public soit toujours à jour.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.registration.unregister().then(() => self.clients.matchAll()).then(cs => cs.forEach(c => c.navigate(c.url)))));
