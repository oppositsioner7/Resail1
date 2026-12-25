#!/usr/bin/env python3
"""Build the photo-search index for Lurk.

For every product photo in prototype/products.json, and every eBay listing
photo in prototype/resale.json, this computes a MobileCLIP
image embedding (the same model the app runs on the phone, from
prototype/vendor/models), shrinks it to a compact vector and writes:

    prototype/vis.bin   int8 vectors, one row per product (N x DIM)
    prototype/vis.json  product ids in row order + the projection the app
                        applies to the photo the person takes

Embeddings are cached by image URL in .cache/img_emb.npz, so a refresh only
processes new photos.

    pip install onnxruntime pillow numpy
    python3 ingest/image_index.py
"""
import base64
import concurrent.futures as cf
import hashlib
import io
import re
import json
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
PROTO = ROOT / "prototype"
MODEL = PROTO / "vendor/models/Xenova/mobileclip_s0/onnx/vision_model_fp16.onnx"
CACHE = ROOT / ".cache" / "img_emb_fp16.npz"   # new model -> new cache
CDN = "https://cdn.shopify.com/s/files/"
SIZE = 256          # MobileCLIP S0 input (preprocessor_config.json)
DIM = 128           # stored vector size after projection
WORKERS = 8
UA = "LurkImageIndex/1.0 (+https://oppositsioner7.github.io/Resail1/)"


def full_url(i):
    return CDN + i[1:] if i.startswith("@") else i


def small_url(u):
    # Shopify's CDN resizes on request; 320px is plenty for a 256px model input.
    if "cdn.shopify.com" in u:
        return u + ("&" if "?" in u else "?") + "width=320"
    if "i.ebayimg.com" in u:
        return re.sub(r"/s-l\d+\.", "/s-l400.", u)
    return u


def key(u):
    return hashlib.sha1(u.encode()).hexdigest()[:16]


