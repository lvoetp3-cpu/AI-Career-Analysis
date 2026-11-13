/* js/s2-common.js — S2 各頁共用：頁首登入狀態、需登入的連結、next 參數驗證。
   只用 textContent 與屬性設定（不插入 HTML 字串）。 */
(function () {
  'use strict';
  // 必須與後端 backend/app/services/s2/privacy.py 的 PRIVACY_VERSION 相同（測試會比對）。
  var PRIVACY_VERSION = '2026-11-12';

  function safeNext(raw, fallback) {
    // 只接受同資料夾的 xxx.html，避免被導去外部網址。
    return /^[a-z_]+\.html$/.test(raw || '') ? raw : fallback;
  }
  function param(name) { return new URLSearchParams(location.search).get(name); }

  function applyHeaderState() {
    var loggedIn = window.Auth && Auth.isLoggedIn();
    document.querySelectorAll('[data-auth="in"]').forEach(function (el) { el.hidden = !loggedIn; });
    document.querySelectorAll('[data-auth="out"]').forEach(function (el) { el.hidden = !!loggedIn; });
    document.querySelectorAll('[data-requires-login]').forEach(function (a) {
      if (!loggedIn) a.setAttribute('href', 'login.html?next=' + encodeURIComponent((a.getAttribute('href') || '').split('?')[0]));
    });
  }

  document.addEventListener('click', function (e) {
    var t = e.target.closest && e.target.closest('[data-action="logout"]');
    if (t) { e.preventDefault(); Auth.logout(); }
  });

  window.S2 = { PRIVACY_VERSION: PRIVACY_VERSION, safeNext: safeNext, param: param };
  if (window.Auth) Auth.ready.then(applyHeaderState);
})();
