// Section module: Documents: write, summarise and translate with the assistant.
// Registers one section with VVSections (static/sections.js). No mount() yet, so the page shows the
// "Coming soon" placeholder. To build the real feature, add mount(el, ctx) / unmount() here (see the header of
// static/sections.js) and a server router in vv/modules/.
"use strict";
(function () {
  const def = {
    id: "documents",
    route: "#/documents",
    order: 30,
    color: "tone-peach",
    icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3H7.2A2.2 2.2 0 0 0 5 5.2v13.6A2.2 2.2 0 0 0 7.2 21h9.6a2.2 2.2 0 0 0 2.2-2.2V8z"/><path d="M14 3v5h5"/><path d="M8.5 12.5h7M8.5 16h5"/></svg>',
    title: { en: "Documents", zh: "文書處理" },
    desc: {
      en: "Write, summarise and translate documents with the assistant.",
      zh: "和助理一起撰寫、摘要與翻譯文件。",
    },
  };
  // sections.js normally loads first; if not, it drains this queue when it loads.
  if (window.VVSections) window.VVSections.register(def);
  else (window.VVSectionsQueue = window.VVSectionsQueue || []).push(def);
})();
