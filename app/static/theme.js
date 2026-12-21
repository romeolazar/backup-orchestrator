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

  var T = {
    PRESETS: PRESETS,
    pref: function () { return localStorage.getItem("bo-theme") || "system"; },
    resolved: function () { var p = T.pref(); return p === "system" ? (mq.matches ? "dark" : "light") : p; },
    setPref: function (p) { localStorage.setItem("bo-theme", p); T.apply(); },
    accent: function () { return localStorage.getItem("bo-accent") || "green"; },
    hex: function (a) { return PRESETS[a] || a; },
    setAccent: function (a, neutral) {
      localStorage.setItem("bo-accent", a);
      localStorage.setItem("bo-neutral", neutral ? "1" : "");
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
      root.dataset.theme = mode; root.dataset.pref = T.pref(); root.style.colorScheme = mode;
      for (var k in v) root.style.setProperty(k, v[k]);
    },
  };
  mq.addEventListener("change", function () { if (T.pref() === "system") T.apply(); });
  window.BOTheme = T;
  T.apply();
})();
