// Section module: Cloud Drive: browse and search files (Google Drive first).
// Registers one section with VVSections (static/sections.js). No mount() yet, so the page shows the
// "Coming soon" placeholder. To build the real feature, add mount(el, ctx) / unmount() here (see the header of
// static/sections.js) and a server router in vv/modules/.
"use strict";
(function () {
  const def = {
    id: "drive",
    route: "#/drive",
    order: 20,
    color: "tone-mint",
    icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M7 18.5h10.2a4.3 4.3 0 0 0 .5-8.55A6 6 0 0 0 6.2 8.6 5 5 0 0 0 7 18.5z"/><path d="M12 15.5v-5"/><path d="m9.6 12.6 2.4-2.4 2.4 2.4"/></svg>',
    title: { en: "Cloud Drive", zh: "雲端硬碟" },
    desc: {
      en: "Browse and search your files (Google Drive and more).",
      zh: "瀏覽與搜尋你的檔案（Google 雲端硬碟等）。",
    },
  };
  // sections.js normally loads first; if not, it drains this queue when it loads.
  if (window.VVSections) window.VVSections.register(def);
  else (window.VVSectionsQueue = window.VVSectionsQueue || []).push(def);
})();