def fetch(u):
    for attempt in range(3):
        try:
            req = urllib.request.Request(small_url(u), headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read()
        except Exception:
            if attempt == 2:
                return None
            time.sleep(1 + attempt)


def prep(data):
    """Same steps as the app's CLIPFeatureExtractor: RGB, shortest edge 256
    (bilinear), centre crop 256, scale to 0..1, no mean/std normalisation."""
    im = Image.open(io.BytesIO(data)).convert("RGB")
    w, h = im.size
    s = SIZE / min(w, h)
    im = im.resize((max(SIZE, round(w * s)), max(SIZE, round(h * s))), Image.BILINEAR)
    w, h = im.size
    l, t = (w - SIZE) // 2, (h - SIZE) // 2
    im = im.crop((l, t, l + SIZE, t + SIZE))
    return (np.asarray(im, dtype=np.float32) / 255.0).transpose(2, 0, 1)


def load_cache():
    if CACHE.exists():
        z = np.load(CACHE)
        return dict(zip(z["keys"].tolist(), z["emb"]))
    return {}


def save_cache(c):
    CACHE.parent.mkdir(exist_ok=True)
    keys = np.array(list(c.keys()))
    emb = np.stack(list(c.values())).astype(np.float16) if c else np.zeros((0, 512), np.float16)
    np.savez_compressed(CACHE, keys=keys, emb=emb)


def main():
    products = json.loads((PROTO / "products.json").read_text(encoding="utf-8"))
    rows = [(p["id"], full_url(p["i"])) for p in products if p.get("i")]
    rs = PROTO / "resale.json"
    if rs.exists():   # eBay listings: the app finds them by photo too
        resale = json.loads(rs.read_text(encoding="utf-8"))
        rows += [(r["id"], r["i"]) for r in resale
                 if isinstance(r.get("i"), str) and r["i"].startswith("https://i.ebayimg.com/")]
    cache = load_cache()
    todo = sorted({u for _, u in rows if key(u) not in cache})
    print(f"{len(rows)} products and listings with photos, {len(todo)} new photos to embed")

    sess = ort.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])
    inp = sess.get_inputs()[0].name
    out_names = [o.name for o in sess.get_outputs()]
    out_i = out_names.index("image_embeds") if "image_embeds" in out_names else 0

    def load(u):
        d = fetch(u)
        if d is None:
            return u, None
        try:
            return u, prep(d)
        except Exception:
            return u, None

    failed, done, t0 = 0, 0, time.time()
    with cf.ThreadPoolExecutor(WORKERS) as ex:
        batch = []
        for u, x in ex.map(load, todo):
            if x is None:
                failed += 1
                continue
            batch.append((u, x))
            if len(batch) == 32:
                done += run(sess, inp, out_i, batch, cache)
                batch = []
                if done % 1024 == 0:
                    print(f"  {done}/{len(todo)} in {time.time() - t0:.0f}s")
                    save_cache(cache)
        if batch:
            done += run(sess, inp, out_i, batch, cache)
    live = {key(u) for _, u in rows}   # drop sold listings so the cache stays small
    cache = {k: v for k, v in cache.items() if k in live}
    save_cache(cache)
    print(f"embedded {done}, failed {failed}, {time.time() - t0:.0f}s")

    ids, vecs = [], []
    for pid, u in rows:
        e = cache.get(key(u))
        if e is not None and np.all(np.isfinite(e)) and np.any(e):
            ids.append(pid)
            vecs.append(e.astype(np.float32))
    if len(vecs) < DIM:
        print("not enough photos for an index", file=sys.stderr)
        return 1
    E = np.stack(vecs)
    E /= np.linalg.norm(E, axis=1, keepdims=True)
    # The app keeps a person's taste as a vector in this space, so the axes must stay the same
    # from one refresh to the next: reuse the saved ones, compute them only the first time.
    old = saved_axes()
    if old:
        mean, P = old
    else:
        mean = E.mean(axis=0)
        # principal directions of the photo vectors (eigen-decomposition of the covariance)
        w, V = np.linalg.eigh(np.cov((E - mean).T.astype(np.float64)))
        P = V[:, np.argsort(w)[::-1][:DIM]].astype(np.float32)   # 512 x DIM
    Z = (E - mean) @ P
    Z /= np.linalg.norm(Z, axis=1, keepdims=True)
    q = np.clip(np.round(Z * 127), -127, 127).astype(np.int8)
    (PROTO / "vis.bin").write_bytes(q.tobytes())
    b64 = lambda a: base64.b64encode(np.ascontiguousarray(a, dtype="<f4").tobytes()).decode()
    meta = {"model": "Xenova/mobileclip_s0", "dim": DIM, "n": len(ids),
            "built": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mean": b64(mean), "proj": b64(P), "ids": ids}
    (PROTO / "vis.json").write_text(json.dumps(meta, separators=(",", ":")), encoding="utf-8")
    print(f"index: {len(ids)} products x {DIM} -> vis.bin {q.nbytes / 1e6:.1f} MB")
    add_taste(ids, E)
    return 0


def saved_axes():
    f = PROTO / "vis.json"
    if not f.exists():
        return None
    m = json.loads(f.read_text(encoding="utf-8"))
    if m.get("model") != "Xenova/mobileclip_s0" or m.get("dim") != DIM:
        return None
    a = lambda k: np.frombuffer(base64.b64decode(m[k]), dtype="<f4")
    return a("mean"), a("proj").reshape(-1, DIM)


def add_taste(ids, E):
    """Score every photo by how close it looks to the reference photos in
    ingest/taste.json (what the default feed should look like) and store it as
    "v" (0..100) on products.json and resale.json rows. The app ranks the feed
    with it, separately within each kind of garment."""
    tf = Path(__file__).resolve().parent / "taste.json"
    if not tf.exists():
        return
    t = json.loads(tf.read_text())
    R = np.frombuffer(base64.b64decode(t["emb"]), dtype="<f4").reshape(t["n"], -1)
    R = R / np.linalg.norm(R, axis=1, keepdims=True)
    S = E @ R.T
    S.sort(axis=1)
    v = dict(zip(ids, np.clip(np.round(S[:, -2:].mean(axis=1) * 100), 0, 100).astype(int).tolist()))
    for name in ("products.json", "resale.json"):
        f = PROTO / name
        if not f.exists():
            continue
        rows = json.loads(f.read_text(encoding="utf-8"))
        for r in rows:
            if r.get("id") in v:
                r["v"] = v[r["id"]]
            else:
                r.pop("v", None)
        f.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"taste scores for {len(v)} photos")


def run(sess, inp, out_i, batch, cache):
    x = np.stack([b[1] for b in batch])
    e = sess.run(None, {inp: x})[out_i]
    n = 0
    for (u, _), v in zip(batch, e):
        nv = np.linalg.norm(v)
        if np.isfinite(nv) and nv > 0 and np.all(np.isfinite(v)):   # skip broken photos
            cache[key(u)] = (v / nv).astype(np.float16)
            n += 1
    return n


if __name__ == "__main__":
    sys.exit(main())
