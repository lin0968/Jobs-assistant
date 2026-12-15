// Renders the job from the main process into page-sized images (one per PDF page) at print resolution, then
// tells the main process it is ready to print. pdf.js: vendor/pdfjs (Apache-2.0), scripting and eval off.
import * as pdfjs from './vendor/pdfjs/pdf.min.mjs';

const DPI = 200;            // print resolution of the page images
const MAX_PIXELS = 16e6;    // per page (keeps memory bounded for large paper sizes)
const out = document.getElementById('out');

pdfjs.GlobalWorkerOptions.workerSrc = new URL('./vendor/pdfjs/pdf.worker.min.mjs', import.meta.url).href;

function pageCss(wPt, hPt) {
  document.getElementById('pageStyle').textContent = `@page { size: ${wPt}pt ${hPt}pt; margin: 0; }`;
}

async function renderPdf(data) {
  const base = new URL('./vendor/pdfjs/', import.meta.url).href;
  const task = pdfjs.getDocument({
    data,
    isEvalSupported: false,
    enableScripting: false,
    cMapUrl: base + 'cmaps/',
    cMapPacked: true,
    standardFontDataUrl: base + 'standard_fonts/',
    wasmUrl: base + 'wasm/',
  });
  const doc = await task.promise;
  const n = doc.numPages;
  for (let i = 1; i <= n; i++) {
    const page = await doc.getPage(i);
    const vp1 = page.getViewport({ scale: 1 });         // in PDF points (1/72 in)
    if (i === 1) pageCss(vp1.width, vp1.height);
    let scale = DPI / 72;
    if (vp1.width * vp1.height * scale * scale > MAX_PIXELS) scale = Math.sqrt(MAX_PIXELS / (vp1.width * vp1.height));
    const vp = page.getViewport({ scale });
    const canvas = document.createElement('canvas');
    canvas.width = Math.ceil(vp.width);
    canvas.height = Math.ceil(vp.height);
    await page.render({ canvas, canvasContext: canvas.getContext('2d'), viewport: vp, intent: 'print' }).promise;
    const blob = await new Promise((res) => canvas.toBlob(res, 'image/png'));
    canvas.width = canvas.height = 0;                    // free the canvas memory
    const img = new Image();
    img.src = URL.createObjectURL(blob);
    await img.decode();
    const box = document.createElement('div');
    box.className = 'page';
    // Same size as the first page's @page box; other page sizes are fitted into it.
    box.style.width = '100vw';
    box.style.height = '100vh';
    box.appendChild(img);
    out.appendChild(box);
    page.cleanup();
  }
  await task.destroy();
  return n;
}

function renderTest(lines) {
  pageCss(595.28, 841.89); // A4
  const div = document.createElement('div');
  div.className = 'page test';
  div.style.width = '100vw';
  div.style.height = '100vh';
  div.style.boxSizing = 'border-box';
  div.style.display = 'block';
  const h = document.createElement('h1');
  h.textContent = lines[0] || 'Test page';
  div.appendChild(h);
  for (const l of lines.slice(1)) {
    const p = document.createElement('p');
    p.textContent = String(l);
    div.appendChild(p);
  }
  const box = document.createElement('div');
  box.className = 'box';
  for (const c of ['#00a0e0', '#e0007a', '#ffe000', '#000']) {
    const s = document.createElement('div');
    s.style.background = c;
    box.appendChild(s);
  }
  div.appendChild(box);
  out.appendChild(div);
  return 1;
}

window.vvRender.onJob(async (job) => {
  try {
    const pages = job && job.kind === 'test' ? renderTest(Array.isArray(job.lines) ? job.lines : []) : await renderPdf(job.data);
    window.vvRender.done({ ok: true, pages });
  } catch (e) {
    window.vvRender.done({ ok: false, error: e ? `${e.name}: ${e.message}` : 'render error' });
  }
});
