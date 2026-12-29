"""Pull resale listings from eBay (official Browse API) for brands in the Lurk database.

Needs an eBay developer keyset (free, developer.ebay.com), passed as environment variables:
  EBAY_CLIENT_ID       App ID (Client ID) of a Production keyset
  EBAY_CLIENT_SECRET   Cert ID (Client Secret)
Optional:
  EBAY_CAMPAIGN_ID     eBay Partner Network campaign id -> affiliate links
  EBAY_MARKETS         comma list, default "EBAY_US,EBAY_DE,EBAY_GB"
  EBAY_SHIP_TO         country for shipping estimates, default "EE"
  EBAY_MAX_BRANDS      how many main brands to query every run, default 260 (US and DE always,
                       GB every other run), plus the popular models below x2 markets
  EBAY_ROTATE          the other ~1700 brands take turns: 1/8 of them per run, so each is
                       refreshed every two days, default on ("0" turns it off).
                       All together about 4000 of the 5000 daily Browse API calls
  EBAY_PER_BRAND       listings per brand and market, default 40

Writes:
  data/resale/ebay.json      full normalised listings
  prototype/resale.json      compact list used by the prototype
  data/ebay-report.json      counts and errors

Usage:  python3 ingest/ebay.py [brand name ...]
"""
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from shopify import kind_of  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.ebay.com"
CSA = "11450"  # Clothing, Shoes & Accessories
TIMEOUT = 25
# titles that signal fakes or "inspired" items: never shown
BAD = re.compile(r"\b(replica|reps?|1:1|ua|unauthori[sz]ed|inspired|dupe|fake|bootleg|not (authentic|original|genuine)|style of|look ?alike|custom made|homage)\b", re.I)


def norm(s):
    return re.sub(r"[^a-z0-9]+", "", s.lower().replace("&", "and"))


