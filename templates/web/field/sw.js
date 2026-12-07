{% load static %}/* GTM Field service worker (scope /field/).
 * Phase 4: makes the app installable, caches the app shell, and keeps the last copy of each
 * field page for when there is no signal. Queuing updates offline comes in Phase 6. */
"use strict";

const VERSION = "v1";
const STATIC_CACHE = "gtm-field-static-" + VERSION;
const PAGE_CACHE = "gtm-field-pages";  // cleared by the login page after logout
const OFFLINE_URL = "{% url 'web:field-offline' %}";
const STATIC_PREFIX = "{% get_static_prefix %}";
const PRECACHE = [
  OFFLINE_URL,
  "{% static 'css/app.css' %}",
  "{% static 'js/app.js' %}",
  "{% static 'icons/icon-192.png' %}",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(STATIC_CACHE).then((cache) => cache.addAll(PRECACHE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys
        .filter((k) => k.startsWith("gtm-field-static-") && k !== STATIC_CACHE)
        .map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;  // updates always go to the server
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Field pages: try the network first, keep a copy, fall back to the copy when offline.
  if (request.mode === "navigate" && url.pathname.startsWith("/field/")) {
    event.respondWith(
      fetch(request).then((response) => {
        if (response.ok && !response.redirected) {
          const copy = response.clone();
          caches.open(PAGE_CACHE).then((cache) => cache.put(request, copy));
        }
        return response;
      }).catch(() => caches.match(request).then((cached) => cached || caches.match(OFFLINE_URL)))
    );
    return;
  }

  // CSS, JS and icons: serve from cache, fetch and keep if missing.
  if (url.pathname.startsWith(STATIC_PREFIX)) {
    event.respondWith(
      caches.match(request).then((cached) => cached || fetch(request).then((response) => {
        if (response.ok) {
          const copy = response.clone();
          caches.open(STATIC_CACHE).then((cache) => cache.put(request, copy));
        }
        return response;
      }))
    );
  }
});
