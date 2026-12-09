// Before the first paint: wear the theme the app wore last time (lib/theme.ts keeps it in
// localStorage as "gary.theme"), so a light theme never flashes dark while the app starts.
// A plain script loaded from index.html (the web UI's Content-Security-Policy allows no inline
// script). Only known variable names with plain values are set, and only on the root element:
// the same checks as VAR_NAME and VAR_VALUE in lib/theme.ts. Anything else, nothing happens and
// the stylesheet's own default theme shows.
(function () {
  try {
    var raw = localStorage.getItem("gary.theme");
    if (!raw) return;
    var stored = JSON.parse(raw);
    if (!stored || stored.v !== 1 || typeof stored.vars !== "object" || stored.vars === null) return;
    var name = /^--[a-z][a-z0-9-]{0,40}$/;
    var value = /^(#[0-9a-f]{6}|\d{1,3}, \d{1,3}, \d{1,3}|\d{1,3}(\.\d{1,3})?(px)?|var\(--[a-z][a-z-]{0,20}\))$/;
    var root = document.documentElement;
    var keys = Object.keys(stored.vars);
    for (var i = 0; i < keys.length; i++) {
      var v = stored.vars[keys[i]];
      if (name.test(keys[i]) && typeof v === "string" && value.test(v)) root.style.setProperty(keys[i], v);
    }
    var scheme = stored.scheme === "light" ? "light" : "dark";
    root.style.setProperty("color-scheme", scheme);
    var metas = document.getElementsByTagName("meta");
    for (var j = 0; j < metas.length; j++) {
      if (metas[j].name === "color-scheme") metas[j].content = scheme;
      if (metas[j].name === "theme-color" && /^#[0-9a-f]{6}$/.test(stored.bg)) metas[j].content = stored.bg;
    }
  } catch (e) {
    // no storage, or a broken entry: the default theme
  }
})();
