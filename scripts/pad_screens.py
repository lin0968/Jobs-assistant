"""Kids drawing pad in a real browser, driven by a FINGER: touch events through the browser's own input pipeline (CDP
Input.dispatchTouchEvent), not script-made mouse clicks. Own small HTTP server (port 7872, VV_PAD_PORT), the real page
markup, styles and Content-Security-Policy, the real doodles; the drawing API (contract C4) is a stub in memory.

Viewports: tablet landscape 1024x768 and portrait 768x1024 (dpr 2), phone 390x844 (dpr 3), desktop 1440x900 (mouse).
Checks read the canvas pixels in the page: the animation grows and ends complete, a tap with the fill tool colours the
area around the finger only, a stroke paints under the line, undo / redo give the same pixels, a second finger does
nothing, the eraser keeps the doodle, turning the tablet keeps the drawing, save and reopen give the same picture.

    PLAYWRIGHT_BROWSERS_PATH=/workspace/vision-voice-ui/.cache/ms-playwright flock /workspace/.locks/e2e.lock \\
        .venv/bin/python -I scripts/pad_screens.py [--only tablet,portrait,phone,desktop,kids,sizes,errors] [--shots DIR]
"""
from __future__ import annotations

import argparse
import ast
import base64
import gzip
import io
import json
import os
import random
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
PORT = int(os.environ.get("VV_PAD_PORT", "7872"))
URL = f"http://127.0.0.1:{PORT}"
SHOTS = Path(os.environ.get("VV_PAD_SHOTS", "/root/vv-kids-cache/shots"))
K2 = Path("/workspace/vv-k2")   # the team that builds the doodles, until everything is in one tree

WORDS = {  # used until vv/draw/words.json exists
    "animals": ("Animals", "動物", {"cat": "貓", "dog": "狗", "fish": "魚", "rabbit": "兔子", "elephant": "大象", "lion": "獅子", "pig": "豬", "cow": "牛",
                                    "penguin": "企鵝", "butterfly": "蝴蝶", "frog": "青蛙", "owl": "貓頭鷹", "giraffe": "長頸鹿", "bear": "熊", "snail": "蝸牛", "octopus": "章魚"}),
    "food": ("Food", "食物", {"apple": "蘋果", "banana": "香蕉", "strawberry": "草莓", "ice cream": "冰淇淋", "pizza": "披薩", "birthday cake": "生日蛋糕", "cookie": "餅乾", "carrot": "紅蘿蔔"}),
    "things": ("Things that go", "交通工具", {"car": "汽車", "bus": "公車", "train": "火車", "airplane": "飛機", "bicycle": "腳踏車", "sailboat": "帆船", "firetruck": "消防車", "hot air balloon": "熱氣球"}),
    "nature": ("Nature", "大自然", {"sun": "太陽", "moon": "月亮", "star": "星星", "tree": "樹", "flower": "花", "rainbow": "彩虹", "cloud": "雲", "snowman": "雪人"}),
    "home": ("At home", "家裡", {"house": "房子", "chair": "椅子", "teddy-bear": "泰迪熊", "umbrella": "雨傘", "crown": "皇冠", "t-shirt": "T恤", "clock": "時鐘", "key": "鑰匙"}),
}


# ---------------------------------------------------------------- the stub server

def find(rel: str) -> Path:
    for base in (ROOT, K2):
        if (base / rel).is_file():
            return base / rel
    raise SystemExit(f"missing {rel}")


LABELS: dict[str, dict] = {}     # every word of the asset with its names, also those that are not in the picker


def load_groups(cats: dict) -> list[dict]:
    """The C4 answer of GET /api/draw/words from vv/draw/words.json, or from the small table above."""
    try:
        w = json.loads(find("vv/draw/words.json").read_text(encoding="utf-8"))
        groups = [{"id": g["id"], "label": {"en": g["en"], "zh": g["zh"]},
                   "words": [{"word": k, "label": {"en": v["en"], "zh": v["zh"]}} for k, v in w["words"].items()
                             if v.get("group") == g["id"] and v.get("pick")]} for g in w["groups"]]
        LABELS.update({k: {"en": v["en"], "zh": v["zh"]} for k, v in w["words"].items()})
    except (SystemExit, KeyError, ValueError):
        groups = [{"id": i, "label": {"en": en, "zh": zh}, "words": [{"word": k, "label": {"en": k, "zh": z}} for k, z in ws.items()]}
                  for i, (en, zh, ws) in WORDS.items()]
    for g in groups:
        g["words"] = [dict(x, strokes=cats[x["word"]][0]["strokes"]) for x in g["words"] if x["word"] in cats]
    return [g for g in groups if g["words"]]


