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
SKIP_ALIAS = {"polo", "replica", "comme", "nowhere", "division", "rl", "dg", "ps"}

# (English used in the prompt and in resale searches, Russian label, app kind)
KINDS = [   # English, Russian, app kind, brand-group (see GROUPS)
    ("zip-up hoodie", "зип-худи", "hoodie", 0), ("hoodie", "худи", "hoodie", 0),
    ("crewneck sweatshirt", "свитшот", "hoodie", 0), ("knit sweater", "свитер", "hoodie", 0),
    ("t-shirt", "футболка", "tee", 1), ("polo shirt", "поло", "tee", 1),
    ("button-up shirt", "рубашка", "tee", 1), ("long sleeve shirt", "лонгслив", "tee", 1),
    ("varsity jacket", "куртка-варсити", "jacket", 2), ("leather jacket", "кожаная куртка", "jacket", 2),
    ("denim jacket", "джинсовая куртка", "jacket", 2), ("puffer jacket", "пуховик", "jacket", 2),
    ("coat", "пальто", "jacket", 2), ("jacket", "куртка", "jacket", 2), ("blazer", "пиджак", "jacket", 2),
    ("jeans", "джинсы", "pants", 3), ("trousers", "брюки", "pants", 3),
    ("sweatpants", "спортивные штаны", "pants", 3), ("cargo pants", "карго", "pants", 3),
    ("shorts", "шорты", "pants", 3), ("skirt", "юбка", "other", 4), ("dress", "платье", "other", 4),
    ("sneakers", "кроссовки", "sneaker", 5), ("high-top sneakers", "высокие кеды", "sneaker", 5),
    ("boots", "сапоги или ботинки", "boot", 6), ("heels", "туфли", "boot", 6), ("belt", "ремень", "other", 8),
    ("handbag", "сумка", "other", 7), ("clutch bag", "клатч", "other", 7), ("backpack", "рюкзак", "other", 7),
    ("cap", "кепка", "other", 8), ("beanie", "шапка", "other", 8), ("sunglasses", "очки", "other", 8),
    ("ring", "кольцо", "other", 8), ("necklace", "цепочка", "other", 8), ("wallet", "кошелёк", "other", 7),
]
# brand + garment prompts ("a Valentino handbag") for the brands most often resold
GROUPS = [["sweatshirt", "hoodie"], ["t-shirt", "shirt"], ["jacket", "coat"], ["jeans", "pants"],
          ["skirt", "dress"], ["sneakers"], ["boots", "shoes"], ["handbag", "bag"], ["belt", "accessory"]]
APP_KINDS = ["hoodie", "tee", "pants", "jacket", "sneaker", "boot", "other"]
FAMOUS = set("""Champion|Guess|Coach|Tommy Hilfiger|Levi's|Nike|Adidas|Puma|Vans|Converse|UGG|Dr. Martens|Timberland|
Diesel|True Religion|Ed Hardy|Juicy Couture|Von Dutch|Carhartt|Ralph Lauren|Burberry|Versace|Moschino|Roberto Cavalli|
Dolce & Gabbana|Stone Island|Moncler|The North Face|Patagonia|Arc'teryx|Stüssy|Supreme|Palace|Off-White|Fear of God|
Amiri|Gallery Dept.|Chrome Hearts|A Bathing Ape|Kenzo|Dsquared2|Philipp Plein|Calvin Klein|Evisu|Christian Audigier|
Affliction|Vivienne Westwood|Jean Paul Gaultier|Mugler|Hysteric Glamour|Number (N)ine|Undercover|Rick Owens|
Comme des Garçons|Yohji Yamamoto|Issey Miyake|Maison Margiela|Raf Simons|Helmut Lang|Kapital|Visvim|Mastermind Japan|
New Balance|Asics|Salomon|Balenciaga|Gucci|Prada|Miu Miu|Chanel|Louis Vuitton|Dior|Celine|Saint Laurent|Hermès|Fendi|
Bottega Veneta|Loewe|Givenchy|Valentino|Alexander McQueen|Balmain|Marc Jacobs|Coach|Ksubi|Rhude|Represent|Corteiz|Trapstar|
Denim Tears|Hellstar|Broken Planet|Sp5der|Essentials|Fear of God Essentials|Acne Studios|Jacquemus|Barbour|C.P. Company|Canada Goose""".replace("\n", "").split("|"))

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
    ("in camouflage print", "камуфляж", "camo"),
    ("in leopard print", "леопардовый принт", "leopard"),
    ("in snakeskin print", "змеиный принт", "snake"),
    ("with skull print", "с черепами", "skull"),
    ("with star print", "со звёздами", "star"),
    ("in checkerboard pattern", "шахматная клетка", "checkerboard"),
    ("made of fuzzy mohair", "пушистый мохер", "mohair"),
    ("made of shiny leather", "кожаный", "leather"),
    ("made of suede", "замшевый", "suede"),
    ("with flame print", "с огнём", "flame"),
    ("in tie-dye", "тай-дай", "tie dye"),
    ("with metal chains", "с цепями", "chain"),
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


