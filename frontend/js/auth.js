/* 假實作：僅供 S1 介面使用。真正的 Supabase 登入由 S2 取代本檔。 */
(function () {
  'use strict';
  window.Auth = {
    getToken: function () { return null; },
    isLoggedIn: function () { return false; },
    logout: function () { window.location.assign('/login.html'); }
  };
})();