def page_csp() -> str:
    """The CSP constant of vv/server.py, evaluated without importing the server."""
    env: dict = {}
    for node in ast.parse((ROOT / "vv" / "server.py").read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("YT_EMBED_ORIGIN", "YT_THUMB_ORIGIN", "CSP"):
            exec(compile(ast.Module([node], []), "server.py", "exec"), env)  # noqa: S102 - three constants of our own file
    return env["CSP"]


HARNESS_JS = r"""
"use strict";
(() => {
  const q = new URLSearchParams(location.search), $ = (s) => document.querySelector(s);
  const H = window.HARNESS = { lang: q.get("lang") || "en", save: q.get("save") !== "0", opened: 0, closed: 0, s401: 0, csp: [] };
  document.addEventListener("securitypolicyviolation", (e) => H.csp.push(e.violatedDirective + " " + e.blockedURI));
  VVI18n.setLang(H.lang);
  const tl = VVPadCore.timeline;               // H.fast: most checks need the drawing, not five seconds of drawing it
  VVPadCore.timeline = (p, o) => tl(p, H.fast ? { minMs: 80, maxMs: 150 } : o);
  VVSections.init({ homeEl: $("#home"), rootEl: $("#sectionsRoot"), sectionsBtn: $("#sectionsBtn"), t: VVI18n, getLang: () => H.lang });
  VVPad.init({ t: VVI18n.t, one: VVI18n.one, getLang: () => H.lang, kids: q.get("kids") === "1", canSave: () => H.save,
    voiceEls: [$("#orb"), $(".status-line")], onOpen: () => H.opened++, onClose: () => H.closed++, onSession401: () => H.s401++ });
  $("#orb").dataset.state = "listening"; $("#stateLabel").textContent = H.lang === "zh" ? "聆聽中…" : "Listening…";
  H.home = () => [...document.querySelectorAll("#home .center > *")].map((e) => e.id || e.className).join() + " " + [...$("#home").childNodes].filter((n) => n.nodeType === 8).length;
  H.home0 = H.home();

  const cv = (n) => $("#vvPad .pad-l-" + n);
  const data = (n) => { const c = cv(n); return c.getContext("2d").getImageData(0, 0, c.width, c.height); };
  const all = () => { const a = cv("paint"), c = document.createElement("canvas"); c.width = a.width; c.height = a.height; const x = c.getContext("2d");
    x.fillStyle = "#fff"; x.fillRect(0, 0, c.width, c.height); for (const n of ["paint", "lines", "ink"]) x.drawImage(cv(n), 0, 0); return c; };
  H.px = {
    size: () => [cv("ink").width, cv("ink").height],
    count(n) { const d = data(n).data; let k = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 127) k++; return k; },
    box(n) { const { data: d, width: w, height: h } = data(n); let x0 = w, x1 = 0, y0 = h, y1 = 0; for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (d[(y * w + x) * 4 + 3] > 127) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; } return [x0 / w, y0 / h, x1 / w, y1 / h]; },
    hash(n) { const d = new Uint32Array(data(n).data.buffer); let h = 2166136261; for (let i = 0; i < d.length; i++) h = Math.imul(h ^ d[i], 16777619); return h >>> 0; },
    at(n, fx, fy) { const d = data(n), x = Math.floor(fx * d.width), y = Math.floor(fy * d.height); return [...d.data.slice((y * d.width + x) * 4, (y * d.width + x) * 4 + 4)]; },
    // the picture as 64 x 64 grey-colour cells: comparable between sizes
    small() { const c = document.createElement("canvas"); c.width = c.height = 64; const x = c.getContext("2d"); x.imageSmoothingQuality = "high"; x.drawImage(all(), 0, 0, 64, 64); return [...x.getImageData(0, 0, 64, 64).data]; },
    png: () => all().toDataURL("image/png"),
    // the biggest closed area of the doodle, found without the pad's own fill: lines made 3 cells thicker (4 page units a cell),
    // flood from the edge, the biggest rest; the point deepest inside it and its share of the paper
    inside(minShare) {
      const k = 250 / Math.min(cv("ink").width, cv("ink").height), W = Math.round(cv("ink").width * k), H2 = Math.round(cv("ink").height * k);
      const c = document.createElement("canvas"); c.width = W; c.height = H2;
      const x = c.getContext("2d"); x.imageSmoothingQuality = "high"; x.drawImage(cv("ink"), 0, 0, W, H2);
      const a = x.getImageData(0, 0, W, H2).data, n = W * H2, d = new Int16Array(n).fill(-1), id = new Int16Array(n);
      const near = (i) => [i % W ? i - 1 : -1, i % W < W - 1 ? i + 1 : -1, i - W, i + W].filter((j) => j >= 0 && j < n);
      let q = []; for (let i = 0; i < n; i++) if (a[i * 4 + 3] > 40) { d[i] = 0; q.push(i); }
      for (let h = 0; h < q.length; h++) for (const j of near(q[h])) if (d[j] < 0) { d[j] = d[q[h]] + 1; q.push(j); }
      let best = null;
      for (let s = 0, next = 1; s < n; s++) if (d[s] > 3 && !id[s]) {
        let area = 0, deep = s, edge = false; q = [s]; id[s] = next;
        for (let h = 0; h < q.length; h++) { const i = q[h]; area++; if (d[i] > d[deep]) deep = i;
          if (i % W === 0 || i % W === W - 1 || i < W || i >= n - W) edge = true;
          for (const j of near(i)) if (d[j] > 3 && !id[j]) { id[j] = next; q.push(j); } }
        let ring = q; for (let t = 0; t < 3; t++) { const more = []; for (const i of ring) for (const j of near(i)) if (d[j] > 0 && !id[j]) { id[j] = next; more.push(j); } area += more.length; ring = more; }
        next++;
        if (!edge && (!best || area > best.area)) best = { fx: (deep % W + 0.5) / W, fy: (Math.floor(deep / W) + 0.5) / H2, area };
      }
      if (best) best.share = best.area / n;
      return best && best.share >= (minShare || 0) ? best : null;
    },
    // share of the paper where layer n has exactly this colour
    share(n, hex) { const d = data(n).data, v = parseInt(hex.slice(1), 16), r = v >> 16, g = (v >> 8) & 255, b = v & 255; let k = 0; for (let i = 0; i < d.length; i += 4) if (d[i + 3] === 255 && d[i] === r && d[i + 1] === g && d[i + 2] === b) k++; return k / (d.length / 4); },
  };
  // how long the page works on one touch event (our handlers only)
  H.cost = { pointerdown: [], pointermove: [], pointerup: [] };
  for (const n of Object.keys(H.cost)) { let t = 0; window.addEventListener(n, () => { t = performance.now(); }, true); window.addEventListener(n, () => { H.cost[n].push(performance.now() - t); }); }
  H.worst = (n) => Math.round(10 * Math.max(0, ...H.cost[n])) / 10;
  H.ready = true;
})();
"""


class Stub:
    """Doodles and saved drawings in memory; `fail` makes the next answers fail (status code, or "drop")."""

    def __init__(self):
        self.cats = json.loads(gzip.decompress(find("vv/draw/assets/doodles.json.gz").read_bytes()))["categories"]
        self.groups = load_groups(self.cats)
        self.labels = {**{w["word"]: w["label"] for g in self.groups for w in g["words"]}, **LABELS}
        self.saved: list[dict] = []
        self.fail: int | str | None = None
        self.csp = page_csp()
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        html = re.sub(r"\s*<script[^>]*></script>(<!--.*?-->)?", "", html)
        head = '\n  <link rel="stylesheet" href="/static/pad.css">' + "".join(
            f'\n  <script src="{s}" defer></script>' for s in ("/static/i18n.js", "/static/sections.js", "/static/sections/draw.js",
                                                               "/static/pad_core.js", "/static/pad.js", "/harness.js"))
        self.html = re.sub(r'\s*<link rel="stylesheet" href="/static/pad.css">', "", html).replace("</head>", head + "\n</head>")

    def item(self, word: str, skip: str = "", nth: int | None = None) -> dict | None:
        if word == "*":
            word = random.choice([w["word"] for g in self.groups for w in g["words"]])
        if word not in self.cats:
            return None
        lst = self.cats[word]
        pick = [i for i, d in enumerate(lst) if d["id"] != skip]
        i = pick[0 if nth is None else nth % len(pick)] if not skip else random.choice(pick)
        return {"word": word, "label": self.labels.get(word, {"en": word, "zh": word}), "id": lst[i]["id"], "variant": i,
                "variants": len(lst), "strokes": lst[i]["strokes"]}


def make_handler(st: Stub):
    types = {".js": "text/javascript", ".css": "text/css", ".html": "text/html; charset=utf-8", ".png": "image/png"}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):  # quiet
            pass

        def out(self, code: int, body, kind="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            for k, v in (("Content-Type", kind), ("Content-Length", str(len(data))), ("Content-Security-Policy", st.csp),
                         ("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def failed(self) -> bool:
            if st.fail is None:
                return False
            if st.fail == "drop":
                self.close_connection = True
                self.connection.close()
            else:
                self.out(st.fail, {"error": "Please log in again. 請重新登入。" if st.fail == 401 else "The drawing box is stuck. 畫筆盒卡住了。"})
            return True

        def do_GET(self):  # noqa: N802
            u = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            p = u.path
            if p == "/":
                return self.out(200, st.html.encode(), types[".html"])
            if p == "/harness.js":
                return self.out(200, HARNESS_JS.encode(), types[".js"])
            if p.startswith("/static/"):
                f = (ROOT / p.lstrip("/")).resolve()
                if ROOT / "static" in f.parents and f.is_file():
                    return self.out(200, f.read_bytes(), types.get(f.suffix, "application/octet-stream"))
                return self.out(404, {"error": "no"})
            if p.startswith("/api/") and self.failed():
                return None
            if p == "/api/draw/words":
                return self.out(200, {"groups": st.groups})
            if p == "/api/draw/doodle":
                it = st.item(q.get("word", ""), q.get("not", ""), int(q["nth"]) if "nth" in q else None)
                return self.out(200, it) if it else self.out(404, {"error": "I do not know that one. 我不會畫這個。"})
            if p == "/api/draw/saved":
                return self.out(200, {"can_save": True, "items": [{k: d[k] for k in ("id", "title", "word", "created")} for d in reversed(st.saved)]})
            m = re.fullmatch(r"/api/draw/saved/(\w+)(/png)?", p)
            d = next((x for x in st.saved if m and x["id"] == m[1]), None)
            if d:
                return self.out(200, d["png"], types[".png"]) if m[2] else self.out(200, {"doc": d["doc"], "title": d["title"]})
            return self.out(404, {"error": "no"})

        def do_POST(self):  # noqa: N802
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if self.failed():
                return None
            if self.path != "/api/draw/saved":
                return self.out(404, {"error": "no"})
            j = json.loads(body)
            st.saved.append({"id": f"d{len(st.saved) + 1}", "title": j["title"], "word": j["word"], "created": int(time.time()),
                             "doc": j["doc"], "png": base64.b64decode(j["png"]), "bytes": len(body)})
            return self.out(200, {"ok": True, "id": st.saved[-1]["id"]})

    return Handler


# ---------------------------------------------------------------- the finger

class Finger:
    """Real touch input: the browser turns it into touch + pointer events, hit testing and gestures included."""

    def __init__(self, page):
        self.page, self.cdp, self.down = page, page.context.new_cdp_session(page), {}

    def _send(self, kind):
        self.cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [
            {"x": x, "y": y, "id": i, "radiusX": 11, "radiusY": 13, "force": 0.6} for i, (x, y) in self.down.items()]})

    def press(self, x, y, fid=1):
        self.down[fid] = (x, y)
        self._send("touchStart")

    def move(self, x, y, fid=1):
        self.down[fid] = (x, y)
        self._send("touchMove")

    def lift(self, fid=1):
        self.down.pop(fid, None)
        self._send("touchEnd")

    def cancel(self):
        self.down.clear()
        self.cdp.send("Input.dispatchTouchEvent", {"type": "touchCancel", "touchPoints": []})

    def tap(self, x, y, slip=0.0):
        self.press(x, y)
        if slip:
            self.move(x + slip, y + slip / 2)
        self.page.wait_for_timeout(40)
        self.lift()

    def line(self, pts, steps=14, lift=True):
        self.press(*pts[0])
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            for i in range(1, steps + 1):
                self.move(ax + (bx - ax) * i / steps, ay + (by - ay) * i / steps)
                self.page.wait_for_timeout(4)
        if lift:
            self.lift()


