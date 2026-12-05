// Section module: Smart Butler: reminders, routines and home helpers.
// Registers one section with VVSections (static/sections.js). No mount() yet, so the page shows the
// "Coming soon" placeholder. To build the real feature, add mount(el, ctx) / unmount() here (see the header of
// static/sections.js) and a server router in vv/modules/.
"use strict";
(function () {
  const def = {
    id: "butler",
    route: "#/butler",
    order: 40,
    color: "tone-lilac",
    icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.6 2H4.4z"/><path d="M10 21a2.2 2.2 0 0 0 4 0"/><path d="M19.5 3v3M18 4.5h3"/></svg>',
    title: { en: "Smart Butler", zh: "智慧管家" },
    desc: {
      en: "Reminders, routines and home helpers in one place.",
      zh: "提醒、例行事項與居家小幫手，一次整合。",
    },
  };
  // sections.js normally loads first; if not, it drains this queue when it loads.
  if (window.VVSections) window.VVSections.register(def);
  else (window.VVSectionsQueue = window.VVSectionsQueue || []).push(def);
})();
