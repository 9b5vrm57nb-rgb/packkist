// Packkist service worker: pushmeldingen en een slimme cache.
//  - de pagina zelf: eerst het netwerk (zodat updates meteen binnenkomen), offline uit de cache
//  - kaartdata (.json, ook van de Pokémon TCG API) en iconen: meteen uit de cache, op de achtergrond ververst
//  - kaartfoto's: bewaard op het toestel (eigen cache, hoogstens IMG_MAX stuks), dus de tweede keer meteen zichtbaar
//  - de update-check (?u=) en Supabase: altijd rechtstreeks
const CACHE = 'packkist-v1', IMG = 'packkist-img', IMG_MAX = 1500;
const IMG_HOSTS = /^(tcgplayer-cdn\.tcgplayer\.com|cards\.scryfall\.io|images\.pokemontcg\.io|cards\.lorcast\.io|assets\.tcgdex\.net|svgs\.scryfall\.io|legendstory-production-s3-public\.s3\.amazonaws\.com)$/;
let imgPuts = 0;
async function imgTrim(c){ const ks = await c.keys(); for (let k = 0; k < ks.length - IMG_MAX; k++) await c.delete(ks[k]); }

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k !== CACHE && k !== IMG) await caches.delete(k);
  await self.clients.claim();
})()));

const isData = url => url.origin === self.location.origin && /\.(json|png)$/.test(url.pathname)
  || url.hostname === 'api.pokemontcg.io';
const isPage = (req, url) => req.mode === 'navigate' || (url.origin === self.location.origin && /\/(index\.html)?$/.test(url.pathname));

self.addEventListener('fetch', e => {
  const req = e.request; if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.searchParams.has('u') || req.cache === 'no-store') return;   // update-check: altijd vers
  if (isPage(req, url)) {
    e.respondWith((async () => {
      const c = await caches.open(CACHE), key = url.origin + url.pathname, hit = await c.match(key);
      const fresh = fetch(req).then(res => { if (res.ok) c.put(key, res.clone()); return res; }).catch(() => null);
      // meteen openen uit de cache (snel, ook met slecht bereik); de nieuwe versie staat klaar bij de volgende start.
      // Na 'vernieuwen' (?v=) of zonder cache: wachten op de server.
      // eerst even op de nieuwste versie wachten (hoogstens 2,5 s), zodat de app nooit met een oude versie opstart; bij slecht bereik de versie uit de cache
      if (hit && !url.searchParams.has('v')) { e.waitUntil(fresh); return (await Promise.race([fresh, new Promise(r => setTimeout(r, 2500))])) || hit; }
      return (await fresh) || hit || (await caches.match(self.registration.scope + 'index.html')) || Response.error();
    })());
    return;
  }
  if (IMG_HOSTS.test(url.hostname) && req.destination === 'image') {
    e.respondWith((async () => {
      const c = await caches.open(IMG), hit = await c.match(url.href);
      if (hit) return hit;
      let res = await fetch(url.href, {mode:'cors', credentials:'omit'}).catch(() => null);   // met CORS: klein in de cache
      if (!res || !res.ok) res = await fetch(req).catch(() => null);
      if (res && (res.ok || res.type === 'opaque')){ const cp = res.clone(); e.waitUntil(c.put(url.href, cp).then(() => { if (++imgPuts % 50 === 0) return imgTrim(c); }).catch(() => {})); }
      return res || Response.error();
    })());
    return;
  }
  if (isData(url)) {
    e.respondWith((async () => {
      const c = await caches.open(CACHE), hit = await c.match(req);
      const fresh = fetch(req).then(res => { if (res.ok) c.put(req, res.clone()); return res; }).catch(() => null);
      if (hit) { e.waitUntil(fresh); return hit; }
      return (await fresh) || Response.error();
    })());
  }
});

self.addEventListener('push', e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch { d = {body: e.data ? e.data.text() : ''}; }
  e.waitUntil(self.registration.showNotification(d.title || 'Packkist', {
    body: d.body || '', icon: 'icon-192.png', badge: 'icon-192.png', tag: d.tag || 'packkist', data: {url: d.url || './index.html'}
  }));
});
self.addEventListener('notificationclick', e => {
  e.notification.close();
  const url = new URL((e.notification.data && e.notification.data.url) || './index.html', self.registration.scope).href;
  e.waitUntil(clients.matchAll({type: 'window', includeUncontrolled: true}).then(cs => {
    for (const c of cs) if (c.url.startsWith(self.registration.scope)) { c.navigate(url).catch(() => {}); return c.focus(); }
    return clients.openWindow(url);
  }));
});