class Mouse:
    """The same calls with a mouse (desktop viewport)."""

    def __init__(self, page):
        self.page, self.m = page, page.mouse

    def tap(self, x, y, slip=0.0):
        self.m.move(x, y)
        self.m.down()
        if slip:
            self.m.move(x + slip, y)
        self.page.wait_for_timeout(30)
        self.m.up()

    def line(self, pts, steps=14, lift=True):
        self.m.move(*pts[0])
        self.m.down()
        for p in pts[1:]:
            self.m.move(*p, steps=steps)
        if lift:
            self.m.up()


# ---------------------------------------------------------------- one device

class Check(AssertionError):
    pass


def ok(cond, msg):
    if not cond:
        raise Check(msg)


class Dev:
    def __init__(self, browser, st: Stub, name: str, vp, dpr: float, *, touch=True, scheme="light", query="", shots=SHOTS):
        self.st, self.name, self.vp, self.touch, self.dir = st, name, vp, touch, shots
        self.ctx = browser.new_context(viewport={"width": vp[0], "height": vp[1]}, device_scale_factor=dpr, has_touch=touch,
                                       is_mobile=touch, color_scheme=scheme)
        self.page = p = self.ctx.new_page()
        self.errors: list[str] = []
        self.expect_http = False
        p.on("console", lambda m: self.errors.append("console: " + m.text) if m.type == "error" and not (self.expect_http and "load resource" in m.text) else None)
        p.on("pageerror", lambda e: self.errors.append(f"pageerror: {e}"))
        p.on("dialog", lambda d: (self.errors.append("dialog: " + d.message), d.dismiss()))
        p.goto(f"{URL}/?{query}")
        p.wait_for_function("window.HARNESS && HARNESS.ready")
        self.f = Finger(p) if touch else Mouse(p)
        self.notes: list[str] = []

    def js(self, expr, arg=None):
        return self.page.evaluate(expr, arg)

    def px(self, call):
        return self.js(f"() => HARNESS.px.{call}")

    def shot(self, what):
        self.dir.mkdir(parents=True, exist_ok=True)
        self.page.screenshot(path=str(self.dir / f"pad_{self.name}_{what}.png"))

    def wait(self, ms):
        self.page.wait_for_timeout(ms)

    def box(self, sel):
        b = self.page.locator(sel).first.bounding_box()
        ok(b, f"{sel} is not visible")
        return b

    def press(self, sel):
        b = self.box(sel)
        self.f.tap(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
        self.wait(60)

    def tool(self, t):
        self.press(f".t-{t}")
        ok(self.js("() => VVPad.context().tool") == t, f"tool {t} was not selected")

    def paper(self, fx, fy):
        b = self.box(".pad-paper")
        return b["x"] + fx * b["width"], b["y"] + fy * b["height"]

    def drawing(self):
        return self.js("() => document.getElementById('vvPad').classList.contains('pad-drawing')")

    def done(self):
        self.page.wait_for_function("() => !document.getElementById('vvPad').classList.contains('pad-drawing')", timeout=15000)

    def show(self, *words, color=None, wait=True, nth=0, op="show"):
        self.js("(f) => { HARNESS.fast = f; }", wait)
        ev = {"type": "draw", "op": op, "items": [self.st.item(w, nth=nth) for w in words]}
        if color:
            ev["color"] = color
        ok(self.js("(ev) => VVPad.apply(ev)", ev) is True, "apply(show) refused")
        if wait:
            self.done()

    def hashes(self):
        return [self.px("hash('paint')"), self.px("hash('lines')"), self.px("hash('ink')")]

    def finish(self):
        bad = self.js("() => HARNESS.csp")
        self.errors += ["csp: " + b for b in bad]
        self.ctx.close()
        ok(not self.errors, "; ".join(self.errors[:5]))


# ---------------------------------------------------------------- the checks

def check_layout(d: Dev, least: int, share: float):
    """Big enough targets, nothing outside the window, the paper is the biggest thing."""
    small = d.js("""(least) => [...document.querySelectorAll('#vvPad button')].filter((b) => b.offsetParent && !b.closest('[hidden]')).map((b) => {
        const r = b.getBoundingClientRect(); return { n: b.getAttribute('aria-label') || b.textContent, w: Math.round(r.width), h: Math.round(r.height),
        out: r.left < -1 || r.top < -1 || r.right > innerWidth + 1 || (r.bottom > innerHeight + 1 && !b.closest('.pad-scroll')) }; })
        .filter((r) => r.w < least || r.h < least || r.out)""", least)
    ok(not small, f"too small or outside: {small[:6]}")
    b, v = d.box(".pad-paper"), d.vp
    s = b["width"] * b["height"] / (v[0] * v[1])
    d.notes.append(f"paper {round(b['width'])}x{round(b['height'])} = {s:.0%} of the window")
    ok(s >= share, f"the paper has only {s:.0%} of the window")
    o, orb = d.box(".pad-paper"), d.box("#orb")
    ok(orb["y"] + orb["height"] <= o["y"] + 1 or orb["x"] + orb["width"] <= o["x"] + 1, "the orb covers the paper")


def check_picker(d: Dev):
    """Through the section tile: the pad opens over Home with the picker; the list scrolls under the finger; a tap draws."""
    d.js("() => { location.hash = '#/draw'; }")
    d.page.wait_for_selector("#vvPad .pad-card")
    d.wait(350)
    ok(d.js("() => VVPad.isOpen() && HARNESS.opened === 1 && location.hash === '#/' && !!document.querySelector('#vvPad #orb')"), "open through the tile")
    n = d.page.locator("#vvPad .pad-card").count()
    ok(n > 20, f"only {n} cards")
    d.shot("picker")
    small = d.js("() => [...document.querySelectorAll('.pad-card, .pad-chip')].filter((c) => { const r = c.getBoundingClientRect(); return r.width < 44 || r.height < 44; }).length")
    ok(not small, "small cards")
    if d.touch:
        b = d.box(".pad-sh-body")
        x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] * 0.8
        d.f.line([(x, y), (x, y - b["height"] * 0.5)])
        d.wait(500)
        ok(d.js("() => document.querySelector('.pad-sh-body').scrollTop") > 60, "the list does not scroll with a finger")
        ok(d.page.locator(".pad-sheet").is_visible(), "scrolling opened a card")
        d.js("() => { document.querySelector('.pad-sh-body').scrollTop = 0; }")
    card = d.page.locator(".pad-card", has=d.page.locator("text=/^(cat|貓)$/")).first
    card.scroll_into_view_if_needed()
    b = card.bounding_box()
    d.f.tap(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)


