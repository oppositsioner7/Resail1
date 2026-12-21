"""Merge all brand research files into one database.

Reads research/brands/*.json (shared schema, see research/brands/SCHEMA.md)
plus the first indie list research/indie-brands.json, removes duplicates
(by normalised name and aliases), keeps the most complete and most confident
data, and writes:
  research/brands.json          full merged database
  prototype/brands.json         compact version used by the prototype
"""
import json
import re
import unicodedata
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "research" / "brands"
OLD = ROOT / "research" / "indie-brands.json"

SEGMENTS = ["japan-avant", "japan-street", "asia-contemporary", "eu-avant", "eu-luxury", "eu-street",
            "fr-underground", "us-designer", "us-street", "indie-insta", "techwear-outdoor",
            "sneakers-footwear", "workwear-heritage", "contemporary"]
TAGS = set("dark avant luxury punk gothic japan korea china street skate y2k rave minimal tailoring sport "
           "techwear outdoor workwear military denim grunge washed rhinestone basics archive vintage craft "
           "knit leather footwear preppy graphic artisanal".split())
CONF = {"high": 3, "medium": 2, "low": 1}
OLD_CLUSTER_TAGS = {
    "Washed Grunge & Distressed Graphics": ["grunge", "washed", "street", "graphic"],
    "Rhinestone, Y2K & Bootleg Pop": ["rhinestone", "y2k", "street", "graphic"],
    "Flared & Archive Denim": ["denim", "grunge", "y2k"],
    "Clean Heavyweight Basics": ["basics", "minimal", "street"],
    "Japanese & Korean Craft-Distressed": ["japan", "washed", "craft"],
    "Gothic / Punk / Dark": ["dark", "punk", "gothic"],
}


def norm(s):
    s = unicodedata.normalize("NFD", s.lower().replace("&", "and"))
    s = re.sub(r"[̀-ͯ]", "", s)
    s = re.sub(r"[^a-z0-9]+", "", s)
    return s


def clean_url(v):
    v = (v or "").strip()
    if not v or "unverified" in v or "unconfirmed" in v or " " in v:
        return ""
    v = re.sub(r"^https?://", "", v).strip("/")
    return v if re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}(/[^\s]*)?", v, re.I) else ""


def clean_ig(v):
    v = (v or "").strip().lstrip("@")
    if not v or "unverified" in v or "probable" in v or "unconfirmed" in v or " " in v:
        return ""
    return v if re.fullmatch(r"[A-Za-z0-9._]+", v) else ""


def from_old(b):
    tags = OLD_CLUSTER_TAGS.get(b.get("cluster", ""), [])
    name = b["name"].split(" (")[0]
    return {
        "name": name, "aliases": [], "parent": "", "country": (b.get("country") or "").replace(" (unverified)", ""),
        "city": "" if "unverified" in (b.get("city") or "") else (b.get("city") or ""), "founded": "", "designer": "",
        "segment": "indie-insta", "tags": tags, "priceTier": "", "status": "active" if b.get("confidence") != "low" else "unknown",
        "archiveValue": "low", "whereSold": "drops-only", "website": b.get("website", ""), "instagram": b.get("instagram", ""),
        "fakeStoreWarning": "fake" in (b.get("notes") or "").lower() or "counterfeit" in (b.get("notes") or "").lower(),
        "confidence": b.get("confidence", "low"), "notes": b.get("notes", ""),
    }


def fix(b, src):
    b = dict(b)
    b["name"] = (b.get("name") or "").strip()
    b["aliases"] = [a for a in (b.get("aliases") or []) if isinstance(a, str) and a.strip()]
    b["segment"] = b.get("segment") if b.get("segment") in SEGMENTS else ""
    b["tags"] = [t for t in (b.get("tags") or []) if t in TAGS]
    b["website"] = clean_url(b.get("website"))
    b["instagram"] = clean_ig(b.get("instagram"))
    b["confidence"] = b.get("confidence") if b.get("confidence") in CONF else "low"
    b["fakeStoreWarning"] = bool(b.get("fakeStoreWarning"))
    b["_src"] = [src]
    return b


def score(b):
    filled = sum(1 for k in ("country", "city", "founded", "designer", "priceTier", "website", "instagram", "notes") if b.get(k))
    return CONF[b["confidence"]] * 10 + filled


def merge(a, b):
    """Merge b into a (a is kept as the base if it scores higher)."""
    base, other = (a, b) if score(a) >= score(b) else (b, a)
    out = dict(base)
    for k, v in other.items():
        if k in ("aliases", "tags", "_src"):
            out[k] = list(dict.fromkeys((out.get(k) or []) + (v or [])))
        elif not out.get(k) and v:
            out[k] = v
    out["fakeStoreWarning"] = bool(a.get("fakeStoreWarning") or b.get("fakeStoreWarning"))
    return out


def main():
    items = []
    if OLD.exists():
        items += [fix(from_old(b), "indie-brands.json") for b in json.loads(OLD.read_text())]
    for f in sorted(SRC.glob("*.json")):
        try:
            data = json.loads(f.read_text())
        except Exception as e:  # report and skip broken files
            print(f"SKIP {f.name}: {e}", file=sys.stderr)
            continue
        items += [fix(b, f.name) for b in data if isinstance(b, dict) and b.get("name")]

    merged, index = [], {}
    for b in items:
        keys = {norm(b["name"])} | {norm(a) for a in b["aliases"] if len(norm(a)) > 3}
        hit = next((index[k] for k in keys if k in index), None)
        if hit is None:
            merged.append(b)
            pos = len(merged) - 1
        else:
            merged[hit] = merge(merged[hit], b)
            pos = hit
        for k in keys | {norm(merged[pos]["name"])}:
            index.setdefault(k, pos)

    merged.sort(key=lambda b: b["name"].lower())
    (ROOT / "research" / "brands.json").write_text(json.dumps(merged, ensure_ascii=False, indent=1))

    compact = [{
        "n": b["name"], "a": b["aliases"][:6], "p": b.get("parent", ""), "c": b.get("country", ""), "ci": b.get("city", ""),
        "y": b.get("founded", ""), "d": b.get("designer", ""), "s": b["segment"], "t": b["tags"][:6], "$": b.get("priceTier", ""),
        "st": b.get("status", ""), "av": b.get("archiveValue", ""), "w": b["website"] if b["confidence"] != "low" else "",
        "ig": b["instagram"] if b["confidence"] != "low" else "", "f": b["fakeStoreWarning"], "cf": b["confidence"],
        "no": b.get("notes", "")[:140],
    } for b in merged]
    (ROOT / "prototype" / "brands.json").write_text(json.dumps(compact, ensure_ascii=False, separators=(",", ":")))

    by_seg = {}
    for b in merged:
        by_seg[b["segment"] or "?"] = by_seg.get(b["segment"] or "?", 0) + 1
    print(f"input {len(items)} -> merged {len(merged)}")
    for k in SEGMENTS + ["?"]:
        if k in by_seg:
            print(f"  {k}: {by_seg[k]}")
    print("  with website:", sum(1 for b in merged if b["website"]), " with instagram:", sum(1 for b in merged if b["instagram"]))
    print("  fake store warnings:", sum(1 for b in merged if b["fakeStoreWarning"]))


if __name__ == "__main__":
    main()
