"""Tests for ingest/ebay.py normalisation (no network)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ebay  # noqa: E402

T = "2026-12-17T10:00:00Z"


def item(**kw):
    it = {
        "itemId": "v1|123|0", "title": "Rick Owens Geobasket Black Leather Sneakers 43",
        "price": {"value": "420.00", "currency": "USD"}, "condition": "Pre-owned",
        "itemWebUrl": "https://www.ebay.com/itm/123", "image": {"imageUrl": "https://i.ebayimg.com/a.jpg"},
        "seller": {"username": "x", "feedbackPercentage": "99.7", "feedbackScore": 812},
        "shippingOptions": [{"shippingCost": {"value": "35.00", "currency": "USD"}},
                            {"shippingCost": {"value": "25.00", "currency": "USD"}}],
        "itemLocation": {"country": "US"}, "qualifiedPrograms": ["AUTHENTICITY_GUARANTEE"],
    }
    it.update(kw)
    return it


class Normalise(unittest.TestCase):
    def n(self, it, brand="Rick Owens", aliases=()):
        return ebay.normalise(it, brand, list(aliases), "EBAY_US", T)

    def test_fields(self):
        x = self.n(item())
        self.assertEqual(x["id"], "ebay:v1|123|0")
        self.assertEqual((x["price"], x["currency"]), (420.0, "USD"))
        self.assertEqual(x["shipping"], 25.0)  # cheapest option
        self.assertTrue(x["authenticityGuarantee"])
        self.assertEqual(x["kind"], "sneaker")
        self.assertEqual(x["location"], "US")

    def test_affiliate_url_preferred(self):
        x = self.n(item(itemAffiliateWebUrl="https://www.ebay.com/itm/123?mkcid=1"))
        self.assertIn("mkcid", x["url"])

    def test_fake_signals_are_dropped(self):
        for t in ["Rick Owens inspired sneakers", "Rick Owens Geobasket replica 1:1", "Rick Owens style of boots",
                  "Rick Owens not authentic tee", "Rick Owens dupe ramones"]:
            self.assertIsNone(self.n(item(title=t)), t)

    def test_brand_must_be_in_title(self):
        self.assertIsNone(self.n(item(title="Black leather high top sneakers 43")))

    def test_alias_matches(self):
        x = self.n(item(title="CDG Homme Plus jacket"), brand="Comme des Garcons Homme Plus", aliases=["CDG Homme Plus"])
        self.assertIsNotNone(x)

    def test_missing_price_dropped(self):
        self.assertIsNone(self.n(item(price={})))

    def test_no_shipping_info(self):
        self.assertIsNone(self.n(item(shippingOptions=[]))["shipping"])


class Brands(unittest.TestCase):
    def test_pick_only_named(self):
        b = ebay.pick_brands(10, ["Undercover"])
        self.assertTrue(b and b[0]["name"] == "Undercover")

    def test_skip_without_keys(self):
        import os
        os.environ.pop("EBAY_CLIENT_ID", None)
        self.assertEqual(ebay.main([]), 0)



class Keys(unittest.TestCase):
    def test_good_keys(self):
        self.assertEqual(ebay.key_problems("Me-Lurk-PRD-a1b2c3d4e-5f6a7b8c", "PRD-1a2b3c4d5e6f-7a8b-9c0d"), [])

    def test_sandbox(self):
        self.assertTrue(any("Sandbox" in p for p in ebay.key_problems("Me-Lurk-SBX-a1b2-5f6a", "SBX-1a2b-7a8b")))

    def test_swapped(self):
        self.assertTrue(any("swapped" in p for p in ebay.key_problems("PRD-1a2b3c-7a8b", "Me-Lurk-PRD-a1b2-5f6a")))

    def test_bad_token_does_not_fail_refresh(self):
        import io, os, urllib.error
        from unittest import mock
        err = urllib.error.HTTPError("u", 401, "Unauthorized", {}, io.BytesIO(b'{"error":"invalid_client","error_description":"client authentication failed"}'))
        env = {"EBAY_CLIENT_ID": "Me-Lurk-PRD-a1-b2", "EBAY_CLIENT_SECRET": "PRD-1a-2b"}
        with mock.patch.dict(os.environ, env), mock.patch.object(ebay, "token", side_effect=err), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(ebay.main([]), 0)
        self.assertIn("client authentication failed", out.getvalue())

    def test_rotation_covers_every_other_brand_once(self):
        db = [{"name": f"Brand{i}x"} for i in range(50)] + [{"name": "Next"}]
        telling = {ebay.norm(b["name"]) for b in db[:50]}
        parts = [ebay.pick_rotating(db, db[:5], telling, s) for s in range(ebay.ROUNDS)]
        names = [b["name"] for p in parts for b in p]
        self.assertEqual(sorted(names), sorted(b["name"] for b in db[5:50]))

    def test_hints_name_real_brands_and_themselves(self):
        import json
        known = {b["name"]: b for b in json.loads((ebay.ROOT / "research" / "brands.json").read_text())}
        for name, q in ebay.HINTS.items():
            self.assertIn(name, known)
            self.assertTrue(ebay.matches_brand(q, name, known[name].get("aliases") or []), name)
        self.assertIn("Starter", [b["name"] for s in range(ebay.ROUNDS) for b in ebay.pick_rotating([{"name": "Starter"}], [], set(), s)])

    def test_whole_name(self):
        self.assertTrue(ebay.whole_name("NEW Arne hoodie", "Arne"))
        self.assertTrue(ebay.whole_name("satoshi-nakamoto tee", "Satoshi Nakamoto"))
        self.assertFalse(ebay.whole_name("Barneys New York coat", "Arne"))

    def test_carry_over_keeps_only_fresh_rotating_listings(self):
        from datetime import datetime, timezone
        now = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)
        x = lambda **k: {"id": "1", "brand": "A", "rot": True, "checkedAt": "2026-12-24T12:00:00Z", **k}
        self.assertEqual(len(ebay.carry_over([x()], set(), now)), 1)
        self.assertEqual(ebay.carry_over([x(rot=False), x(checkedAt="2026-12-20T12:00:00Z")], set(), now), [])
        self.assertEqual(ebay.carry_over([x()], {"A"}, now), [])     # searched again this run


if __name__ == "__main__":
    unittest.main()
