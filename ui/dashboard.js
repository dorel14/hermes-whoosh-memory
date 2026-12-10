(function () {
  "use strict";
  // Onglet « Whoosh Memory » de l'ancien dashboard (`hermes dashboard`, déprécié par Hermes) :
  // IIFE sur window.__HERMES_PLUGIN_SDK__, sans étape de build. Fichier généré par
  // scripts/build_ui.py à partir de ui/dashboard.js et ui/core.js : ne pas l'éditer.
  var SDK = window.__HERMES_PLUGIN_SDK__;
  if (!SDK || !window.__HERMES_PLUGINS__) return;

  var BASE = "/api/plugins/whoosh-memory";
  var React = SDK.React;
  var C = SDK.components || {};
  var Button = C.Button || "button";

  /*@@I18N@@*/

  /*@@CORE@@*/

  var ui = createWhooshMemoryUI({
    React: React,
    h: React.createElement,
    messages: WM_EN,
    // L'ancien dashboard n'expose pas sa langue : celle du navigateur.
    useLang: function () {
      return navigator.language || document.documentElement.lang || "en";
    },
    components: {
      Card: C.Card || "div",
      CardHeader: C.CardHeader || "div",
      CardTitle: C.CardTitle || "h3",
      CardContent: C.CardContent || "div",
      Badge: C.Badge || "span"
    },
    button: function (props, active, children) {
      var p = Object.assign({}, props);
      if (active) p.className = ((p.className || "") + " ring-2 ring-primary").trim();
      return React.createElement(Button, p, children);
    },
    api: function (path, method, body) {
      var init = { method: method || "GET" };
      if (body !== undefined) {
        init.body = JSON.stringify(body);
        init.headers = { "Content-Type": "application/json" };
      }
      return SDK.fetchJSON(BASE + path, init);
    },
    thumb: function (path) {
      var fetcher = SDK.authedFetch || SDK.fetch;
      if (!fetcher) return Promise.resolve(null);
      return fetcher(BASE + "/thumb?path=" + encodeURIComponent(path))
        .then(function (r) { return r.ok ? r.blob() : null; })
        .then(function (b) {
          if (!b) return null;
          var url = URL.createObjectURL(b);
          return { url: url, release: function () { URL.revokeObjectURL(url); } };
        });
    },
    confirm: function (text) { return window.confirm(text); },
    later: function (fn) { setTimeout(fn, 50); },
    onProgress: function () { return function () {}; },
    pollActive: 1500,
    pollIdle: 10000,
    liveText: "Mise à jour toutes les 1,5 s pendant un travail.",
    settingsWhere: "la section « Réglages » de cet onglet",
    inlineSettings: true,
    openSettings: null
  });

  window.__HERMES_PLUGINS__.register("whoosh-memory", ui.Page);
})();