def token(cid, secret):
    req = urllib.request.Request(
        f"{API}/identity/v1/oauth2/token",
        data=urllib.parse.urlencode({"grant_type": "client_credentials",
                                     "scope": "https://api.ebay.com/oauth/api_scope"}).encode(),
        headers={"Authorization": "Basic " + base64.b64encode(f"{cid}:{secret}".encode()).decode(),
                 "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read())["access_token"]


def key_problems(cid, secret):
    """Hints about the keys without printing them."""
    out = []
    if "-SBX-" in cid or secret.startswith("SBX-"):
        out.append("these look like Sandbox keys; Production keys are needed")
    if cid.startswith(("PRD-", "SBX-")) and ("-PRD-" in secret or "-SBX-" in secret):
        out.append("client id and secret look swapped")
    if any(c.isspace() for c in cid + secret):
        out.append("a key contains a space or line break")
    if cid and "-PRD-" not in cid and "-SBX-" not in cid:
        out.append("EBAY_CLIENT_ID does not look like an App ID (expected ...-PRD-...)")
    if secret and not secret.startswith(("PRD-", "SBX-")):
        out.append("EBAY_CLIENT_SECRET does not look like a Cert ID (expected PRD-...)")
    return out


def ebay_reason(e):
    try:
        j = json.loads(e.read() or b"{}")
        return str(j.get("error_description") or j.get("error") or "no details")[:200]
    except Exception:
        return "no details"


def search(tok, market, q, limit, ship_to, campaign):
    params = {"q": q, "category_ids": CSA, "limit": str(limit), "sort": "newlyListed",
              "filter": "buyingOptions:{FIXED_PRICE}"}
    # eBay expects the location value URL-encoded: contextualLocation=country%3DEE
    ctx = "contextualLocation=" + urllib.parse.quote(f"country={ship_to}", safe="")
    if campaign:
        ctx = f"affiliateCampaignId={campaign}," + ctx
    req = urllib.request.Request(
        f"{API}/buy/browse/v1/item_summary/search?" + urllib.parse.urlencode(params),
        headers={"Authorization": f"Bearer {tok}", "X-EBAY-C-MARKETPLACE-ID": market,
                 "X-EBAY-C-ENDUSERCTX": ctx})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read()).get("itemSummaries") or []


# Brands whose name is also a colour: "off white" in a title is usually the colour.
COLOUR_BRANDS = {"Off-White": re.compile(r"^(?:vintage |vtg |new |nwt )?off[- ]?white\b|\bx off[- ]?white\b|\boff[- ]?white x\b|c/o|virgil|abloh", re.I)}


def matches_brand(title, brand, aliases):
    t = norm(title)
    if brand in COLOUR_BRANDS and not COLOUR_BRANDS[brand].search(title):
        return False
    return any(len(norm(n)) >= 3 and norm(n) in t for n in [brand, *aliases])


def money(m):
    try:
        return round(float(m["value"]), 2), m.get("currency", "")
    except (TypeError, KeyError, ValueError):
        return None, ""


def normalise(it, brand, aliases, market, checked):
    """One eBay item summary -> Lurk listing, or None if it should not be shown."""
    title = (it.get("title") or "").strip()
    if not title or BAD.search(title) or not matches_brand(title, brand, aliases):
        return None
    price, cur = money(it.get("price"))
    url = it.get("itemAffiliateWebUrl") or it.get("itemWebUrl") or ""
    if not price or not url.startswith("https://"):
        return None
    ship = None
    for o in it.get("shippingOptions") or []:
        v, _ = money(o.get("shippingCost"))
        if v is not None:
            ship = v if ship is None else min(ship, v)
    seller = it.get("seller") or {}
    return {
        "id": f"ebay:{it.get('itemId')}",
        "brand": brand,
        "title": title,
        "kind": kind_of({"title": title, "product_type": ""}),
        "price": price,
        "currency": cur,
        "shipping": ship,
        "condition": it.get("condition") or "",
        "url": url,
        "image": (it.get("image") or {}).get("imageUrl", ""),
        "location": (it.get("itemLocation") or {}).get("country", ""),
        "authenticityGuarantee": "AUTHENTICITY_GUARANTEE" in (it.get("qualifiedPrograms") or []),
        "sellerFeedback": seller.get("feedbackPercentage") or "",
        "sellerScore": seller.get("feedbackScore"),
        "market": market,
        "checkedAt": checked,
    }


# What people search most: models, not only brand names (each also on EBAY_DE and EBAY_GB).
POPULAR = [
    ("Nike", "Nike Air Force 1"), ("Nike", "Nike Dunk Low"), ("Nike", "Air Jordan 1"), ("Nike", "Air Jordan 4"),
    ("Nike", "Nike Air Max 95"), ("Nike", "Nike Air Max 90"), ("Nike", "Nike Air Max Plus TN"), ("Nike", "Nike Vomero 5"),
    ("Nike", "Nike tracksuit vintage"), ("Nike", "Nike ACG"), ("Adidas", "Adidas Samba"), ("Adidas", "Adidas Gazelle"),
    ("Adidas", "Adidas Campus 00s"), ("Adidas", "Adidas Spezial"), ("Adidas", "Adidas track jacket vintage"),
    ("New Balance", "New Balance 550"), ("New Balance", "New Balance 9060"), ("New Balance", "New Balance 2002R"),
    ("Asics", "Asics Gel Kayano 14"), ("Salomon", "Salomon XT-6"), ("Off-White", "Off-White hoodie"),
    ("Off-White", "Off-White sneakers"), ("Stüssy", "Stussy hoodie"), ("Stüssy", "Stussy t-shirt"),
    ("Carhartt WIP", "Carhartt Detroit jacket"), ("Carhartt WIP", "Carhartt double knee"), ("Supreme", "Supreme box logo"),
    ("Palace", "Palace hoodie"), ("Corteiz", "Corteiz cargos"), ("Trapstar", "Trapstar jacket"),
    ("Ralph Lauren", "Ralph Lauren knit"), ("Ralph Lauren", "Polo Ralph Lauren bear"), ("Stone Island", "Stone Island jacket"),
    ("C.P. Company", "CP Company goggle jacket"), ("Arc'teryx", "Arcteryx jacket"), ("The North Face", "North Face Nuptse"),
    ("Moncler", "Moncler jacket"), ("Chrome Hearts", "Chrome Hearts hoodie"), ("Vivienne Westwood", "Vivienne Westwood necklace"),
    ("Diesel", "Diesel jeans vintage"), ("Ed Hardy", "Ed Hardy"), ("True Religion", "True Religion jeans"),
    ("Evisu", "Evisu jeans"), ("Levi's", "Levis 501"), ("Dr. Martens", "Dr Martens 1460"), ("UGG", "UGG Tasman"),
    ("UGG", "UGG mini boots"), ("Timberland", "Timberland 6 inch boots"), ("Converse", "Converse Chuck 70"),
    ("Vans", "Vans Knu Skool"), ("Balenciaga", "Balenciaga Triple S"), ("Prada", "Prada nylon bag"),
    ("Miu Miu", "Miu Miu"), ("A Bathing Ape", "Bape shark hoodie"), ("Represent", "Represent hoodie"),
    ("Fear of God", "Fear of God Essentials hoodie"), ("Burberry", "Burberry nova check"), ("Lacoste", "Lacoste vintage"),
    ("Maison Margiela", "Margiela Tabi"), ("Rick Owens", "Rick Owens Geobasket"), ("Yeezy", "Yeezy 350"),
    ("Juicy Couture", "Juicy Couture tracksuit"), ("Von Dutch", "Von Dutch cap"),
    # asked for by the owner (resale of small brands and collabs)
    ("New Era", "New Era 59fifty fitted"), ("New Era", "New Era jacket"), ("American Brat", "American Brat hoodie"),
    ("Satoshi Nakamoto", "Satoshi Nakamoto Vans"), ("Satoshi Nakamoto", "Satoshi Nakamoto"),
    ("Racer Worldwide", "Racer Worldwide jeans"), ("Racer Worldwide", "Racer Worldwide"),
    ("Vans", "Vans OTW Era 95"), ("Satoshi Nakamoto", "Vans Old Skool 36 Satoshi Nakamoto"), ("Fyredwrld", "Fyredwrld"), ("Jaded London", "Jaded London jeans"),
    ("Warren Lotas", "Warren Lotas"), ("Hellstar", "Hellstar"), ("Broken Planet", "Broken Planet"),
]
POPULAR_MARKETS = ["EBAY_DE", "EBAY_GB"]


def pick_popular(db_by_name):
    """POPULAR entries whose brand is in the database, with its aliases."""
    out = []
    for brand, q in POPULAR:
        b = db_by_name.get(norm(brand))
        if b:
            out.append((b, q))
    return out


def pick_brands(limit, only):
    db = json.loads((ROOT / "research" / "brands.json").read_text())
    if only:
        want = {norm(x) for x in only}
        return [b for b in db if norm(b["name"]) in want]
    rank = {"high": 0, "medium": 1, "low": 2}
    # brands the owner showed as references always get their resale searched
    asked = [b for b in db if "user reference" in (b.get("notes") or "").lower()]
    keep = [b for b in db if b.get("confidence") != "low" and b.get("archiveValue") in ("high", "medium") and b not in asked]
    # big resale names first among the medium ones (luxury, mainstream), then the rest
    big = lambda b: 0 if b.get("priceTier") == "$$$$" or b.get("segment") in ("eu-luxury", "contemporary") else 1
    # names added only for recognition (no checked website) wait for their turn in the rotation
    keep.sort(key=lambda b: (not b.get("website") and "world-gaps.json" in (b.get("_src") or []), rank.get(b.get("archiveValue"), 3), big(b), rank.get(b.get("confidence"), 3), b["name"]))
    return asked + keep[:max(0, limit - len(asked))]


ROUNDS = 8        # runs until every rotating brand had its turn (4 runs a day -> 2 days)
ROT_KEEP = 12     # listings kept per rotating brand
ROT_HOURS = 54    # a rotating brand's listing is dropped if it was not seen again for this long


def slot_now(now):
    return (now.toordinal() * 4 + now.hour // 6) % ROUNDS


def telling_names():
    """Brands whose name proves itself in a title. "Next" or "Gap" would match anything."""
    f = ROOT / "prototype" / "lex.json"
    if not f.exists():
        return set()
    lex = json.loads(f.read_text())
    own = {norm(n): i for i, n in enumerate(lex["brands"])}
    return {k for k, i, w in lex["words"] if w >= .8 and len(k) >= 5 and own.get(k) == i}


# American brands whose name is an everyday word or very short: searched with a word that makes it clear
HINTS = dict(x.split("|") for x in """10.Deep|10 Deep streetwear hoodie;Ben Davis|Ben Davis workwear;DGK|DGK skate hoodie;DKNY|DKNY vintage;
Drew House|Drew House hoodie;ERL|ERL hoodie;FTP|FTP streetwear hoodie;FUBU|FUBU vintage jersey;Guess|Guess jeans vintage;HUF|HUF hoodie;
Ice Cream|Ice Cream BBC hoodie;JNCO|JNCO jeans;Kith|Kith hoodie;Lee|Lee jeans vintage;LRG|LRG hoodie;Miss Me|Miss Me jeans;Obey|Obey hoodie;
Only NY|Only NY hoodie;Praying|Praying brand top;Sean John|Sean John vintage;The Hundreds|The Hundreds hoodie;UNIF|UNIF clothing;
Vans|Vans hoodie jacket;DC Shoes|DC Shoes skate;K-Swiss|K-Swiss sneakers;And1|And1 basketball shorts;Starter|Starter jacket vintage;
Pro Player|Pro Player jacket vintage;'47|47 Brand hoodie cap;Fox Racing|Fox Racing hoodie;G-Unit|G-Unit clothing jeans;BKE|BKE Buckle jeans;
Element|Element skate hoodie;No Fear|No Fear shirt vintage;Roxy|Roxy hoodie y2k;Paul Frank|Paul Frank hoodie;L.A.M.B.|LAMB Gwen Stefani;
House of Deréon|House of Dereon jeans;Free People|Free People top;Aéropostale|Aeropostale hoodie;Gap|Gap hoodie vintage;J.Crew|J.Crew sweater;
Forever 21|Forever 21 y2k;Liquid Blue|Liquid Blue shirt;The Mountain|The Mountain shirt;Giant|Giant band shirt;Just Don|Just Don shorts;
Keds|Keds sneakers;LA Gear|LA Gear sneakers;Pony|Pony sneakers;DVS|DVS skate shoes;RVCA|RVCA hoodie;Kr3w|KR3W jeans;Hang Ten|Hang Ten vintage;
Big Dogs|Big Dogs shirt vintage;Bad Boy|Bad Boy shirt vintage;Pro Standard|Pro Standard hoodie;Lee Sport|Lee Sport sweatshirt vintage;
G-III Sports|G-III leather jacket;Wet Seal|Wet Seal y2k top;Lucky Brand|Lucky Brand jeans;Members Only|Members Only jacket;
L.E.I.|LEI jeans y2k;XOXO|XOXO y2k top;Boys Lie|Boys Lie hoodie;Paris Blues|Paris Blues jeans;Hot Topic|Hot Topic hoodie;
Big Johnson|Big Johnson shirt vintage;Triple 5 Soul|Triple 5 Soul hoodie""".replace("\n", "").split(";"))


def pick_rotating(db, main, telling, slot):
    """Every brand outside the main list with a telling name or a hint, split into ROUNDS parts."""
    taken = {b["name"] for b in main}
    rest = [b for b in db if b["name"] not in taken and (norm(b["name"]) in telling or b["name"] in HINTS)]
    return rest[slot::ROUNDS]


def whole_name(title, brand):
    """The brand's name as separate words ("Arne" is not in "Barneys")."""
    words = [re.escape(w) for w in re.findall(r"\w+", brand)]
    return bool(words) and re.search(r"(?<!\w)" + r"\W*".join(words) + r"(?!\w)", title, re.I) is not None


def carry_over(old, brands_now, now):
    """Rotating brands' listings from earlier runs that are still fresh enough to show."""
    keep = []
    for x in old:
        if not x.get("rot") or x["brand"] in brands_now:
            continue
        try:
            at = datetime.strptime(x["checkedAt"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except (KeyError, ValueError):
            continue
        if (now - at).total_seconds() < ROT_HOURS * 3600:
            keep.append(x)
    return keep


def compact(x):
    return {"id": x["id"], "b": x["brand"], "n": x["title"], "k": x["kind"], "p": x["price"], "c": x["currency"],
            "sh": x["shipping"], "co": x["condition"], "u": x["url"], "i": x["image"], "lo": x["location"],
            "ag": x["authenticityGuarantee"], "sf": x["sellerFeedback"], "m": x["market"], "t": x["checkedAt"]}


def main(argv):
    cid = os.environ.get("EBAY_CLIENT_ID", "").strip()
    secret = os.environ.get("EBAY_CLIENT_SECRET", "").strip()
    if not cid or not secret:
        print("EBAY_CLIENT_ID / EBAY_CLIENT_SECRET not set: skipping eBay.")
        return 0
    markets = [m.strip() for m in os.environ.get("EBAY_MARKETS", "EBAY_US,EBAY_DE,EBAY_GB").split(",") if m.strip()]
    ship_to = os.environ.get("EBAY_SHIP_TO", "EE")
    per = int(os.environ.get("EBAY_PER_BRAND", "40"))
    campaign = os.environ.get("EBAY_CAMPAIGN_ID", "")
    brands = pick_brands(int(os.environ.get("EBAY_MAX_BRANDS", "260")), argv)
    db = json.loads((ROOT / "research" / "brands.json").read_text())
    popular = [] if argv else pick_popular({norm(b["name"]): b for b in db})
    for p in key_problems(cid, secret):
        print(f"::warning::eBay keys: {p}")
    try:
        tok = token(cid, secret)
    except urllib.error.HTTPError as e:
        # Keep the old resale.json and let the rest of the refresh finish.
        print(f"::error::eBay refused the keys (HTTP {e.code}): {ebay_reason(e)}. "
              "Check that EBAY_CLIENT_ID is the Production App ID and EBAY_CLIENT_SECRET "
              "the Production Cert ID, and that the keyset is enabled on developer.ebay.com.")
        return 0
    out, seen, errors, calls = [], set(), [], 0
    now = datetime.now(timezone.utc)
    slot = slot_now(now)
    every = [m for m in markets if m != "EBAY_GB" or slot % 2 == 0 or argv]
    rot = [] if argv or os.environ.get("EBAY_ROTATE", "1") == "0" else pick_rotating(db, brands, telling_names(), slot)
    rotating = {b["name"] for b in rot}
    old_file = ROOT / "data" / "resale" / "ebay.json"
    old = json.loads(old_file.read_text()) if old_file.exists() and rot else []
    jobs = ([(b, b["name"], m) for b in brands for m in every] + [(b, q, m) for b, q in popular for m in POPULAR_MARKETS]
            + [(b, HINTS.get(b["name"], b["name"]), markets[0]) for b in rot])
    for b, q, m in jobs:
        if True:
            try:
                calls += 1
                items = search(tok, m, q, per, ship_to, campaign)
            except urllib.error.HTTPError as e:
                errors.append(f"{q} {m}: HTTP {e.code}")
                if e.code == 429:
                    time.sleep(30)
                continue
            except Exception as e:
                errors.append(f"{q} {m}: {type(e).__name__}")
                continue
            checked = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            kept = 0
            for it in items:
                x = normalise(it, b["name"], b.get("aliases") or [], m, checked)
                if b["name"] in rotating:
                    if not x or kept >= ROT_KEEP or not any(whole_name(x["title"], n) for n in [b["name"], *(b.get("aliases") or [])]):
                        continue
                    x["rot"] = True
                    kept += 1
                if x and x["id"] not in seen:
                    seen.add(x["id"])
                    out.append(x)
            time.sleep(0.2)
    asked_as = {q: b["name"] for b, q, _ in jobs}
    failed = {asked_as.get(e.split(" EBAY_")[0]) for e in errors}     # a failed request must not empty a brand
    out += [x for x in carry_over(old, rotating - failed, now) if x["id"] not in seen]
    (ROOT / "data" / "resale").mkdir(parents=True, exist_ok=True)
    (ROOT / "data" / "resale" / "ebay.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    (ROOT / "prototype" / "resale.json").write_text(json.dumps([compact(x) for x in out], ensure_ascii=False, separators=(",", ":")))
    (ROOT / "data" / "ebay-report.json").write_text(json.dumps({
        "ranAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "brands": len(brands), "popular": len(popular), "rotating": len(rot), "markets": markets,
        "calls": calls, "listings": len(out), "errors": errors[:200]}, ensure_ascii=False, indent=1))
    print(f"eBay: {len(brands)} brands x {len(markets)} markets, {calls} calls, {len(out)} listings, {len(errors)} errors")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
