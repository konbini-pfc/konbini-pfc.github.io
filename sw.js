/* オフラインでも開けるようにするための仕組み（Service Worker）。
   いつも最新を優先して取りに行き、電波が無いときだけ保存しておいた分を使う */
const CACHE = 'pfcm-v1';
const SHELL = ['./', 'index.html', 'data/products.json', 'manifest.webmanifest', 'icons/icon-192.png',
  'pages/about.html', 'pages/privacy.html', 'pages/base.css'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  const font = /fonts\.(googleapis|gstatic)\.com$/.test(url.hostname);
  if (url.origin !== location.origin && !font) return;
  if (font) { // フォントは変わらないので保存分を優先
    e.respondWith(caches.match(req).then(hit => hit || fetch(req).then(res => {
      const copy = res.clone(); caches.open(CACHE).then(c => c.put(req, copy)); return res;
    })));
    return;
  }
  // 同じサイトのファイルは最新を優先（商品データの週次更新をすぐ反映）
  e.respondWith(fetch(req).then(res => {
    if (res.ok) { const copy = res.clone(); caches.open(CACHE).then(c => c.put(req, copy)); }
    return res;
  }).catch(() => caches.match(req, {ignoreSearch: true}).then(hit => {
    if (hit) return hit;
    // 特集ページ（/guide/）は、保存分が無ければ検索画面を代わりに出さない（相対パスが崩れるため）
    if (url.pathname.startsWith('/guide/')) return Response.error();
    return caches.match('index.html');
  })));
});
