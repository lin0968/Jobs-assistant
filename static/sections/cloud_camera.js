// Section module: Cloud Camera: IP camera views; later the assistant can describe a camera's current frame.
// Registers one section with VVSections (static/sections.js). No mount() yet, so the page shows the
// "Coming soon" placeholder. To build the real feature, add mount(el, ctx) / unmount() here (see the header of
// static/sections.js) and a server router in vv/modules/.
"use strict";
(function () {
  const def = {
    id: "camera",
    route: "#/camera",
    order: 10,
    color: "tone-sky",
    icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="2.5" y="6.5" width="13" height="9" rx="2.2"/><circle cx="9" cy="11" r="2.2"/><path d="M15.5 9.5 21 7v8l-5.5-2.5"/><path d="M5 19.5h8"/></svg>',
    title: { en: "Cloud Camera", zh: "雲監視器" },
    desc: {
      en: "Watch your IP cameras and ask the assistant about what they see.",
      zh: "查看你的網路攝影機，並請助理說說畫面裡有什麼。",
    },
  };
  // sections.js normally loads first; if not, it drains this queue when it loads.
  if (window.VVSections) window.VVSections.register(def);
  else (window.VVSectionsQueue = window.VVSectionsQueue || []).push(def);
})();
