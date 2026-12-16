#!/usr/bin/env python3
"""Build vv/draw/assets/doodles.json.gz: a small, child-friendly selection of Quick, Draw! drawings.

Source: The Quick, Draw! Dataset by Google, CC BY 4.0,
https://github.com/googlecreativelab/quickdraw-dataset (the "simplified" stroke files).

Steps (run with python -I, the downloaded files are untrusted data and are only parsed as JSON):

  build_doodles.py fetch            stream the first part of every category into the cache
  build_doodles.py rank             choose up to 40 candidates per category (best first)
  build_doodles.py sheets           contact sheets (PNG) + index.json for a visual review
  build_doodles.py pack [--picks D] write the asset, from the reviewers' picks or the automatic top 20

`rank --classifier` also trains a small CPU network on all categories (about five minutes) and prefers
drawings that it recognises as their own category.
"""
from __future__ import annotations

import os

os.environ.setdefault("OMP_NUM_THREADS", "1")  # one thread per worker process
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

import argparse
import concurrent.futures as cf
import glob
import gzip
import json
import multiprocessing as mp
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
ASSET = ROOT / "vv" / "draw" / "assets" / "doodles.json.gz"
CACHE = Path(os.environ.get("VV_DOODLE_CACHE", "/root/vv-kids-cache"))
CATEGORY_FILE = Path(os.environ.get("VV_DOODLE_CATEGORIES", "/workspace/vv-kids-data/quickdraw/categories.txt"))
BASE_URL = "https://storage.googleapis.com/quickdraw_dataset/full/simplified/"
SOURCE = ("The Quick, Draw! Dataset by Google, CC BY 4.0, https://github.com/googlecreativelab/quickdraw-dataset; "
          "a selection, drawings unchanged")

# Not for children, or not a picture with a name.
EXCLUDED = frozenset((
    "rifle", "cannon", "sword", "knife", "axe", "syringe", "skull", "jail", "wine bottle", "wine glass", "lighter",
    "matches", "underwear", "animal migration", "camouflage", "squiggle", "stitches", "line", "goatee"))

# Single drawings that must never come back, whatever is sampled or ranked again. Found in the visual review: a slur written on
# a stop sign, a hate symbol; the others are precautions of the second, safety-only look at the whole pack.
BLOCKED_IDS = frozenset("""
    4800065572962304 5233876244889600 6358754759016448 6345228745179136 5224625791303680 5415424718012416
    6336117374713856 6497098352558080 5106870287073280 4670346135339008 6161237631041536 6078738808700928
    6180593790353408 6016651969429504 5430430692016128 5651529136603136 6183923920928768 5421501287235584
    4942182538543104 5220714518937600 6320045493846016 6212338598281216 5415499007524864
""".split())

MAX_TOTAL_BYTES = 1_000_000_000  # hard stop for all downloads together
PER_CATEGORY = 20
CANDIDATES = 40
PROCESSES = 8  # the development pod shows 48 CPUs, but its quota is about five