def check_animation(d: Dev):
    """The ink grows over time, the pencil is there, the end is complete and stays."""
    d.page.wait_for_function("() => document.getElementById('vvPad').classList.contains('pad-drawing')", timeout=4000)
    counts, shot = [], False
    while d.drawing() and len(counts) < 80:
        counts.append(d.px("count('ink')"))
        if not shot and len(counts) == 5:
            d.shot("drawing")
            shot = True
        d.wait(180)
    end = d.px("count('ink')")
    grow = sum(b > a for a, b in zip(counts, counts[1:]))
    ok(len(counts) >= 4 and grow >= len(counts) * 0.5, f"the animation does not progress: {counts}")
    ok(all(b >= a - 40 for a, b in zip(counts, counts[1:] + [end])), f"ink disappeared while drawing: {counts} {end}")
    ok(counts[0] < end * 0.5, f"the drawing was there at once: {counts[0]} of {end}")
    d.wait(300)
    ok(d.px("count('ink')") == end, "the ink changed after the end")
    ok(d.js("() => VVPad.context().word") == "cat", "context word")


def check_fill(d: Dev):
    d.show("cat")
    ok(d.js("() => VVPad.context().tool") == "fill", "fill is not the tool after a drawing")
    spot = d.px("inside(0.02)")
    ok(spot, "no closed area in the cat")
    color = d.js("() => VVPad.context().color")
    ink = d.px("hash('ink')")
    d.wait(300)
    d.js("() => { HARNESS.cost.pointerdown.length = 0; }")
    d.f.tap(*d.paper(spot["fx"], spot["fy"]), slip=5)
    d.page.wait_for_function("() => HARNESS.px.count('paint') > 0", timeout=3000, polling=15)
    d.notes.append(f"fill {d.js('() => HARNESS.worst(`pointerdown`)')} ms")
    share = d.px(f"share('paint', '{color}')")
    ok(d.px(f"at('paint', {spot['fx']}, {spot['fy']})")[3] == 255, "the tapped place has no colour")
    ok(spot["share"] * 0.85 < share < 0.6, f"coloured {share:.3f} of the paper, the area has at least {spot['share']:.3f}")
    a, b = d.px("box('paint')"), d.px("box('ink')")
    ok(a[0] >= b[0] - 0.003 and a[1] >= b[1] - 0.003 and a[2] <= b[2] + 0.003 and a[3] <= b[3] + 0.003, f"the colour goes over the edge of the doodle: {a} {b}")
    ok(all(d.px(f"at('paint', {x}, {y})")[3] == 0 for x in (0.01, 0.99) for y in (0.01, 0.99)), "the fill leaked to the corners")
    ok(d.px("hash('ink')") == ink, "the fill touched the doodle")
    ok(d.js("() => VVPad.context().dirty"), "not dirty after a fill")
    return spot