def alias_ok(name, a):
    """Aliases that name the brand on a label: acronyms (D&G, CDG) and longer forms
    (Just Cavalli, Polo Ralph Lauren). Single dictionary words would match anything."""
    if a.lower() in SKIP_ALIAS or a.lower() == name.lower():
        return False
    return ("&" in a or (a.isupper() and 2 <= len(a) <= 5)) or len(a.split()) >= 2


def calibration_photos(products):
    """Photo vectors of ordinary products, grouped by app kind."""
    import hashlib
    z = np.load(IMG_CACHE)
    emb = dict(zip(z["keys"].tolist(), z["emb"]))
    cdn = "https://cdn.shopify.com/s/files/"
    by = {k: [] for k in APP_KINDS}
    for p in products:
        i = p.get("i")
        if not i:
            continue
        u = cdn + i[1:] if i.startswith("@") else i
        e = emb.get(hashlib.sha1(u.encode()).hexdigest()[:16])
        if e is not None and p.get("k") in by and np.all(np.isfinite(e)):
            by[p["k"]].append(e.astype(np.float32))
    rng = np.random.default_rng(0)
    out = {}
    for k, L in by.items():
        if not L:
            continue
        E = np.stack(L)
        E = E[rng.choice(len(E), min(800, len(E)), replace=False)]
        out[k] = E / np.linalg.norm(E, axis=1, keepdims=True)
    return out


def main():
    fetch_model()
    ens = encoder()
    B = json.loads((PROTO / "brands.json").read_text(encoding="utf-8"))
    brands = [b["n"] for b in B]
    rows, rb, rg, T = [], [], [], []
    # 1) every brand, by name
    T.append(ens(BRAND_T, brands)); rb += list(range(len(B))); rg += [-1] * len(B)
    # 2) label aliases
    al = [(i, a) for i, b in enumerate(B) for a in b.get("a", []) if alias_ok(b["n"], a)]
    T.append(ens(BRAND_T, [a for _, a in al])); rb += [i for i, _ in al]; rg += [-1] * len(al)
    # 3) brand + garment for the most resold brands
    fam = [i for i, b in enumerate(B) if b["av"] == "high" or b["$"] == "$$$$" or b["s"] == "contemporary" or b["n"] in FAMOUS]
    for g, nouns in enumerate(GROUPS):
        e = np.stack([ens_pair(ens, nn, [B[i]["n"] for i in fam]) for nn in nouns]).mean(0)
        T.append(e / np.linalg.norm(e, axis=1, keepdims=True)); rb += fam; rg += [g] * len(fam)
    TB = np.concatenate(T)
    TK = ens(KIND_T, [k[0] for k in KINDS])
    TC = ens(COLOUR_T, [c[0] for c in COLOURS])
    TD = ens(DETAIL_T, [d[0] for d in DETAILS])

    # Calibration: the average score of each row on ordinary product photos
    # (every kind weighted equally) is subtracted in the app, so names that
    # look like everything ("... Jeans", "Polo ...") do not win on every photo.
    if not IMG_CACHE.exists():
        print("run ingest/image_index.py first (needs its photo cache)", file=sys.stderr)
        return 1
    photos = calibration_photos(json.loads((PROTO / "products.json").read_text(encoding="utf-8")))
    kinds = [k for k in APP_KINDS if k in photos]
    cal = np.stack([(photos[k] @ TB.T).mean(0) for k in kinds]).mean(0).astype(np.float32)   # one per row, kinds weighted equally

    M = np.concatenate([TB, TK, TC, TD])
    sc = np.abs(M).max(axis=1) / 127
    q = np.clip(np.round(M / sc[:, None]), -127, 127).astype(np.int8)
    (PROTO / "zs.bin").write_bytes(q.tobytes())
    b64 = lambda a: base64.b64encode(np.ascontiguousarray(a, dtype="<f4").tobytes()).decode()
    meta = {"model": "Xenova/mobileclip_s0", "v": 3, "dim": 512,
            "built": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "brands": brands, "rb": rb, "rg": rg, "groups": [g[0] for g in GROUPS],
            "kinds": KINDS, "colours": COLOURS, "details": DETAILS,
            "scale": b64(sc), "cal": b64(cal)}
    (PROTO / "zs.json").write_text(json.dumps(meta, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(brands)} brands, {len(al)} aliases, {len(fam)} brands x {len(GROUPS)} garment groups, "
          f"{len(rb)} brand rows -> zs.bin {q.nbytes / 1e6:.2f} MB")
    return 0


def ens_pair(ens, noun, names):
    """Average of a few "<brand> + <garment>" phrasings."""
    return ens(["a " + noun + " by {}.", "a photo of a {} " + noun + ".", "a " + noun + " with the {} logo."], names)


if __name__ == "__main__":
    sys.exit(main())
