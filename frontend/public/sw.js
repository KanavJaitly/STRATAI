// Keeps StratAI usable without a connection (2026-12-29): the app itself, and the last copy of the few answers a scout
// needs at a field without Wi-Fi. Anything else still needs the server, so nothing else can look current when it is not.
//
// A saved answer is used only when the server cannot be reached (or stays silent for WAIT_MS), and carries the time it
// was saved, which the app shows (src/components/SavedCopyNotice.tsx). The app deletes the saved answers at sign-in and
// sign-out (src/api/savedCopies.ts), because a phone can be shared.

const SHELL = 'stratai-shell'
const DATA = 'stratai-data'
const WAIT_MS = 12000
const SAVED_AT = 'X-StratAI-Saved-At'
const LOGO = /^\/teams\/\d+\/logo[\w-]*\.png$/
const KEPT = [
  /^\/api\/auth\/session$/, /^\/api\/workspace\/team-events$/, /^\/api\/workspace\/scouting\/(forms|assignments|reports|pits)$/,
  /^\/api\/events\/[^/]+\/(matches|teams)$/, /^\/api\/explorer\/seasons\/\d+\/events$/,
]

async function keepShell(response) {
  const cache = await caches.open(SHELL)
  const html = await response.clone().text()
  const assets = [...html.matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g)].map((m) => m[1])
  if (assets.length === 0) return // not the app's page
  await Promise.all(assets.map(async (path) => { if (!(await cache.match(path))) await cache.add(path) }))
  await cache.put('/', response) // only once its files are there, so a saved page can always start
  for (const request of await cache.keys()) {
    const { pathname } = new URL(request.url)
    if (pathname.startsWith('/assets/') && !assets.includes(pathname)) await cache.delete(request)
  }
}

self.addEventListener('install', (event) => {
  event.waitUntil(fetch('/', { cache: 'no-cache' }).then((r) => (r.ok ? keepShell(r) : undefined)).then(() => self.skipWaiting()))
})
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()))

/** The app's files, whose names change with their content, and the team's logo: from the device once they are there. */
async function appFile(event) {
  const saved = await caches.match(event.request, { cacheName: SHELL })
  if (saved) return saved
  const response = await fetch(event.request)
  if (response.ok && LOGO.test(new URL(event.request.url).pathname)) {
    const copy = response.clone()
    event.waitUntil(caches.open(SHELL).then((cache) => cache.put(event.request, copy)).catch(() => undefined))
  }
  return response
}

/** The network's answer, or `saved` when there is one and the network fails or takes longer than WAIT_MS. */
function networkFirst(live, saved) {
  if (!saved) return live
  return new Promise((resolve) => {
    const timer = setTimeout(() => resolve(saved), WAIT_MS)
    live.then((response) => { clearTimeout(timer); resolve(response.status >= 502 ? saved : response) },
      () => { clearTimeout(timer); resolve(saved) })
  })
}

async function page(event) {
  const saved = await caches.match('/', { cacheName: SHELL })
  const live = fetch(event.request).then((response) => {
    if (response.ok) event.waitUntil(keepShell(response.clone()).catch(() => undefined))
    return response
  })
  return networkFirst(live, saved)
}

async function data(event) {
  const cache = await caches.open(DATA)
  const saved = await cache.match(event.request)
  const live = fetch(event.request).then((response) => {
    if (response.ok) {
      const headers = new Headers(response.headers)
      headers.set(SAVED_AT, new Date().toISOString())
      event.waitUntil(response.clone().blob().then((body) => cache.put(event.request, new Response(body, { headers })))
        .catch(() => undefined))
    }
    return response
  })
  return networkFirst(live, saved)
}

self.addEventListener('fetch', (event) => {
  const { request } = event
  const url = new URL(request.url)
  if (request.method !== 'GET' || url.origin !== self.location.origin) return
  if (request.mode === 'navigate') event.respondWith(page(event))
  else if (url.pathname.startsWith('/assets/') || LOGO.test(url.pathname)) event.respondWith(appFile(event))
  else if (KEPT.some((path) => path.test(url.pathname))) event.respondWith(data(event))
})
