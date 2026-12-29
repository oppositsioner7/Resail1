"""Pull real products and prices from brand stores that run on Shopify.

Shopify stores publish their catalogue at https://<store>/products.json.
For every store in ingest/sources.json this script:
  1. checks robots.txt and skips the store if /products.json is disallowed,
  2. reads the store currency (/meta.json, then /cart.js),
  3. pages through /products.json (250 products a page, polite delay),
  4. keeps only products that are in stock and normalises them,
and writes:
  data/products/<host>.json   full normalised products per store
  prototype/products.json     compact list used by the prototype
  data/ingest-report.json     what worked and what failed, per store

Usage:
  python3 ingest/shopify.py                 # all stores
  python3 ingest/shopify.py alurehope.us    # only these hosts
"""
import json
import re
import sys
import time
import urllib.error
import urllib.request
import urllib.robotparser
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vibe import Catalog  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
UA = "LurkBot/0.1 (product discovery; respects robots.txt)"
DELAY = 1.0          # seconds between requests to the same store
MAX_PAGES = 8        # up to 2000 products per store
MAX_PAGES_RETAILER = 80  # multi-brand stores are large; only taste-fit brands are kept
TIMEOUT = 20

KINDS = [  # (kind, keywords) checked in order against product type + title
    ("sneaker", ["sneaker", "trainer", "runner"]),
    ("boot", ["boot"]),
    ("hoodie", ["hoodie", "hooded", "zip up", "zip-up", "zipup", "sweatshirt", "crewneck", "crew neck"]),
    ("jacket", ["jacket", "coat", "parka", "puffer", "bomber", "varsity", "vest", "gilet", "blazer"]),
    ("pants", ["jean", "denim", "pant", "trouser", "cargo", "short", "sweatpant", "jogger", "flare"]),
    ("tee", ["tee", "t-shirt", "shirt", "top", "tank", "longsleeve", "long sleeve", "polo", "jersey", "knit", "sweater", "thermal"]),
]
SKIP = ["order protection", "worry-free", "worry free", "make up the difference", "price difference", "shipping fee", "discord member", "deluxe papers", "parfum", "perfume", "fragrance", "eau de ", "candle", "gift card", "giftcard", "e-gift", "shipping protection", "route package", "insurance", "sticker", "donation"]


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json,text/plain,*/*"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read().decode("utf-8", "replace")


def allowed(host):
    rp = urllib.robotparser.RobotFileParser()
    try:
        rp.parse(get(f"https://{host}/robots.txt").splitlines())
    except Exception:
        return True  # no robots.txt: allowed
    return rp.can_fetch(UA, f"https://{host}/products.json")


def currency(host):
    for path, key in (("/meta.json", "currency"), ("/cart.js", "currency")):
        try:
            c = json.loads(get(f"https://{host}{path}")).get(key)
            if isinstance(c, str) and re.fullmatch(r"[A-Z]{3}", c):
                return c
        except Exception:
            pass
    return ""


# Clear signals checked before the keyword list ("High Top" is not a top,
# "Boot Cut Jeans" are not boots, "Nike Blazer" is a shoe).
KIND_FIRST = [
    ("pants", re.compile(r"jeans|\bjean\b|boot ?cut|denim pants?")),
    ("boot", re.compile(r"\bboots?\b|stiefel|booties|\bbotas?\b")),
    ("sneaker", re.compile(r"sneakers?|trainers?|chuck ?(70|taylor)|all ?star|old skool|sk8|air force|air max|\bdunks?\b|jordan \d|samba|gazelle|campus 00|slip-?on|nike blazer|\bshoes?\b|schuhe")),
    ("jacket", re.compile(r"jacket|puffer|bomber|parka|\bcoat\b|gilet|windbreaker|anorak")),
    ("pants", re.compile(r"jeans|\bjean\b|denim pants?|trousers?|cargos?|chinos?|corduroys?|sweatpants?|joggers?|cordhose|\bpants?\b|(boot ?cut|flare|baggy) denim")),
]


def kind_of(p):
    text = f"{p.get('product_type', '')} {p.get('title', '')}".lower()
    for kind, rx in KIND_FIRST:
        if rx.search(text):
            return kind
    for kind, words in KINDS:
        if any(re.search(r"\b" + re.escape(w) + (r"(?!cut|leg)" if w == "boot" else ""), text) for w in words):
            return kind
    return "other"


def money(v):
    try:
        x = float(v)
        return round(x, 2) if x > 0 else None
    except (TypeError, ValueError):
        return None


def size_option(p):
    """Index (1-3) of the product option that holds sizes, or 0."""
    for i, o in enumerate(p.get("options") or [], 1):
        if isinstance(o, dict) and re.search(r"size|taille|größe|サイズ", str(o.get("name", "")), re.I):
            return i
    return 1 if len(p.get("options") or []) == 1 else 0


def normalise(p, brand, host, cur, checked, store=None):
    """Turn one Shopify product into a Lurk product, or None if it should be skipped.

    For a multi-brand retailer pass store={'name', 'region', 'catalog'}: the brand
    then comes from the product's vendor, and only brands that fit Lurk's taste stay."""
    if store:
        brand = store["catalog"].vibe_brand(p.get("vendor"))
        if not brand:
            return None
    title = (p.get("title") or "").strip()
    if not title or any(s in title.lower() for s in SKIP):
        return None
    variants = [v for v in (p.get("variants") or []) if isinstance(v, dict)]
    live = [v for v in variants if v.get("available") is True]
    if not live:
        return None
    prices = [money(v.get("price")) for v in live if money(v.get("price"))]
    if not prices:
        return None
    price = min(prices)
    cheapest = next(v for v in live if money(v.get("price")) == price)
    was = money(cheapest.get("compare_at_price"))
    si = size_option(p)
    sizes = list(dict.fromkeys(str(v.get(f"option{si}")) for v in live if si and v.get(f"option{si}")))
    imgs = p.get("images") or []
    handle = p.get("handle") or ""
    return {
        "id": f"{host}:{p.get('id')}",
        "brand": brand,
        "title": title,
        "kind": kind_of(p),
        "type": p.get("product_type") or "",
        "price": price,
        "compareAt": was if was and was > price else None,
        "currency": cur,
        "sizes": sizes[:20],
        "url": f"https://{host}/products/{handle}",
        "image": imgs[0].get("src", "") if imgs and isinstance(imgs[0], dict) else "",
        "tags": (p.get("tags") if isinstance(p.get("tags"), list) else str(p.get("tags") or "").split(", "))[:15],
        "publishedAt": p.get("published_at") or "",
        "checkedAt": checked,
        **({"store": store["name"], "region": store["region"]} if store else {}),
    }


def pull(source, catalog=None):
    host, brand = source["host"], source.get("brand") or source.get("store")
    store = {"name": source["store"], "region": source.get("region", "US"), "catalog": catalog} if source.get("store") else None
    rep = {"brand": brand, "host": host, "ok": False, "products": 0, "error": ""}
    try:
        if not allowed(host):
            rep["error"] = "robots.txt disallows /products.json"
            return [], rep
        time.sleep(DELAY)
        cur = currency(host)
        out = []
        for page in range(1, (MAX_PAGES_RETAILER if store else MAX_PAGES) + 1):
            time.sleep(DELAY)
            data = json.loads(get(f"https://{host}/products.json?limit=250&page={page}"))
            batch = data.get("products") or []
            checked = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            out += [x for x in (normalise(p, brand, host, cur, checked, store) for p in batch) if x]
            if len(batch) < 250 or len(out) >= source.get("max", 10 ** 6):
                break
        out = out[:source.get("max")]
        rep.update(ok=True, products=len(out), currency=cur)
        return out, rep
    except urllib.error.HTTPError as e:
        rep["error"] = f"HTTP {e.code} (store may not be on Shopify or blocks feeds)"
    except Exception as e:  # network, JSON, timeouts
        rep["error"] = f"{type(e).__name__}: {e}"[:200]
    return [], rep


def compact(x):
    out = {"id": x["id"], "b": x["brand"], "n": x["title"], "k": x["kind"], "p": x["price"], "w": x["compareAt"],
           "c": x["currency"], "s": x["sizes"][:12], "t": x["checkedAt"],
           # shortened to keep the app's data file small; the app expands both
           "u": x["url"].replace(f"https://{x['id'].split(':')[0]}/products", "", 1),
           "i": x["image"].replace("https://cdn.shopify.com/s/files/", "@", 1)}
    if x.get("store"):
        out.update(st=x["store"], r=x["region"])
    return out


def main(argv):
    cfg = json.loads((ROOT / "ingest" / "sources.json").read_text())
    sources = cfg["shopify"] + cfg.get("retailers", [])
    catalog = Catalog()
    if argv:
        sources = [s for s in sources if s["host"] in argv]
    outdir = ROOT / "data" / "products"
    outdir.mkdir(parents=True, exist_ok=True)
    reports = []
    for s in sources:
        items, rep = pull(s, catalog)
        reports.append(rep)
        print(f"{'OK  ' if rep['ok'] else 'FAIL'} {s['host']:<24} {rep['products']:>5} {rep.get('currency', '')} {rep['error']}")
        if rep["ok"]:
            (outdir / f"{s['host']}.json").write_text(json.dumps(items, ensure_ascii=False, indent=1))
    # rebuild the compact file from every store file on disk (keeps stores not refreshed this run)
    allp = []
    for f in sorted(outdir.glob("*.json")):
        allp += [compact(x) for x in json.loads(f.read_text())]
    (ROOT / "prototype" / "products.json").write_text(json.dumps(allp, ensure_ascii=False, separators=(",", ":")))
    (ROOT / "data" / "ingest-report.json").write_text(json.dumps(
        {"ranAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "stores": reports}, ensure_ascii=False, indent=1))
    print(f"total products in prototype/products.json: {len(allp)}")


if __name__ == "__main__":
    main(sys.argv[1:])
