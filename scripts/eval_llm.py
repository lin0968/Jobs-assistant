"""Evaluate an LLM backend (local or openai, chosen by VV_LLM_BACKEND) on a fixed prompt set.

Writes answers.jsonl, summary.json, a blind rating sheet (blind.csv) and key_map.json into --out.
Synthetic test images are generated here with PIL (no external images) and saved to <out>/images/.

Run:
  .venv/bin/python scripts/eval_llm.py --out eval/runs/<name> [--prompts eval/prompts_v1.jsonl] [--limit N] [--ids a b]
  .venv/bin/python scripts/eval_llm.py --merge-blind eval/runs/A eval/runs/B --out eval/runs/blind_AB
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import math
import os
import random
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

DEFAULT_PROMPTS = ROOT / "eval" / "prompts_v1.jsonl"

MUSIC_SYSTEM = (
    "You classify a user's spoken request. Reply with JSON only, no other text: "
    '{"music": true|false, "query": "<search query for the song/artist/genre, or empty>"}. '
    "music is true only if the user asks to play or listen to music now; "
    "questions about music or singers are not music requests."
)


# ---------------------------------------------------------------- prompts

def load_prompts(path: str | Path = DEFAULT_PROMPTS) -> list[dict]:
    items = []
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                items.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise ValueError(f"{path}:{n}: {e}") from e
    return items


# ---------------------------------------------------------------- images

def _font(size: int):
    try:
        return ImageFont.load_default(size=size)  # Pillow >= 10.1
    except TypeError:
        return ImageFont.load_default()


def _img_red_circle(d):
    d.ellipse((200, 100, 440, 340), fill=(220, 30, 30))


def _img_blue_square(d):
    d.rectangle((200, 100, 440, 340), fill=(30, 60, 220))


def _img_three_squares(d):
    for i, col in enumerate([(30, 60, 220), (30, 60, 220), (30, 60, 220)]):
        x = 60 + i * 190
        d.rectangle((x, 140, x + 140, 280), fill=col)


def _img_shapes_row(d):
    d.ellipse((40, 140, 200, 300), fill=(220, 30, 30))
    d.rectangle((240, 140, 400, 300), fill=(30, 60, 220))
    d.polygon([(520, 130), (440, 300), (600, 300)], fill=(30, 170, 60))


def _img_five_dots(d):
    for i in range(5):
        x = 70 + i * 110
        d.ellipse((x, 190, x + 60, 250), fill=(0, 0, 0))


def _img_text_hello(d):
    d.text((320, 220), "HELLO WORLD", fill=(0, 0, 0), font=_font(64), anchor="mm")


def _img_text_number(d):
    d.text((320, 220), "2026", fill=(0, 0, 0), font=_font(120), anchor="mm")


def _img_bar_chart(d):
    f = _font(28)
    d.line((60, 400, 600, 400), fill=(0, 0, 0), width=3)
    d.line((60, 400, 60, 40), fill=(0, 0, 0), width=3)
    bars = [("A", 150, (220, 30, 30)), ("B", 220, (30, 60, 220)), ("C", 330, (30, 170, 60)), ("D", 90, (240, 180, 0))]
    for i, (label, h, col) in enumerate(bars):
        x = 100 + i * 125
        d.rectangle((x, 400 - h, x + 80, 400), fill=col)
        d.text((x + 40, 425), label, fill=(0, 0, 0), font=f, anchor="mm")


def _img_traffic_light(d):
    d.rectangle((250, 40, 390, 420), fill=(40, 40, 40))
    d.ellipse((275, 60, 365, 150), fill=(80, 20, 20))     # red off
    d.ellipse((275, 185, 365, 275), fill=(80, 70, 10))    # yellow off
    d.ellipse((275, 310, 365, 400), fill=(30, 230, 60))   # green on


def _img_clock_3pm(d):
    cx, cy, r = 320, 220, 180
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(0, 0, 0), width=6, fill=(255, 255, 255))
    f = _font(32)
    for h in range(1, 13):
        a = math.radians(h * 30 - 90)
        d.text((cx + 0.8 * r * math.cos(a), cy + 0.8 * r * math.sin(a)), str(h), fill=(0, 0, 0), font=f, anchor="mm")
    d.line((cx, cy, cx, cy - 0.7 * r), fill=(0, 0, 0), width=5)    # minute hand -> 12
    d.line((cx, cy, cx + 0.45 * r, cy), fill=(0, 0, 0), width=10)  # hour hand -> 3
    d.ellipse((cx - 8, cy - 8, cx + 8, cy + 8), fill=(0, 0, 0))


IMAGES = {
    "red_circle": _img_red_circle,
    "blue_square": _img_blue_square,
    "three_squares": _img_three_squares,
    "shapes_row": _img_shapes_row,
    "five_dots": _img_five_dots,
    "text_hello": _img_text_hello,
    "text_number": _img_text_number,
    "bar_chart": _img_bar_chart,
    "traffic_light": _img_traffic_light,
    "clock_3pm": _img_clock_3pm,
}


def make_image(name: str) -> Image.Image:
    """Deterministic synthetic test image (640x440, white background)."""
    if name not in IMAGES:
        raise KeyError(f"unknown synthetic image: {name}")
    im = Image.new("RGB", (640, 440), "white")
    IMAGES[name](ImageDraw.Draw(im))
    return im


# ---------------------------------------------------------------- run

def _pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    k = max(0, min(len(v) - 1, math.ceil(p * len(v)) - 1))
    return v[k]


def _stats(values: list[float]) -> dict:
    return {"n": len(values), "median": statistics.median(values) if values else None, "p90": _pct(values, 0.9)}


async def _run_items(llm, items: list[dict]) -> list[dict]:
    rows = []
    for it in items:
        row = {k: it.get(k) for k in ("id", "category", "language", "text", "image")}
        row.update(kind=it.get("kind"), answer=None, first_token_s=None, total_s=None, error=None)
        t0 = time.perf_counter()
        try:
            if it.get("kind") == "music_intent":
                row["answer"] = await llm.complete(MUSIC_SYSTEM, it["text"], max_tokens=64)
                row["total_s"] = time.perf_counter() - t0
            else:
                img = make_image(it["image"]) if it.get("image") else None
                text, timing = await llm.answer(it["text"], img, None, it.get("language"))
                row["answer"] = text
                row["first_token_s"] = (timing or {}).get("first_token_s")
                row["total_s"] = (timing or {}).get("total_s", time.perf_counter() - t0)
        except Exception as e:  # noqa: BLE001 - record per-item failures
            row["error"] = f"{type(e).__name__}: {e}"
            row["total_s"] = time.perf_counter() - t0
        rows.append(row)
        print(f"[{row['id']}] {row['total_s']:.2f}s {'ERROR ' + row['error'] if row['error'] else (row['answer'] or '')[:80]!r}",
              flush=True)
    return rows


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_blind(runs: dict[str, list[dict]], out: str | Path, seed: int = 0) -> Path:
    """Write blind.csv (shuffled, opaque keys, no run names) and key_map.json (key -> run, id)."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    entries = [(run, r) for run, rows in runs.items() for r in rows]
    rng.shuffle(entries)
    keys = set()
    key_map = {}
    with open(out / "blind.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["key", "prompt", "image", "answer", "rating", "comment"])
        for run, r in entries:
            while True:
                key = "%08x" % rng.getrandbits(32)
                if key not in keys:
                    keys.add(key)
                    break
            key_map[key] = {"run": run, "id": r["id"]}
            ans = r.get("answer") if not r.get("error") else "[no answer: error]"
            w.writerow([key, r.get("text") or "", (r.get("image") or "") and f"images/{r['image']}.png", ans or "", "", ""])
    (out / "key_map.json").write_text(json.dumps(key_map, ensure_ascii=False, indent=1), encoding="utf-8")
    return out / "blind.csv"


def _save_images(rows: list[dict], out: Path) -> None:
    names = sorted({r["image"] for r in rows if r.get("image")})
    if names:
        (out / "images").mkdir(parents=True, exist_ok=True)
    for n in names:
        make_image(n).save(out / "images" / f"{n}.png")


def run_eval(llm, items: list[dict], out: str | Path, seed: int = 0, meta: dict | None = None) -> dict:
    """Run all items through llm, write answers.jsonl, summary.json, blind.csv, key_map.json. Returns summary.
    Uses asyncio.run; from inside a running loop use `await arun_eval(...)`."""
    return asyncio.run(arun_eval(llm, items, out, seed=seed, meta=meta))


async def arun_eval(llm, items: list[dict], out: str | Path, seed: int = 0, meta: dict | None = None) -> dict:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    _save_images(items, out)
    t0 = time.time()
    rows = await _run_items(llm, items)
    _write_jsonl(out / "answers.jsonl", rows)
    ok = [r for r in rows if not r["error"]]
    by_cat: dict[str, int] = {}
    for r in rows:
        by_cat[r["category"]] = by_cat.get(r["category"], 0) + 1
    summary = dict(meta or {})
    summary.update(
        run=out.name,
        started_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
        wall_s=round(time.time() - t0, 2),
        counts={"total": len(rows), "ok": len(ok), "errors": len(rows) - len(ok), "by_category": by_cat},
        first_token_s=_stats([r["first_token_s"] for r in ok if r["first_token_s"] is not None]),
        total_s=_stats([r["total_s"] for r in ok if r["total_s"] is not None]),
    )
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    write_blind({out.name: rows}, out, seed=seed)
    return summary


def merge_blind(run_dirs: list[str | Path], out: str | Path, seed: int = 0) -> Path:
    """Mix answers of several runs into one blind sheet (rater cannot tell which backend answered)."""
    out = Path(out)
    runs = {}
    for d in run_dirs:
        d = Path(d)
        name = d.name
        while name in runs:
            name += "_"
        runs[name] = _read_jsonl(d / "answers.jsonl")
    out.mkdir(parents=True, exist_ok=True)
    _save_images([r for rows in runs.values() for r in rows], out)
    return write_blind(runs, out, seed=seed)


def _backend_meta(cfg) -> dict:
    backend = (getattr(cfg, "llm_backend", "") or os.environ.get("VV_LLM_BACKEND", "local")).lower()
    if backend == "local":
        return {"backend": "local", "base_url": None, "model": "Qwen3.5-2B (local)"}
    return {"backend": backend, "base_url": getattr(cfg, "llm_base_url", None) or None,
            "model": getattr(cfg, "llm_model", None) or None}


async def _main_run(items: list[dict], out: str, seed: int) -> dict:
    from vv.config import CONFIG
    from vv.llm import make_llm

    llm = make_llm(CONFIG)
    llm.start()  # inside the loop: the local vLLM engine binds to the running event loop
    try:
        meta = _backend_meta(CONFIG)
        if meta["backend"] != "local":
            meta["model"] = getattr(llm, "model", None) or meta["model"]  # resolved by start() if not set
        return await arun_eval(llm, items, out, seed=seed, meta=meta)
    finally:
        llm.shutdown()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--prompts", default=str(DEFAULT_PROMPTS))
    ap.add_argument("--limit", type=int)
    ap.add_argument("--ids", nargs="+")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--merge-blind", nargs="+", metavar="RUN_DIR")
    a = ap.parse_args(argv)

    if a.merge_blind:
        p = merge_blind(a.merge_blind, a.out, seed=a.seed)
        print(f"blind sheet: {p}  (key map: {p.parent / 'key_map.json'}, keep it away from the rater)")
        return 0

    items = load_prompts(a.prompts)
    if a.ids:
        items = [it for it in items if it["id"] in set(a.ids)]
    if a.limit:
        items = items[: a.limit]

    summary = asyncio.run(_main_run(items, a.out, a.seed))
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
