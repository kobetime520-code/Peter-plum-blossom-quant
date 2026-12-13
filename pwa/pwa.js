/* 彼夫有責戰情室 PWA 掛載（2026-12-13）：註冊 service worker＋離線提示。
 * 四個頁面共用這一支；頁面本身的資料邏輯不受影響。 */
(function () {
  if ('serviceWorker' in navigator && location.protocol !== 'file:') {
    var swUrl = new URL('../sw.js', document.currentScript ? document.currentScript.src : location.href);
    window.addEventListener('load', function () {
      navigator.serviceWorker.register(swUrl.href, { scope: new URL('./', swUrl).href })
        .catch(function (e) { console.warn('[PWA] service worker 註冊失敗', e); });
    });
  }

  var pill;
  function showOffline(off) {
    if (!pill) {
      pill = document.createElement('div');
      pill.id = 'pwa-offline';
      pill.setAttribute('role', 'status');
      pill.textContent = '📴 離線中・顯示上次載入的戰報';
      pill.style.cssText = 'position:fixed;left:50%;bottom:calc(16px + env(safe-area-inset-bottom));' +
        'transform:translateX(-50%);z-index:99999;padding:8px 16px;border-radius:999px;' +
        'background:#0b2a4a;color:#fff;font:600 14px/1.4 "Noto Sans TC",system-ui,sans-serif;' +
        'box-shadow:0 6px 20px rgba(0,0,0,.35);border:1px solid rgba(255,255,255,.25);display:none';
      document.body.appendChild(pill);
    }
    pill.style.display = off ? 'block' : 'none';
  }
  function sync() { if (document.body) showOffline(!navigator.onLine); }
  window.addEventListener('online', sync);
  window.addEventListener('offline', sync);
  document.addEventListener('DOMContentLoaded', sync);
})();