def check_open_shapes(d: Dev):
    """A rainbow band and a mountain are open at the bottom: a tap inside colours the shape, a tap beside it the background."""
    for word in ("rainbow", "mountain"):
        d.show(word)
        x0, y0, x1, y1 = d.px("box('ink')")
        col = d.js("(b) => { const c = document.querySelector('.pad-l-ink'), d = c.getContext('2d').getImageData(Math.round((b[0] + b[2]) / 2 * c.width), 0, 1, c.height).data; "
                   "const on = []; for (let y = 0; y < c.height; y++) if (d[y * 4 + 3] > 127 && (!on.length || y / c.height - on[on.length - 1] > 0.02)) on.push(y / c.height); return on; }", [x0, y0, x1, y1])
        top, nxt = col[0], col[1] if len(col) > 1 else y1
        d.f.tap(*d.paper((x0 + x1) / 2, (top + min(nxt, y1)) / 2 + 0.004))
        d.wait(200)
        a = d.px("box('paint')")
        ok(d.px("count('paint')") > 0 and a[0] > x0 - 0.02 and a[2] < x1 + 0.02 and a[1] > y0 - 0.02 and a[3] < y1 + 0.02, f"{word}: the colour left the shape: {a} {[x0, y0, x1, y1]}")
        d.shot(word)
        d.js("() => VVPad.apply({type:'draw', op:'undo'})")
        d.f.tap(*d.paper(0.03, 0.03))
        d.wait(200)
        ok(d.px("at('paint', 0.97, 0.03)")[3] == 255, f"{word}: the background was not coloured")


def check_strokes(d: Dev):
    """Brush under the line, pen above and as a wall, eraser keeps the doodle, every step undoes to the same pixels."""
    d.show("cat")
    states = [d.hashes()]
    ink = states[0][2]

    def step(what):
        h = d.hashes()
        ok(h != states[-1], f"{what} changed nothing")
        ok(h[2] == ink, f"{what} changed the doodle")
        states.append(h)

    spot = d.px("inside(0.02)")
    d.f.tap(*d.paper(spot["fx"], spot["fy"]))
    d.wait(150)
    step("fill")
    d.press('.pad-color[data-color="#1e70e5"]')
    d.tool("brush")
    d.js("() => { HARNESS.cost.pointermove.length = 0; HARNESS.cost.pointerup.length = 0; }")
    d.f.line([d.paper(0.15, 0.5), d.paper(0.5, 0.42), d.paper(0.85, 0.52)])
    d.wait(80)
    d.notes.append(f"brush: at most {d.js('() => HARNESS.worst(`pointermove`)')} ms a move, {d.js('() => HARNESS.worst(`pointerup`)')} ms at the end")
    step("brush")
    ok(d.px("share('paint', '#1e70e5')") > 0.02, "the finger left no paint")
    mid = d.px("at('paint', 0.5, 0.42)")
    ok(mid[:3] == [0x1e, 0x70, 0xe5] and mid[3] == 255, f"no opaque paint under the finger: {mid}")
    d.press('.pad-color[data-color="#e53935"]')
    d.tool("pen")
    ring = [(0.06, 0.06), (0.22, 0.06), (0.22, 0.22), (0.06, 0.22), (0.06, 0.055)]
    d.f.line([d.paper(*p) for p in ring], steps=8)
    d.wait(80)
    step("pen")
    ok(d.px("count('lines')") > 0, "no pen line")
    d.tool("fill")
    d.press('.pad-color[data-color="#4caf50"]')
    d.f.tap(*d.paper(0.14, 0.14))
    d.wait(150)
    step("fill in the pen line")
    green = d.px("share('paint', '#4caf50')")
    ok(0.015 < green < 0.05, f"the pen line is no wall: {green:.3f}")
    d.tool("eraser")
    d.f.line([d.paper(0.1, 0.1), d.paper(0.5, 0.45), d.paper(0.8, 0.5)])
    d.wait(80)
    step("eraser")
    ok(d.px("at('paint', 0.5, 0.45)")[3] == 0, "the eraser left paint")
    d.shot("coloured")
    n = len(states) - 1
    for i in range(n - 1, -1, -1):
        t = d.js("() => { const a = performance.now(); VVPad.apply({type:'draw',op:'undo'}); return performance.now() - a; }") if i % 2 else (d.press(".pad-tools .pad-btn:nth-last-child(3)"), 0)[1]
        ok(d.hashes() == states[i], f"undo to step {i} gives other pixels")
        if t:
            d.notes.append(f"undo {t:.0f} ms")
    for i in range(1, n + 1):
        d.press(".pad-tools .pad-btn:nth-last-child(2)")
        ok(d.hashes() == states[i], f"redo to step {i} gives other pixels")
    # the page before comes back with its colours
    d.show("dog")
    ok(d.js("() => VVPad.context().word") == "dog" and d.px("count('paint')") == 0, "the new page is not clean")
    d.js("() => VVPad.apply({type:'draw',op:'undo'})")
    ok(d.hashes() == states[-1] and d.js("() => VVPad.context().word") == "cat", "undo does not bring the cat back")
    d.js("() => VVPad.apply({type:'draw',op:'clear'})")
    ok(d.px("count('ink')") == 0 and d.px("count('paint')") == 0, "clear left something")
    d.js("() => VVPad.apply({type:'draw',op:'undo'})")
    ok(d.hashes() == states[-1], "clear cannot be undone")