# Review order of the contact sheets: what children ask for most comes first; the rest follows by name.
REVIEW_ORDER = """
cat,dog,rabbit,bear,panda,lion,tiger,elephant,giraffe,monkey,horse,cow,pig,sheep,duck,bird,owl,penguin,fish,shark,
whale,dolphin,octopus,sea turtle,frog,snake,snail,butterfly,bee,ant,spider,mouse,squirrel,hedgehog,kangaroo,zebra,
crocodile,camel,flamingo,swan,parrot,crab,bat,dragon,mermaid,teddy-bear,raccoon,rhinoceros,lobster,
car,bus,school bus,train,truck,firetruck,police car,ambulance,airplane,helicopter,bicycle,motorbike,tractor,bulldozer,
pickup truck,van,sailboat,submarine,speedboat,cruise ship,canoe,hot air balloon,flying saucer,parachute,
sun,moon,star,rainbow,cloud,flower,tree,rain,lightning,snowflake,snowman,mountain,palm tree,leaf,cactus,mushroom,
apple,banana,strawberry,grapes,watermelon,pineapple,pear,carrot,ice cream,cake,birthday cake,cookie,donut,pizza,
hamburger,hot dog,lollipop,popsicle,sandwich,bread,broccoli,
house,castle,crown,angel,face,smiley face,soccer ball,basketball,baseball,drums,guitar,piano,
door,bed,chair,table,couch,bathtub,book,pencil,crayon,umbrella,candle,key,clock,cup,teapot,
eye,nose,mouth,ear,hand,foot,finger,arm,leg,tooth,
hat,shoe,sock,pants,t-shirt,sweater,jacket,shorts,bowtie,belt,necklace,bracelet,purse,backpack,eyeglasses,helmet,
circle,square,triangle,hexagon,octagon,diamond,zigzag,
skateboard,rollerskates,swing set,see saw,roller coaster,waterslide,tent,campfire,violin,trumpet,saxophone,
church,barn,hospital,lighthouse,windmill,bridge,skyscraper,fence,ladder,traffic light,stop sign,wheel,
grass,bush,garden,house plant,river,pond,ocean,beach,pool,tornado,hurricane,
potato,onion,peas,peanut,asparagus,string bean,blackberry,blueberry,steak,
computer,laptop,television,telephone,cell phone,camera,alarm clock,light bulb,scissors,spoon,fork,mug,coffee cup,
bucket,broom,toothbrush,toothpaste,toilet,sink,oven,stove,microwave,toaster,washing machine,vase,pillow,basket
""".replace("\n", "").split(",")


def log(*a) -> None:
    print(*a, flush=True)


def categories() -> list[str]:
    names = [n.strip() for n in CATEGORY_FILE.read_text(encoding="utf-8").splitlines() if n.strip()]
    for n in names:
        if not re.fullmatch(r"[A-Za-z][A-Za-z \-]{0,40}", n):
            raise SystemExit(f"unexpected category name: {n!r}")
    return [n for n in names if n not in EXCLUDED]


def slug(cat: str) -> str:
    return cat.replace(" ", "_")


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


# ---------------------------------------------------------------------------------------------- fetch

def fetch_one(cat: str, limit: int) -> tuple[str, int]:
    out = CACHE / "quickdraw" / f"{slug(cat)}.ndjson"
    if out.exists():
        return cat, 0
    url = BASE_URL + urllib.parse.quote(cat) + ".ndjson"
    for attempt in range(4):
        got = 0
        try:
            req = urllib.request.Request(url, headers={"Range": f"bytes=0-{limit - 1}", "User-Agent": "doodle-builder"})
            parts = []
            with urllib.request.urlopen(req, timeout=30) as r:
                while got < limit:  # also stops if the server ignores the Range header
                    chunk = r.read(min(65536, limit - got))
                    if not chunk:
                        break
                    parts.append(chunk)
                    got += len(chunk)
            body = b"".join(parts)
            body = body[: body.rfind(b"\n") + 1]  # drop the cut-off last line
            tmp = out.with_suffix(".tmp")
            tmp.write_bytes(body)
            tmp.replace(out)
            return cat, got
        except OSError as e:
            log(f"  {cat}: {e} (attempt {attempt + 1})")
            time.sleep(1 + attempt)
    return cat, -1


def cmd_fetch(args) -> None:
    cats = categories()
    (CACHE / "quickdraw").mkdir(parents=True, exist_ok=True)
    limit = int(args.mb * 1_000_000)
    if limit * len(cats) > MAX_TOTAL_BYTES:
        raise SystemExit("this would download more than the limit")
    t0, total, failed = time.time(), 0, []
    with cf.ThreadPoolExecutor(args.connections) as ex:
        for cat, n in ex.map(lambda c: fetch_one(c, limit), cats):
            if n < 0:
                failed.append(cat)
            total += max(n, 0)
    stats = CACHE / "fetch_bytes.txt"
    before = int(stats.read_text()) if stats.exists() else 0
    stats.write_text(str(before + total))
    log(f"fetched {total:,} bytes in {time.time() - t0:.0f} s for {len(cats) - len(failed)} categories; "
        f"all runs together {before + total:,} bytes")
    if failed:
        raise SystemExit(f"failed: {failed}")


