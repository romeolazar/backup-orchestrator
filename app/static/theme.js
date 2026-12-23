/* Theme (system / light / dark) and accent colour. Loaded in <head> so the page never flashes. */
(function () {
  "use strict";
  var root = document.documentElement, mq = matchMedia("(prefers-color-scheme: dark)");
  var PRESETS = { green: "#16A05B", teal: "#10A5A5", blue: "#2F7DE1", purple: "#8B5CF6", orange: "#E8710A", pink: "#E0457B" };

  function toHsl(hex) {
    var r = parseInt(hex.slice(1, 3), 16) / 255, g = parseInt(hex.slice(3, 5), 16) / 255, b = parseInt(hex.slice(5, 7), 16) / 255;
    var mx = Math.max(r, g, b), mn = Math.min(r, g, b), l = (mx + mn) / 2, h = 0, s = 0, d = mx - mn;
    if (d) {
      s = d / (1 - Math.abs(2 * l - 1));
      h = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
      h = (h * 60 + 360) % 360;
    }
    return [h, Math.min(s, 0.9), l];
  }
  var hsl = function (h, s, l) { return "hsl(" + Math.round(h) + "," + Math.round(s * 100) + "%," + Math.round(Math.max(0, Math.min(1, l)) * 100) + "%)"; };

  function logoSvg(h, s) {
    s = Math.max(s, 0.7);
    var b = hsl(h, s, 0.6), m = hsl(h, s, 0.48), d = hsl(h, s, 0.36);
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="100%" height="100%"><defs>' +
      '<radialGradient id="lgbg" cx="35%" cy="28%" r="85%"><stop offset="0" stop-color="' + hsl(h, 0.22, 0.36) + '"/><stop offset=".55" stop-color="' + hsl(h, 0.3, 0.18) + '"/><stop offset="1" stop-color="' + hsl(h, 0.38, 0.09) + '"/></radialGradient>' +
      '<linearGradient id="lgring" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="' + b + '" stop-opacity=".2"/><stop offset=".35" stop-color="' + m + '"/><stop offset="1" stop-color="' + d + '"/></linearGradient>' +
      '<linearGradient id="lgdot" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="' + b + '"/><stop offset="1" stop-color="' + d + '"/></linearGradient>' +
      '<filter id="lgglow" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="4" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>' +
      '<circle cx="128" cy="128" r="122" fill="url(#lgbg)"/><circle cx="128" cy="128" r="121" fill="none" stroke="#fff" stroke-opacity=".08" stroke-width="2"/>' +
      '<g filter="url(#lgglow)"><path d="M115.5 57.1 A72 72 0 1 0 193.3 97.6" fill="none" stroke="url(#lgring)" stroke-width="18"/>' +
      '<polygon points="180.6,70.4 218.7,85.8 167.9,109.4" fill="' + m + '" stroke="' + m + '" stroke-width="4" stroke-linejoin="round"/>' +
      '<circle cx="128" cy="128" r="15" fill="url(#lgdot)"/></g></svg>';
  }

  var T = {
    PRESETS: PRESETS,
    pref: function () { return localStorage.getItem("bo-theme") || "system"; },
    resolved: function () { var p = T.pref(); return p === "system" ? (mq.matches ? "dark" : "light") : p; },
    setPref: function (p) { localStorage.setItem("bo-theme", p); T.apply(); },
    accent: function () { return localStorage.getItem("bo-accent") || "green"; },
    hex: function (a) { return PRESETS[a] || a; },
    setAccent: function (a, neutral, neutralBars) {
      localStorage.setItem("bo-accent", a);
      localStorage.setItem("bo-neutral", neutral ? "1" : "");
      localStorage.setItem("bo-neutral-bars", neutralBars ? "1" : "");
      T.apply();
    },
    apply: function () {
      var mode = T.resolved(), hex = T.hex(T.accent());
      if (!/^#[0-9a-fA-F]{6}$/.test(hex)) hex = PRESETS.green;
      var c = toHsl(hex), h = c[0], s = c[1], l = c[2], v = {};
      if (mode === "dark") {
        var d = Math.max(l, 0.58);
        v = { "--acc": hsl(h, s, d), "--acc2": hsl(h, s, d + 0.08), "--onacc": hsl(h, 50 / 100, 0.08), "--title": hsl(h, s, 0.76),
          "--selbg": hsl(h, Math.min(s, 0.5), 0.16), "--selfg": hsl(h, s, 0.76) };
      } else {
        var a = Math.min(l, 0.35);
        v = { "--acc": hsl(h, s, a), "--acc2": hsl(h, s, a - 0.06), "--onacc": "#fff", "--title": hsl(h, s, Math.min(l, 0.27)),
          "--selbg": hsl(h, Math.min(s, 0.55), 0.93), "--selfg": hsl(h, s, Math.min(l, 0.27)) };
      }
      if (localStorage.getItem("bo-neutral")) v["--title"] = "var(--ink)";
      root.dataset.neutralBars = localStorage.getItem("bo-neutral-bars") ? "1" : "";
      root.dataset.theme = mode; root.dataset.pref = T.pref(); root.style.colorScheme = mode;
      for (var k in v) root.style.setProperty(k, v[k]);
      T.paintLogo(c[0], c[1]);
    },
    paintLogo: function (h, s) {
      var svg = logoSvg(h, s), fav = document.getElementById("favicon");
      if (fav) { fav.type = "image/svg+xml"; fav.href = "data:image/svg+xml," + encodeURIComponent(svg); }
      document.querySelectorAll("[data-logo]").forEach(function (e) { e.innerHTML = svg; });
    },
  };
  mq.addEventListener("change", function () { if (T.pref() === "system") T.apply(); });
  window.BOTheme = T;
  T.apply();
  document.addEventListener("DOMContentLoaded", T.apply);
})();
