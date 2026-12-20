#!/usr/bin/env python3
"""Build the "what is it" vocabulary for Lurk's photo search.

MobileCLIP puts photos and text in the same space, so a photo can be compared
with short texts such as "a Chanel logo" or "a photo of a polo shirt". This
script runs MobileCLIP's text model once, offline, for every brand in
prototype/brands.json and for a fixed list of garment types, colours and
details. The phone then only needs the (small) image model.

Writes:
    prototype/zs.bin   int8 text vectors, 512 per row
    prototype/zs.json  row labels, per-row scales and per-brand calibration

Run it again when brands.json changes. Needs the text model and tokenizer
(about 170 MB, not committed):

    pip install onnxruntime numpy "tokenizers==0.21.1"
    python3 ingest/text_index.py          # downloads them into .cache/clip
"""
import base64
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

ROOT = Path(__file__).resolve().parent.parent
PROTO = ROOT / "prototype"
CLIP = ROOT / ".cache" / "clip"
HF = "https://huggingface.co/Xenova/mobileclip_s0/resolve/main/"
IMG_CACHE = ROOT / ".cache" / "img_emb_fp16.npz"   # written by image_index.py

# (English used in the prompt and in resale searches, Russian label, app kind)
KINDS = [
    ("zip-up hoodie", "зип-худи", "hoodie"), ("hoodie", "худи", "hoodie"),
    ("crewneck sweatshirt", "свитшот", "hoodie"), ("knit sweater", "свитер", "hoodie"),
    ("t-shirt", "футболка", "tee"), ("polo shirt", "поло", "tee"),
    ("button-up shirt", "рубашка", "tee"), ("long sleeve shirt", "лонгслив", "tee"),
    ("varsity jacket", "куртка-варсити", "jacket"), ("leather jacket", "кожаная куртка", "jacket"),
    ("denim jacket", "джинсовая куртка", "jacket"), ("puffer jacket", "пуховик", "jacket"),
    ("coat", "пальто", "jacket"), ("jacket", "куртка", "jacket"), ("blazer", "пиджак", "jacket"),
    ("jeans", "джинсы", "pants"), ("trousers", "брюки", "pants"),
    ("sweatpants", "спортивные штаны", "pants"), ("cargo pants", "карго", "pants"),
    ("shorts", "шорты", "pants"), ("skirt", "юбка", "other"), ("dress", "платье", "other"),
    ("sneakers", "кроссовки", "sneaker"), ("high-top sneakers", "высокие кеды", "sneaker"),
    ("boots", "ботинки", "boot"), ("belt", "ремень", "other"), ("bag", "сумка", "other"),
    ("cap", "кепка", "other"), ("beanie", "шапка", "other"), ("sunglasses", "очки", "other"),
    ("ring", "кольцо", "other"), ("necklace", "цепочка", "other"), ("wallet", "кошелёк", "other"),
]
COLOURS = [
    ("black", "чёрный"), ("white", "белый"), ("grey", "серый"), ("navy", "тёмно-синий"),
    ("blue", "синий"), ("brown", "коричневый"), ("beige", "бежевый"), ("green", "зелёный"),
    ("red", "красный"), ("pink", "розовый"), ("yellow", "жёлтый"), ("purple", "фиолетовый"),
]
# the first word list goes into the resale search when the detail is clear
DETAILS = [
    ("with cross patches", "с нашивками-крестами", "cross patch"),
    ("with metal studs", "с заклёпками", "studded"),
    ("with embroidered logo", "с вышитым логотипом", ""),
    ("with large graphic print", "с большим принтом", "graphic"),
    ("faded washed distressed", "потёртый, с эффектом стирки", "distressed"),
    ("with rhinestones", "со стразами", "rhinestone"),
    ("with contrast stripes", "с контрастными полосками", ""),
    ("plain minimal", "без принта", ""),
]
BRAND_T = ["a photo of {} clothing.", "a {} logo.", "a product photo by {}.", "{} fashion item."]
KIND_T = ["a photo of a {}.", "a product photo of a {}.", "a {} on a person."]
COLOUR_T = ["a photo of a {} clothing item.", "a {} garment."]
DETAIL_T = ["a photo of clothing {}.", "a garment {}."]


def fetch_model():
    CLIP.mkdir(parents=True, exist_ok=True)
    for f in ("onnx/text_model.onnx", "tokenizer.json"):
        dst = CLIP / Path(f).name
        if not dst.exists():
            print("downloading", f)
            urllib.request.urlretrieve(HF + f, dst)


def encoder():
    tok = Tokenizer.from_file(str(CLIP / "tokenizer.json"))
    sess = ort.InferenceSession(str(CLIP / "text_model.onnx"), providers=["CPUExecutionProvider"])

    def enc(texts):
        out = []
        for i in range(0, len(texts), 64):
            batch = tok.encode_batch(texts[i:i + 64])
            ids = np.zeros((len(batch), 77), dtype=np.int64)   # pad id 0, as the tokenizer does
            for j, e in enumerate(batch):
                t = e.ids[:77]
                ids[j, :len(t)] = t
            out.append(sess.run(None, {"input_ids": ids})[0])
        e = np.concatenate(out).astype(np.float32)
        return e / np.linalg.norm(e, axis=1, keepdims=True)

    def ensemble(templates, words):
        e = np.stack([enc([t.format(w) for w in words]) for t in templates]).mean(0)
        return e / np.linalg.norm(e, axis=1, keepdims=True)
    return ensemble


def main():
    fetch_model()
    ens = encoder()
    brands = [b["n"] for b in json.loads((PROTO / "brands.json").read_text(encoding="utf-8"))]
    TB = ens(BRAND_T, brands)
    TK = ens(KIND_T, [k[0] for k in KINDS])
    TC = ens(COLOUR_T, [c[0] for c in COLOURS])
    TD = ens(DETAIL_T, [d[0] for d in DETAILS])

    # Some brand names score high on almost any photo. Their average score over
    # ordinary product photos is subtracted in the app (calibration).
    if not IMG_CACHE.exists():
        print("run ingest/image_index.py first (needs its photo cache)", file=sys.stderr)
        return 1
    E = np.load(IMG_CACHE)["emb"].astype(np.float32)
    E = E[np.all(np.isfinite(E), axis=1)]
    rng = np.random.default_rng(0)
    E = E[rng.choice(len(E), min(3000, len(E)), replace=False)]
    E /= np.linalg.norm(E, axis=1, keepdims=True)
    cal = (E @ TB.T).mean(0).astype(np.float32)

    M = np.concatenate([TB, TK, TC, TD])
    sc = np.abs(M).max(axis=1) / 127
    q = np.clip(np.round(M / sc[:, None]), -127, 127).astype(np.int8)
    (PROTO / "zs.bin").write_bytes(q.tobytes())
    b64 = lambda a: base64.b64encode(np.ascontiguousarray(a, dtype="<f4").tobytes()).decode()
    meta = {"model": "Xenova/mobileclip_s0", "dim": 512,
            "built": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "brands": brands, "kinds": KINDS, "colours": COLOURS, "details": DETAILS,
            "scale": b64(sc), "cal": b64(cal)}
    (PROTO / "zs.json").write_text(json.dumps(meta, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(brands)} brands, {len(KINDS)} kinds -> zs.bin {q.nbytes / 1e6:.2f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