def check_fingers(d: Dev):
    """A second finger does nothing, the system's cancel ends cleanly, a touch completes the animation."""
    d.show("sun")
    d.tool("brush")
    d.press('.pad-color[data-color="#8e44cc"]')
    d.f.line([d.paper(0.1, 0.9), d.paper(0.3, 0.9)], lift=False)
    d.f.press(*d.paper(0.8, 0.1), fid=2)
    for i in range(8):
        d.f.move(*d.paper(0.8, 0.1 + i * 0.03), fid=2)
        d.f.move(*d.paper(0.3 + i * 0.03, 0.9), fid=1)
    d.f.lift(2)
    d.f.lift(1)
    d.wait(80)
    ok(d.px("at('paint', 0.8, 0.2)")[3] == 0, "the second finger painted")
    ok(d.px("at('paint', 0.45, 0.9)")[3] == 255, "the first finger was interrupted")
    before = d.hashes()
    d.f.press(*d.paper(0.6, 0.6), fid=1)          # cancelled by the system: the stroke so far stays, the next one works
    d.f.move(*d.paper(0.65, 0.6), fid=1)
    d.f.cancel()
    d.wait(60)
    d.js("() => VVPad.apply({type:'draw',op:'undo'})")
    ok(d.hashes() == before, "a cancelled stroke is not one clean step")
    d.f.tap(*d.paper(0.7, 0.75))
    d.wait(60)
    ok(d.px("at('paint', 0.7, 0.75)")[3] == 255, "a tap with the brush leaves no dot")
    # a thumb that holds the tablet rests on the paper: the other hand can still paint
    d.f.press(*d.paper(0.06, 0.5), fid=1)
    d.wait(800)
    d.f.press(*d.paper(0.5, 0.06), fid=2)
    for i in range(6):
        d.f.move(*d.paper(0.5 + i * 0.03, 0.06), fid=2)
    d.f.lift(2)
    d.f.lift(1)
    d.wait(80)
    ok(d.px("at('paint', 0.6, 0.06)")[3] == 255 and d.px("at('paint', 0.06, 0.5)")[3] == 0, "a resting thumb blocks the finger")
    # touch while the pencil is drawing
    d.show("cat")
    full = d.px("hash('ink')")
    d.show("cat", wait=False)
    d.wait(350)
    part = d.px("count('ink')")
    d.f.tap(*d.paper(0.5, 0.55))
    d.wait(120)
    ok(not d.drawing() and d.px("hash('ink')") == full and part < d.px("count('ink')"), "a touch does not complete the drawing")
    ok(d.px("count('paint')") > 0, "the touch that completed the drawing did not count")
    ok(d.js("() => [window.scrollX, window.scrollY, visualViewport.scale].join()") == "0,0,1", "the page moved or zoomed")


