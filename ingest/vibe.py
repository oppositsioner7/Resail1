"""Match a retailer's vendor name to a brand in research/brands.json and decide
whether it fits Lurk's core taste (Undercover and its neighbours: Japanese and
European avant-garde, French underground, punk/dark/archive labels)."""
import json
import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEGS = {"japan-avant", "eu-avant", "fr-underground"}
TAGS = {"avant", "punk", "dark", "gothic", "archive", "artisanal", "grunge"}
EXTRA = {"jw man": "Junya Watanabe MAN"}  # retailer shorthands not in the catalog aliases


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def fits(b):
    tags = set(b.get("tags") or [])
    return b.get("confidence") != "low" and (
        b.get("segment") in SEGS or len(TAGS & tags) >= 2 or (b.get("segment") == "japan-street" and TAGS & tags))


class Catalog:
    def __init__(self, path=ROOT / "research" / "brands.json"):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        brands = data["brands"] if isinstance(data, dict) else data
        self.by_name = {b["name"]: b for b in brands}
        self.idx = {}
        for b in brands:
            for n in [b["name"], *(b.get("aliases") or [])]:
                k = norm(n)
                if len(k) >= 3:
                    self.idx.setdefault(k, b)
        for k, name in EXTRA.items():
            if name in self.by_name:
                self.idx[k] = self.by_name[name]

    def match(self, vendor):
        k = norm(vendor or "")
        if not k:
            return None
        if k in self.idx:
            return self.idx[k]
        best = None
        for n, b in self.idx.items():
            if k.startswith(n + " ") and (best is None or len(n) > len(best[0])):
                best = (n, b)
        return best[1] if best else None

    def vibe_brand(self, vendor):
        """Catalog brand name if the vendor fits Lurk's taste, else None."""
        b = self.match(vendor)
        return b["name"] if b and fits(b) else None
