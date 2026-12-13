/* 彼夫有責戰情室 PWA service worker（2026-12-13）
 * 原則：網路優先 —— 有網路一律拿最新戰報，只有斷線時才退回上次快取。
 * 戰報 JSON 帶 ?t= 防快取參數，快取時去掉查詢字串，離線才找得到。
 * 改這支檔案時把 VERSION 加一，舊快取會在新版啟用時清掉。
 */
const VERSION = 'warroom-v1';
const PAGE_CACHE = VERSION + '-pages';
const CDN_CACHE = VERSION + '-cdn';

const SHELL = [
  './', './index.html', './grace.html', './warroom.html', './mengong.html',
  './pwa/pwa.js', './pwa/manifest.webmanifest',
  './pwa/icon-192.png', './pwa/icon-512.png', './pwa/apple-touch-icon.png'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(PAGE_CACHE).then((cache) =>
      // 單檔失敗不擋安裝（例如某頁日後下架）
      Promise.all(SHELL.map((url) => cache.add(url).catch(() => null)))
    ).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => !k.startsWith(VERSION)).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

function stripSearch(url) {
  const u = new URL(url);
  u.search = '';
  u.hash = '';
  return u.toString();
}

async function networkFirst(request) {
  const cache = await caches.open(PAGE_CACHE);
  const key = stripSearch(request.url);
  try {
    const response = await fetch(request);
    if (response.ok) cache.put(key, response.clone());
    return response;
  } catch (err) {
    const cached = await cache.match(key);
    if (cached) return cached;
    if (request.mode === 'navigate') {
      const home = await cache.match(new URL('./index.html', self.registration.scope).toString());
      if (home) return home;
    }
    throw err;
  }
}

async function staleWhileRevalidate(request) {
  const cache = await caches.open(CDN_CACHE);
  const cached = await cache.match(request);
  const refresh = fetch(request).then((response) => {
    if (response.ok || response.type === 'opaque') cache.put(request, response.clone());
    return response;
  }).catch(() => cached);
  return cached || refresh;
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin === self.location.origin) {
    event.respondWith(networkFirst(request));
  } else if (/fonts\.(googleapis|gstatic)\.com|cdn\.jsdelivr\.net|cdnjs\.cloudflare\.com|unpkg\.com|cdn\.tailwindcss\.com/.test(url.hostname)) {
    // 字型與前端函式庫：先用快取、背景更新，離線也能正常排版
    event.respondWith(staleWhileRevalidate(request));
  }
  // 其他外部請求（行情 API 等）不攔截
});