def diff(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def check_rotation(d: Dev):
    d.show("cat")
    spot = d.px("inside(0.02)")
    d.f.tap(*d.paper(spot["fx"], spot["fy"]))
    d.tool("pen")
    d.f.line([d.paper(0.2, 0.15), d.paper(0.4, 0.1)])
    d.wait(80)
    one, small = d.hashes(), d.px("small()")
    w, h = d.vp
    d.page.set_viewport_size({"width": h, "height": w})
    d.wait(350)
    d.shot("turned")
    ok(diff(small, d.px("small()")) < 3, "turning changed the drawing")
    size = d.px("size()")
    b = d.box(".pad-paper")
    ok(abs(size[0] - b["width"] * d.js("() => Math.min(3, devicePixelRatio)")) < 1.5 or max(size) >= 2046, f"blurry: {size} px for {b['width']:.0f} css px")
    d.page.set_viewport_size({"width": w, "height": h})
    d.wait(350)
    ok(d.hashes() == one, "turning back gives other pixels")
    # while the pencil is drawing
    d.show("dog")
    full = d.px("hash('ink')")
    d.show("dog", wait=False)
    d.wait(400)
    d.page.set_viewport_size({"width": h, "height": w})
    d.wait(300)
    ok(d.drawing(), "turning stopped the animation")
    d.page.set_viewport_size({"width": w, "height": h})
    d.done()
    ok(d.px("hash('ink')") == full, "turning while drawing lost something")


def check_save(d: Dev):
    from PIL import Image
    d.show("fish", "star")
    spot = d.px("inside(0.005)")
    d.f.tap(*d.paper(spot["fx"], spot["fy"]))
    d.tool("brush")
    d.f.line([d.paper(0.2, 0.85), d.paper(0.8, 0.85)])
    d.wait(80)
    want, n = d.hashes(), len(d.st.saved)
    d.press(".pad-acts .pad-btn:nth-child(4)")
    d.page.wait_for_selector(".pad-toast.star", timeout=8000)
    d.shot("saved")
    ok(len(d.st.saved) == n + 1, "nothing was posted")
    s = d.st.saved[-1]
    im = Image.open(io.BytesIO(s["png"])).convert("RGBA")
    ok(max(im.size) == 1200 and im.getpixel((3, 3)) == (255, 255, 255, 255), f"picture {im.size} {im.getpixel((3, 3))}")
    ok(len(im.convert("RGB").getcolors(1 << 24)) > 20, "the saved picture is empty")
    d.notes.append(f"saved: picture {len(s['png']) // 1024} KB, request {s['bytes'] // 1024} KB, title {s['title']!r}")
    d.show("apple")
    d.press(".pad-acts .pad-btn:nth-child(5)")
    d.page.wait_for_selector(".pad-cards.saved .pad-card")
    d.page.wait_for_function("() => [...document.querySelectorAll('.pad-shot')].slice(0, 1).every((i) => i.complete && i.naturalWidth)")
    d.wait(300)
    d.shot("gallery")
    d.press(".pad-cards.saved .pad-card")
    d.page.wait_for_function("() => VVPad.context().word === 'star' && !document.querySelector('.pad-card')")
    ok(d.hashes() == want, "the reopened drawing looks different")
    d.f.tap(*d.paper(0.02, 0.02))
    d.wait(150)
    ok(d.hashes()[0] != want[0], "the reopened drawing cannot be coloured")


def check_offer(d: Dev):
    opts = [{"word": w, "label": d.st.labels.get(w, {"en": w, "zh": w}), "strokes": d.st.cats[w][1]["strokes"]} for w in ("dragon", "crocodile", "lion")]
    d.js("(o) => { VVPad.caption(HARNESS.lang === 'zh' ? '我還不會畫恐龍。要畫龍還是鱷魚呢？' : 'I can’t draw a dinosaur yet. Shall I draw a dragon or a crocodile?', 'assistant'); VVPad.apply({type:'draw', op:'offer', options:o}); }", opts)
    d.wait(350)
    ok(d.page.locator(".pad-cards.big .pad-card").count() == 3, "offer cards")
    d.shot("offer")
    d.press(".pad-cards.big .pad-card:nth-child(2)")
    d.page.wait_for_function("() => VVPad.context().word === 'crocodile'")
    d.done()


def check_commands(d: Dev):
    """The other events of contract C3."""
    ap = lambda **e: d.js("(e) => VVPad.apply(Object.assign({type:'draw'}, e))", e)  # noqa: E731
    cx = lambda: d.js("() => VVPad.context()")  # noqa: E731
    d.show("car", color="#e53935")
    ok(cx()["color"] == "#e53935" and cx()["tool"] == "fill", "colour of the event")
    one = d.px("count('ink')")
    d.show("sun", op="add")
    ok(cx()["words"] == ["car", "sun"] and d.px("count('ink')") > one * 1.2, "add")
    d.shot("added")
    ap(op="tool", tool="eraser")
    ap(op="color", color="#1565c0", name="blue")
    ok(cx()["tool"] == "fill" and cx()["color"] == "#1e70e5", f"colour command: {cx()}")
    ap(op="tool", tool="brush")
    ap(op="size", delta=1)
    ok(d.js("() => [...document.querySelectorAll('.pad-dots i')].findIndex((i) => i.classList.contains('on'))") == 2, "size +1")
    full = d.px("hash('ink')")
    d.js("() => { HARNESS.fast = false; }")
    ap(op="again")
    ok(d.drawing(), "again does not draw")
    d.done()
    ok(d.px("hash('ink')") == full, "again changed the drawing")
    d.wait(100)
    d.press(".pad-acts .pad-btn:nth-child(2)")      # another one
    d.page.wait_for_function("() => document.getElementById('vvPad').classList.contains('pad-drawing')", timeout=4000)
    d.done()
    ok(cx()["words"] == ["car", "sun"] and d.px("hash('ink')") != full, "another one")
    d.js("() => { HARNESS.lang = 'zh'; VVI18n.setLang('zh'); VVPad.refreshTexts(); }")
    ok(d.js("() => document.querySelector('.t-fill').getAttribute('aria-label')") == "填色", "refreshTexts")
    d.js("() => { HARNESS.lang = 'en'; VVI18n.setLang('en'); VVPad.refreshTexts(); }")
    ok(ap(op="none") is True and d.js("() => VVPad.apply({type:'music'})") is False, "none / foreign event")


def check_close(d: Dev):
    d.press("#vvPad > .pad-x")
    ok(d.js("() => !VVPad.isOpen() && VVPad.context() === null && HARNESS.closed === 1"), "close")
    ok(d.js("() => HARNESS.home() === HARNESS.home0"), "the orb and its status line are not back on Home")
    ok(not d.js("() => document.documentElement.classList.contains('vv-pad-open')"), "the page stays locked")


def run_device(browser, st, name, vp, dpr, shots, **kw):
    least, share = (56, 0.52) if min(vp) >= 700 else (44, 0.5)
    t0 = time.time()
    d = Dev(browser, st, name, vp, dpr, shots=shots, **kw)
    try:
        check_picker(d)
        check_animation(d)
        d.notes.append(f"first drawing done after {time.time() - t0:.0f} s")
        d.js("() => VVPad.caption(HARNESS.lang === 'zh' ? '這是一隻貓，來塗顏色吧！' : 'Here is a cat! Now colour it.', 'assistant')")
        check_layout(d, least, share)
        check_fill(d)
        d.shot("cat")
        check_open_shapes(d)
        check_strokes(d)
        if d.touch:
            check_fingers(d)
            check_rotation(d)
        check_save(d)
        check_offer(d)
        check_commands(d)
        check_close(d)
        d.finish()
    except Exception:
        try:
            d.shot("FAIL")
            print("   ", d.errors[:5])
        except Exception:  # noqa: BLE001
            pass
        raise
    return d.notes


def run_kids(browser, st, shots):
    d = Dev(browser, st, "kids", (1024, 768), 2, query="kids=1&lang=zh&save=0", scheme="dark", shots=shots)
    d.js("() => VVPad.open()")
    d.page.wait_for_selector(".pad-card")
    d.wait(350)
    d.shot("picker")
    ok(not d.page.locator("#vvPad > .pad-x").is_visible(), "Kids mode shows a close button")
    d.js("() => VVPad.apply({type:'draw', op:'close'})")
    ok(d.js("() => VVPad.isOpen() && !VVPad.close()"), "Kids mode was closed")
    ok(not d.page.locator(".pad-acts .pad-btn:nth-child(4)").is_visible(), "save is visible although it is not allowed")
    d.js("() => document.querySelector('.pad-sheet .pad-x').click()")
    d.show("rabbit")
    check_layout(d, 56, 0.5)
    spot = d.px("inside(0.02)")
    if spot:
        d.f.tap(*d.paper(spot["fx"], spot["fy"]))
    d.js("() => VVPad.caption('這是一隻兔子，來塗顏色吧！', 'assistant')")
    d.wait(200)
    d.shot("rabbit")
    d.finish()
    d = Dev(browser, st, "kidsphone", (390, 844), 3, query="kids=1&lang=zh", shots=shots)
    d.js("() => VVPad.open()")
    d.page.wait_for_selector(".pad-card")
    d.js("() => document.querySelector('.pad-sheet .pad-x').click()")
    d.wait(100)
    d.shot("empty")
    d.show("owl")
    check_layout(d, 44, 0.45)
    d.finish()
    return d.notes


def run_sizes(browser, st, shots):
    """Other windows: iPads with the browser's bars, phones on their side, a small phone, an iPhone with a notch."""
    notes = []
    for name, vp, dpr, least, share, safe in (("ipad_bars", (1180, 746), 2, 48, 0.6, None), ("ipad_upright", (820, 1106), 2, 56, 0.6, None), ("ipad_mini", (1024, 654), 2, 48, 0.55, None),
                                              ("phone_side", (844, 390), 3, 44, 0.4, None), ("phone_small", (360, 640), 2, 40, 0.42, None), ("phone_notch", (390, 844), 3, 44, 0.42, (47, 34))):
        for kids in ("0", "1"):
            d = Dev(browser, st, name + ("_kids" if kids == "1" else ""), vp, dpr, query=f"kids={kids}&lang={'zh' if kids == '1' else 'en'}", shots=shots)
            if safe:
                d.js("(s) => { const r = document.documentElement.style; r.setProperty('--sat', s[0] + 'px'); r.setProperty('--sab', s[1] + 'px'); }", list(safe))
            d.show("owl")
            d.js("() => VVPad.caption(HARNESS.lang === 'zh' ? '我還不會畫恐龍。要畫龍還是鱷魚呢？' : 'I can’t draw a dinosaur yet. Shall I draw a dragon or a crocodile?', 'assistant')")
            d.wait(250)
            d.shot("owl")
            try:
                check_layout(d, least, share)
            except Check as e:
                raise Check(f"{d.name}: {e}") from None
            d.notes and notes.append(f"{d.name} {d.notes[-1].split('= ')[1].split(' ')[0]}")
            d.finish()
    return notes


def run_errors(browser, st, shots):
    d = Dev(browser, st, "errors", (768, 1024), 2, shots=shots)
    d.expect_http = True
    d.show("cat")
    for fail, text in ((500, "stuck"), ("drop", "did not work")):
        st.fail = fail
        d.press(".pad-acts .pad-btn:nth-child(2)")
        d.page.wait_for_function("(t) => { const e = document.querySelector('.pad-toast'); return !e.hidden && e.textContent.includes(t); }", arg=text, timeout=5000)
        d.shot(f"error_{fail}")
    st.fail = 401
    d.press(".pad-acts .pad-btn:nth-child(2)")
    d.page.wait_for_function("() => HARNESS.s401 === 1", timeout=5000)
    st.fail = None
    ok(d.js("() => VVPad.context().word") == "cat", "an error lost the drawing")
    d.finish()
    return []


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="", help="comma list: tablet,portrait,phone,desktop,kids,sizes,errors")
    ap.add_argument("--shots", default=str(SHOTS))
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright

    shots, only = Path(a.shots), {s for s in a.only.split(",") if s}
    st = Stub()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), make_handler(st))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    runs = {
        "tablet": lambda b: run_device(b, st, "tablet", (1024, 768), 2, shots),
        "portrait": lambda b: run_device(b, st, "portrait", (768, 1024), 2, shots, query="lang=zh"),
        "phone": lambda b: run_device(b, st, "phone", (390, 844), 3, shots),
        "desktop": lambda b: run_device(b, st, "desktop", (1440, 900), 1, shots, touch=False, scheme="dark"),
        "kids": lambda b: run_kids(b, st, shots),
        "sizes": lambda b: run_sizes(b, st, shots),
        "errors": lambda b: run_errors(b, st, shots),
    }
    failed = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for name, run in runs.items():
            if only and name not in only:
                continue
            st.saved, st.fail, t0 = [], None, time.time()
            try:
                notes = run(browser)
                print(f"{name:9s} ok   {time.time() - t0:5.1f} s  {'; '.join(notes)}", flush=True)
            except Exception as e:  # noqa: BLE001
                failed.append(name)
                print(f"{name:9s} FAIL {type(e).__name__}: {str(e)[:700]}", flush=True)
        browser.close()
    srv.shutdown()
    print(f"screenshots in {shots}")
    print("FAILED: " + ", ".join(failed) if failed else "OK")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
