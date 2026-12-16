// Section module: the kids drawing pad. The tile (and #/draw) goes back to Home and opens the pad (static/pad.js) over it,
// so that talking works there exactly as on Home. The address is replaced, so "back" does not open the pad again.
"use strict";
(function () {
  const def = {
    id: "draw",
    route: "#/draw",
    order: 5,
    color: { bg: "#fff0c9", fg: "#b7650b", bgDark: "#46371a", fgDark: "#ffd27a" },
    icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M15.500 5.200l3.300 3.300L9 18.300l-4.300 1 1-4.300z"/><path d="M13.300 7.400l3.300 3.300"/><path d="M13 20c2-.2 2.400-1.600 4-1.600 1.400 0 1.700 1.200 3.500 1.200"/></svg>',
    title: { en: "Drawing pad", zh: "畫圖板" },
    desc: { en: "Say “draw a cat” and colour it with your finger.", zh: "說「畫一隻貓」，再用手指塗上顏色。" },
    mount(el, ctx) {
      setTimeout(() => {
        if (window.VVPad) window.VVPad.open({ picker: true });
        try { window.location.replace("#/"); } catch (_) { ctx.go("home"); }
      }, 0);
    },
  };
  if (window.VVSections) window.VVSections.register(def);
  else (window.VVSectionsQueue = window.VVSectionsQueue || []).push(def);
})();
