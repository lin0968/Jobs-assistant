"""Phase 1 test: Qwen3.5-2B vision chat in text (image + question -> answer), Chinese and English.

Test images are generated here (no external images). Prints answers, a keyword check and timings.
Run:  .venv/bin/python scripts/phase1_vision_test.py
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from vv.llm import Turn, VisionLLM  # noqa: E402

CJK_FONT = "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc"
LATIN_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def img_shapes() -> Image.Image:
    im = Image.new("RGB", (800, 500), "white")
    d = ImageDraw.Draw(im)
    d.ellipse((60, 150, 260, 350), fill=(220, 30, 30))          # red circle
    d.rectangle((320, 150, 500, 330), fill=(30, 60, 220))         # blue square
    d.polygon([(640, 140), (540, 350), (740, 350)], fill=(30, 170, 60))  # green triangle
    return im


def img_sign_zh() -> Image.Image:
    im = Image.new("RGB", (900, 500), (250, 245, 230))
    d = ImageDraw.Draw(im)
    f1, f2 = ImageFont.truetype(CJK_FONT, 90, index=1), ImageFont.truetype(CJK_FONT, 60, index=1)
    d.text((80, 90), "營業時間", font=f1, fill="black")
    d.text((80, 260), "上午 9:00 – 下午 6:00", font=f2, fill=(180, 0, 0))
    return im


def img_sign_en() -> Image.Image:
    im = Image.new("RGB", (900, 400), (20, 90, 40))
    d = ImageDraw.Draw(im)
    d.text((70, 80), "PLATFORM 3", font=ImageFont.truetype(LATIN_FONT, 90), fill="white")
    d.text((70, 230), "Next train: 14:25 Taipei", font=ImageFont.truetype(LATIN_FONT, 55), fill="yellow")
    return im


def img_bars() -> Image.Image:
    im = Image.new("RGB", (800, 500), "white")
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(LATIN_FONT, 32)
    for i, (lab, v, c) in enumerate([("A", 120, "gray"), ("B", 380, "orange"), ("C", 220, "purple")]):
        x = 120 + i * 220
        d.rectangle((x, 450 - v, x + 120, 450), fill=c)
        d.text((x + 45, 455), lab, font=f, fill="black")
    return im


# (name, image factory or None, question, keywords: any one must appear, case-insensitive)
CASES = [
    ("shapes-zh", img_shapes, "這張圖裡有哪些形狀？各是什麼顏色？", ["紅", "藍", "綠"]),
    ("shapes-en", img_shapes, "What shapes are in this picture, and what colour is each?", ["red", "blue", "green"]),
    ("sign-zh", img_sign_zh, "這個牌子寫什麼？幾點開門？", ["9", "九"]),
    ("sign-en", img_sign_en, "Which platform is this and when is the next train?", ["3", "14:25"]),
    ("bars-en", img_bars, "Which bar is the tallest?", ["B"]),
    ("bars-zh", img_bars, "哪一根長條最高？是什麼顏色？", ["B", "橘", "橙"]),
    ("text-zh", None, "用一句話介紹台北101。", ["101"]),
    ("text-en", None, "In one sentence, what is the capital of Japan?", ["Tokyo"]),
]

SIMPLIFIED_MARKERS = set("这个们时还没说为图么颜种发样过长东车开门问题")


async def main() -> None:
    llm = VisionLLM()
    t0 = time.perf_counter()
    llm.start()
    print(f"engine start: {time.perf_counter() - t0:.1f}s")
    # warm-up (first request compiles / allocates)
    await llm.answer("Hi", img_shapes())
    rows = []
    try:
        for name, mk, q, kws in CASES:
            ans, tm = await llm.answer(q, mk() if mk else None)
            ok_kw = all(k.lower() in ans.lower() for k in kws) if name.startswith("shapes") or name == "sign-en" \
                else any(k.lower() in ans.lower() for k in kws)
            simp = sorted({c for c in ans if c in SIMPLIFIED_MARKERS})
            rows.append((name, ok_kw, simp, tm))
            print(f"\n[{name}] Q: {q}\nA: {ans}\n   keywords {'OK' if ok_kw else 'MISS'} | simplified chars: {simp or 'none'}"
                  f" | first token {tm['first_token_s']:.2f}s, total {tm['total_s']:.2f}s")
        # history follow-up (text-only history; image only on the current turn)
        hist = [Turn("user", "這張圖裡有哪些形狀？"), Turn("assistant", "有一個紅色圓形、一個藍色正方形和一個綠色三角形。")]
        ans, tm = await llm.answer("那藍色的是什麼形狀？", None, hist)
        print(f"\n[history-zh] A: {ans} | total {tm['total_s']:.2f}s")
    finally:
        llm.shutdown()
    print("\nsummary:")
    for name, ok, simp, tm in rows:
        print(f"  {name:10s} {'OK  ' if ok else 'MISS'} simp={''.join(simp) or '-':6s} "
              f"first={tm['first_token_s']:.2f}s total={tm['total_s']:.2f}s")


if __name__ == "__main__":
    asyncio.run(main())
