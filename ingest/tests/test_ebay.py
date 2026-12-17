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


if __name__ == "__main__":
    unittest.main()