# ---------------------------------------------------------------------------------------------- features

def clean(drawing) -> list | None:
    """The strokes if they have the expected form ([[x, ...], [y, ...]] with integers 0..255), else None."""
    if not isinstance(drawing, list) or not 1 <= len(drawing) <= 60:
        return None
    for s in drawing:
        if not isinstance(s, list) or len(s) != 2:
            return None
        x, y = s
        if not isinstance(x, list) or not isinstance(y, list) or not x or len(x) != len(y):
            return None
        for v in (*x, *y):
            if type(v) is not int or not 0 <= v <= 255:
                return None
    return drawing


def load(cat: str, limit: int) -> list[tuple[str, list]]:
    rows, seen = [], set()
    with open(CACHE / "quickdraw" / f"{slug(cat)}.ndjson", encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if not isinstance(d, dict) or d.get("recognized") is not True or d.get("word") != cat:
                continue
            key = str(d.get("key_id"))
            if not re.fullmatch(r"\d{1,20}", key) or key in seen:
                continue
            s = clean(d.get("drawing"))
            if s is None:
                continue
            seen.add(key)
            rows.append((key, s))
            if len(rows) >= limit:
                break
    return rows


def paint(strokes: list, size: int, pad: float, thickness: int, aa: bool = True) -> np.ndarray:
    """White lines on black, centred, the 0..255 box scaled to the image without the padding."""
    img = np.zeros((size, size), np.uint8)
    xs = [v for s in strokes for v in s[0]]
    ys = [v for s in strokes for v in s[1]]
    k = (size - 2 * pad) / 255.0
    ox = size / 2 - k * (min(xs) + max(xs)) / 2
    oy = size / 2 - k * (min(ys) + max(ys)) / 2
    for s in strokes:
        p = np.stack([np.asarray(s[0], float) * k + ox, np.asarray(s[1], float) * k + oy], 1)
        q = np.round(p * 16).astype(np.int32).reshape(-1, 1, 2)
        if len(q) == 1:
            q = np.concatenate([q, q])
        cv2.polylines(img, [q], False, 255, thickness, cv2.LINE_AA if aa else cv2.LINE_8, 4)
    return img


def enclosed(strokes: list, w: int, h: int) -> float:
    """Share of the bounding box that stays enclosed (colourable) when gaps of about 5 units are closed."""
    img = paint(strokes, 280, 12, 6, aa=False)
    img[img > 0] = 255
    ink = int(np.count_nonzero(img))
    cv2.floodFill(img, None, (0, 0), 128)
    outside = int(np.count_nonzero(img == 128))
    return max(0.0, (280 * 280 - outside - ink) / max(1.0, w * h * (256 / 255) ** 2))


def measure(strokes: list) -> list[float]:
    xs = [v for s in strokes for v in s[0]]
    ys = [v for s in strokes for v in s[1]]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    ink, scribble, turns, points = 0.0, 0.0, 0, 0
    for s in strokes:
        p = np.stack([np.asarray(s[0], float), np.asarray(s[1], float)], 1)
        points += len(p)
        if len(p) < 2:
            continue
        d = np.diff(p, axis=0)
        ln = np.hypot(d[:, 0], d[:, 1])
        total = float(ln.sum())
        ink += total
        span = float(np.ptp(p[:, 0]) + np.ptp(p[:, 1]))
        scribble = max(scribble, total / max(span, 20.0))
        if len(d) > 1:
            dot = (d[1:] * d[:-1]).sum(1)
            norm = ln[1:] * ln[:-1]
            turns += int(np.count_nonzero((norm > 12) & (dot < -0.5 * norm)))  # sharper than 120 degrees
    return [len(strokes), points, w, h, ink / max(1, w + h), scribble, turns, points / max(1.0, ink),
            enclosed(strokes, w, h)]


def loose_ends(strokes: list) -> float:
    """Share of the ends of the longer strokes that touch nothing: unfinished outlines, a door without a side."""
    lines = []
    for k, s in enumerate(strokes):
        p = np.stack([np.asarray(s[0], float), np.asarray(s[1], float)], 1)
        if len(p) < 2:
            continue
        cum = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
        if cum[-1] < 1:
            continue
        t = np.linspace(0, cum[-1], max(2, int(cum[-1] / 4) + 1))
        lines.append((np.stack([np.interp(t, cum, p[:, 0]), np.interp(t, cum, p[:, 1])], 1), np.full(len(t), k), t))
    if not lines:
        return 1.0
    pts, owner, along = (np.concatenate([ln[i] for ln in lines]) for i in range(3))
    ends = loose = 0
    for q, k, t in lines:
        if t[-1] < 25:  # eyes, dots, other small details
            continue
        for e, te in ((q[0], 0.0), (q[-1], t[-1])):
            other = (owner != k[0]) | (np.abs(along - te) > 30)
            ends += 1
            loose += not (other.any() and float(((pts[other] - e) ** 2).sum(1).min()) < 100)
    return loose / max(ends, 1)


def areas(strokes: list) -> int:
    """Number of separate areas to colour (a house with a door and a window has more than an empty one)."""
    img = paint(strokes, 280, 12, 4, aa=False)
    free = (img == 0).astype(np.uint8)
    n, _, stats, _ = cv2.connectedComponentsWithStats(free, connectivity=4)
    outside = int(np.argmax([stats[i, cv2.CC_STAT_LEFT] == 0 and stats[i, cv2.CC_STAT_TOP] == 0 and
                             stats[i, cv2.CC_STAT_WIDTH] == 280 for i in range(n)]))
    return sum(1 for i in range(1, n) if i != outside and stats[i, cv2.CC_STAT_AREA] >= 90)


def features(cat: str) -> tuple[str, int]:
    cv2.setNumThreads(1)
    rows = load(cat, 2400)
    m = np.array([measure(s) for _, s in rows], np.float32)
    r = np.stack([cv2.resize(paint(s, 64, 3, 2), (32, 32), interpolation=cv2.INTER_AREA) for _, s in rows])
    out = CACHE / "features"
    out.mkdir(parents=True, exist_ok=True)
    np.savez(out / f"{slug(cat)}.npz", measures=m, rasters=r)
    write_json(out / f"{slug(cat)}.json", rows)
    return cat, len(rows)


# ---------------------------------------------------------------------------------------------- classifier

def cmd_classify(args) -> None:
    """Small CPU network over all categories; writes the log-probability of the right category per drawing."""
    import torch
    from torch import nn
    import torch.nn.functional as F

    torch.set_num_threads(args.threads)
    torch.manual_seed(1)
    cats = categories()
    data = [np.load(CACHE / "features" / f"{slug(c)}.npz", allow_pickle=False)["rasters"] for c in cats]
    n_train = args.train
    x = torch.from_numpy(np.concatenate([d[:n_train] for d in data]))
    y = torch.from_numpy(np.concatenate([np.full(min(n_train, len(d)), i) for i, d in enumerate(data)]))
    net = nn.Sequential(
        nn.Conv2d(1, 32, 5, stride=2, padding=2), nn.BatchNorm2d(32), nn.ReLU(),
        nn.Conv2d(32, 64, 3, stride=2, padding=1), nn.BatchNorm2d(64), nn.ReLU(),
        nn.Conv2d(64, 96, 3, padding=1), nn.BatchNorm2d(96), nn.ReLU(), nn.MaxPool2d(2),
        nn.Flatten(), nn.Linear(1536, 256), nn.ReLU(), nn.Dropout(0.1), nn.Linear(256, len(cats)))
    net = net.to(memory_format=torch.channels_last)
    batch = 512
    steps = args.epochs * (len(x) // batch)
    opt = torch.optim.AdamW(net.parameters(), lr=1e-3, weight_decay=1e-3)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=4e-3, total_steps=steps)
    t0, step = time.time(), 0
    net.train()
    while step < steps and time.time() - t0 < args.seconds:
        perm = torch.randperm(len(x))
        for i in range(0, len(x) - batch + 1, batch):
            b = perm[i:i + batch]
            loss = F.cross_entropy(net(x[b].float().div_(255).unsqueeze(1)), y[b])
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
            if step < steps - 1:
                sched.step()
            step += 1
            if step % 100 == 0:
                log(f"  step {step}/{steps} loss {loss.item():.2f} {time.time() - t0:.0f} s")
            if step >= steps or time.time() - t0 >= args.seconds:
                break
    net.eval()
    out = CACHE / "probs"
    out.mkdir(parents=True, exist_ok=True)
    held = []
    with torch.inference_mode():
        for i, d in enumerate(data):
            logits = torch.cat([net(torch.from_numpy(d[k:k + 1024]).float().div_(255).unsqueeze(1))
                                for k in range(0, len(d), 1024)])
            lp = F.log_softmax(logits, 1)
            np.save(out / f"{slug(cats[i])}.npy", lp[:, i].numpy())
            if len(d) > n_train:
                held.append(float((logits[n_train:].argmax(1) == i).float().mean()))
    if held:
        log(f"classifier: {np.mean(held):.1%} of the held-out drawings recognised, {time.time() - t0:.0f} s")


# ---------------------------------------------------------------------------------------------- rank

def pct(v: np.ndarray) -> np.ndarray:
    """Percentile rank 0..1 (ties share their mean rank)."""
    order = np.sort(v)
    lo = np.searchsorted(order, v, "left")
    hi = np.searchsorted(order, v, "right")
    return (lo + hi - 1) / 2 / max(1, len(v) - 1)


def rank(cat: str) -> tuple[str, int, float]:
    cv2.setNumThreads(1)
    rows = json.loads((CACHE / "features" / f"{slug(cat)}.json").read_text(encoding="utf-8"))
    z = np.load(CACHE / "features" / f"{slug(cat)}.npz", allow_pickle=False)
    n, points, w, h, ink, scribble, turns, rough, closed = z["measures"].T
    simple = np.median(n) <= 2
    ok = (n >= (1 if simple else 2)) & (n <= 25) & (points >= (4 if simple else 10))
    ok &= np.minimum(w, h) >= max(8, np.percentile(np.minimum(w, h), 4))
    ok &= (ink >= np.percentile(ink, 12)) & (ink <= np.percentile(ink, 93))
    ok &= (scribble <= max(3.0, np.percentile(scribble, 92)))
    ok &= turns <= np.percentile(turns, 93)
    idx = np.flatnonzero(ok)
    if len(idx) < 80:
        idx = np.arange(len(rows))
    r = np.stack([cv2.GaussianBlur(im, (0, 0), 1.3) for im in z["rasters"][idx].astype(np.float32)])
    flip = r[:, :, ::-1].reshape(len(idx), -1)
    r = r.reshape(len(idx), -1)
    nrm = np.linalg.norm(r, axis=1, keepdims=True) + 1e-6
    r, flip = r / nrm, flip / nrm
    sim = np.maximum(r @ r.T, r @ flip.T)  # a cat that looks to the left is as typical as one that looks right
    np.fill_diagonal(sim, 0)
    k = min(40, len(idx) - 1)
    dens = pct(np.partition(sim, -k, axis=1)[:, -k:].mean(1))
    detail = 0.5 * pct(ink[idx]) + 0.5 * pct(n[idx])
    detail = 1 - np.abs(detail - 0.8) / 0.8  # more detail than the median
    c = closed[idx]
    top = np.percentile(c, 85)
    weight = float(np.clip(np.median(c) / 0.10, 0, 1))  # no meaning for rain, a fence or a rake
    colour = np.clip(c / max(top, 1e-3), 0, 1)
    jitter = 0.5 * pct(rough[idx]) + 0.5 * pct(turns[idx] / np.maximum(n[idx], 1))
    score = dens + 0.7 * detail + 0.5 * weight * colour - 0.5 * np.clip((jitter - 0.5) / 0.5, 0, 1)
    score -= 0.3 * np.clip((pct(scribble[idx]) - 0.6) / 0.4, 0, 1)
    probs = CACHE / "probs" / f"{slug(cat)}.npy"
    if probs.exists():
        # Above 0.9 a drawing is simply recognisable; from there on the other criteria decide.
        lp = np.minimum(np.load(probs, allow_pickle=False)[idx], np.log(0.9))
        score += 0.7 * pct(lp) + 0.7 * np.exp(lp) - 0.5 * dens
    order = np.argsort(-score, kind="stable")[:450]
    score[order] -= 0.7 * pct(np.array([loose_ends(rows[idx[i]][1]) for i in order]))
    count = np.array([areas(rows[idx[i]][1]) for i in order])
    score[order] += 0.9 * pct(np.minimum(count, np.percentile(count, 92)))
    order = order[np.argsort(-score[order], kind="stable")]
    chosen: list[int] = []
    for limit, depth in ((0.87, 160), (0.91, 240), (0.95, 320), (1.01, 450)):  # variety, but not at any price
        for i in order[:depth]:
            if len(chosen) >= CANDIDATES:
                break
            if i not in chosen and all(sim[i, j] < limit for j in chosen):
                chosen.append(int(i))
        if len(chosen) >= CANDIDATES:
            break
    chosen.sort(key=lambda i: -score[i])
    write_json(CACHE / "candidates" / f"{slug(cat)}.json",
               [{"id": rows[idx[i]][0], "strokes": rows[idx[i]][1]} for i in chosen])
    return cat, len(idx), float(np.median(c))


def cmd_rank(args) -> None:
    cats = categories()
    t0 = time.time()
    if args.features or not all((CACHE / "features" / f"{slug(c)}.npz").exists() for c in cats):
        with mp.Pool(PROCESSES) as pool:
            counts = dict(pool.imap_unordered(features, cats))
        log(f"features: {sum(counts.values()):,} recognised drawings, at least {min(counts.values())} per category, "
            f"{time.time() - t0:.0f} s")
    if args.classifier:
        subprocess.run([sys.executable, "-I", __file__, "classify"], check=True)
    with mp.Pool(PROCESSES) as pool:
        res = pool.map(rank, cats)
    log(f"ranked {len(res)} categories, {time.time() - t0:.0f} s")


# ---------------------------------------------------------------------------------------------- sheets

def review_order() -> list[str]:
    cats = categories()
    first = [c for c in dict.fromkeys(REVIEW_ORDER) if c in cats]
    return first + [c for c in cats if c not in set(first)]


def sheet(job: tuple[int, str]) -> dict:
    cv2.setNumThreads(1)
    n, cat = job
    cands = json.loads((CACHE / "candidates" / f"{slug(cat)}.json").read_text(encoding="utf-8"))
    cell, top = 128, 34
    img = np.full((top + 5 * cell + 1, 8 * cell + 1, 3), 255, np.uint8)
    for i, c in enumerate(cands[:CANDIDATES]):
        y, x = top + (i // 8) * cell, (i % 8) * cell
        big = 255 - paint(c["strokes"], cell * 3, 27, 9)
        small = cv2.resize(big, (cell, cell), interpolation=cv2.INTER_AREA)
        img[y:y + cell, x:x + cell] = small[:, :, None]
    for i in range(6):
        cv2.line(img, (0, top + i * cell), (8 * cell, top + i * cell), (205, 205, 205), 1)
    for i in range(9):
        cv2.line(img, (i * cell, top), (i * cell, top + 5 * cell), (205, 205, 205), 1)
    for i in range(min(len(cands), CANDIDATES)):
        y, x = top + (i // 8) * cell, (i % 8) * cell
        cv2.putText(img, str(i + 1), (x + 3, y + 13), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (200, 60, 0), 1, cv2.LINE_AA)
    cv2.putText(img, f"{n:03d}  {cat}", (6, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 0, 0), 2, cv2.LINE_AA)
    png = CACHE / "sheets" / f"{n:03d}_{slug(cat)}.png"
    cv2.imwrite(str(png), img)
    return {"n": n, "category": cat, "png": str(png), "ids": [c["id"] for c in cands[:CANDIDATES]]}


def cmd_sheets(args) -> None:
    out = CACHE / "sheets"
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.png"):
        old.unlink()
    order = review_order()
    with mp.Pool(PROCESSES) as pool:
        index = pool.map(sheet, list(enumerate(order, 1)))
    # The strokes of every cell, frozen with the sheets: later ranking runs cannot shift the numbers.
    frozen = {c: json.loads((CACHE / "candidates" / f"{slug(c)}.json").read_text(encoding="utf-8")) for c in order}
    write_json(out / "candidates.json", frozen)
    (out / "index.json").write_text(json.dumps(index, indent=1), encoding="utf-8")
    log(f"{len(index)} sheets in {out}")


# ---------------------------------------------------------------------------------------------- pack

def read_picks(folder: str) -> dict[str, dict]:
    picks: dict[str, dict] = {}
    for name in sorted(glob.glob(os.path.join(folder, "picks_*.json"))):
        for cat, p in json.loads(Path(name).read_text(encoding="utf-8")).items():
            picks[cat] = p
    return picks


def cmd_pack(args) -> None:
    cats = categories()
    result: dict[str, list] = {}
    automatic, dropped = [], []
    if args.picks:
        picks = read_picks(args.picks)
        unknown = sorted(set(picks) - set(cats))
        if unknown:
            log(f"picks for unknown categories (ignored): {unknown}")
        frozen = json.loads((CACHE / "sheets" / "candidates.json").read_text(encoding="utf-8"))
    for cat in cats:
        if args.picks and cat in picks:
            p, cands = picks[cat], frozen[cat]
            keep = [i for i in dict.fromkeys(p.get("keep") or []) if type(i) is int and 1 <= i <= len(cands)]
            if p.get("drop_category") or len(keep) < 5:
                dropped.append(cat)
                continue
            result[cat] = [c for c in (cands[i - 1] for i in keep) if c["id"] not in BLOCKED_IDS][:PER_CATEGORY]
        else:
            cands = json.loads((CACHE / "candidates" / f"{slug(cat)}.json").read_text(encoding="utf-8"))
            result[cat] = [c for c in cands if c["id"] not in BLOCKED_IDS][:PER_CATEGORY]
            automatic.append(cat)
    body = json.dumps({"version": 1, "source": SOURCE, "categories": result}, separators=(",", ":")).encode()
    ASSET.parent.mkdir(parents=True, exist_ok=True)
    ASSET.write_bytes(gzip.compress(body, 9, mtime=0))
    log(f"{ASSET}: {len(result)} categories, {sum(map(len, result.values()))} drawings, "
        f"{len(body):,} bytes, {ASSET.stat().st_size:,} compressed")
    if args.picks:
        log(f"dropped after review ({len(dropped)}): {dropped}")
        log(f"no review, automatic selection ({len(automatic)}): {automatic}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("fetch", help="stream the first part of every category")
    p.add_argument("--mb", type=float, default=2.0, help="megabytes per category")
    p.add_argument("--connections", type=int, default=24)
    p.set_defaults(fn=cmd_fetch)
    p = sub.add_parser("rank", help="choose the candidates")
    p.add_argument("--features", action="store_true", help="measure the drawings again")
    p.add_argument("--classifier", action="store_true", help="train the small CPU network first")
    p.set_defaults(fn=cmd_rank)
    p = sub.add_parser("classify", help="only the network (rank uses its result from then on)")
    p.add_argument("--train", type=int, default=800, help="drawings per category for training")
    p.add_argument("--epochs", type=int, default=3)
    p.add_argument("--seconds", type=float, default=150, help="time limit for the training")
    p.add_argument("--threads", type=int, default=5)
    p.set_defaults(fn=cmd_classify)
    p = sub.add_parser("sheets", help="contact sheets for the review")
    p.set_defaults(fn=cmd_sheets)
    p = sub.add_parser("pack", help="write the asset")
    p.add_argument("--picks", help="folder with the reviewers' picks_*.json")
    p.set_defaults(fn=cmd_pack)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
