#!/usr/bin/env python3
"""Build prototype/lex.json: the words that name a brand when they are read on a photo.

Sources: every brand and alias in prototype/brands.json plus ingest/signatures.txt
(slogans, sub-lines, label texts). Each word gets a weight: a rare word ("satoshi")
is proof on its own, an everyday word ("palace", "essentials") is only a hint.

    pip install wordfreq
    python3 ingest/brand_words.py       # after brands.json or signatures.txt changes
"""
import json
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROTO = ROOT / "prototype"
# real brand names or aliases that are far more often just words on a shirt or in a shop's own text
WEAK = set("original originals classic sport sports jeans denim new york london paris tokyo milano studio studios world "
           "club official company clothing apparel vintage outdoor made in usa since the logo size cotton".split())


def clean(s):
    s = "".join(c for c in unicodedata.normalize("NFD", s.lower()) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", s.replace("&", "and"))


def words(s):
    return [w for w in (clean(x) for x in re.split(r"[^\w&']+", s)) if w]


def signatures():
    """{brand: {"marks": [...], "with": [...]}}"""
    out = {}
    for line in (ROOT / "ingest" / "signatures.txt").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line[0] == "#":
            continue
        n, marks, collab = line.split("|")
        sp = lambda x: [y.strip() for y in x.split(";") if y.strip()]
        out[n] = {"marks": sp(marks), "with": sp(collab)}
    return out


def weight(text, zipf):
    """How much one text proves: rare or long is strong, a dictionary word is weak."""
    w = words(text)
    if not w or all(x in WEAK for x in w):
        return 0
    k = clean(text)
    if len(w) == 1:
        z = zipf(w[0])
        base = .35 if z >= 4.6 else .55 if z >= 3.8 else .8 if z >= 3.2 else 1
    else:
        z = min(zipf(x) for x in w)
        base = 1 if z < 4.2 or len(k) >= 12 else .7
    return base if len(k) >= 4 else base * (.8 if len(k) == 3 else .5)


def main():
    from wordfreq import zipf_frequency
    zipf = lambda w: zipf_frequency(w, "en")
    B = json.loads((PROTO / "brands.json").read_text(encoding="utf-8"))
    sig, best = signatures(), {}
    by = {clean(b["n"]): i for i, b in enumerate(B)}

    def add(i, text, k=1.0):
        c, w = clean(text), round(weight(text, zipf) * k, 2)
        if len(c) >= 2 and w >= .15 and w > best.get((c, i), 0):
            best[c, i] = w

    owners = defaultdict(set)      # a word -> brands that have it in the name
    for i, b in enumerate(B):
        for w in set(words(b["n"])):
            owners[w].add(b.get("p") or b["n"])
    for i, b in enumerate(B):
        add(i, b["n"])
        for a in b["a"]:
            add(i, a, .9)
        w = words(b["n"])
        if len(w) > 1:             # one telling word of a longer name: "Satoshi" of Satoshi Nakamoto
            for x in w:
                if len(x) >= 5 and len(owners[x]) == 1 and zipf(x) < 3.2:
                    add(i, x, .8)
    for n, s in sig.items():
        i = by.get(clean(n))
        if i is None:
            print("not in brands.json:", n, file=sys.stderr)
            continue
        for m in s["marks"]:
            add(i, m)
    names = {clean(b["n"]): b["n"] for b in B}
    collab = {str(by[clean(n)]): [names.get(clean(w), w) for w in s["with"]] for n, s in sig.items() if clean(n) in by and s["with"]}
    L = sorted([c, i, w] for (c, i), w in best.items())
    (PROTO / "lex.json").write_text(json.dumps({"brands": [b["n"] for b in B], "words": L, "with": collab},
                                               ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(L)} words for {len({i for _, i, _ in L})} of {len(B)} brands, {sum(map(len, collab.values()))} collaborations")


if __name__ == "__main__":
    main()
