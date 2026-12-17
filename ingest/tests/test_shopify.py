"""Tests for ingest/shopify.py normalisation (no network). Run: python3 -m unittest discover ingest/tests"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import shopify  # noqa: E402

T = "2026-12-17T10:00:00Z"


def product(**kw):
    p = {
        "id": 111, "title": "Washed Zip Hoodie", "handle": "washed-zip-hoodie", "product_type": "Hoodies",
        "tags": ["fw26", "hoodie"], "options": [{"name": "Size", "values": ["S", "M", "L"]}],
        "images": [{"src": "https://cdn.shopify.com/a.jpg"}],
        "variants": [
            {"option1": "S", "price": "120.00", "compare_at_price": "150.00", "available": True},
            {"option1": "M", "price": "120.00", "compare_at_price": None, "available": False},
            {"option1": "L", "price": "120.00", "compare_at_price": "150.00", "available": True},
        ],
    }
    p.update(kw)
    return p


class Normalise(unittest.TestCase):
    def n(self, p):
        return shopify.normalise(p, "Brand", "brand.store", "USD", T)

    def test_basic_fields(self):
        x = self.n(product())
        self.assertEqual(x["id"], "brand.store:111")
        self.assertEqual(x["url"], "https://brand.store/products/washed-zip-hoodie")
        self.assertEqual(x["kind"], "hoodie")
        self.assertEqual(x["price"], 120.0)
        self.assertEqual(x["compareAt"], 150.0)
        self.assertEqual(x["sizes"], ["S", "L"])  # only sizes in stock
        self.assertEqual(x["currency"], "USD")
        self.assertEqual(x["checkedAt"], T)

    def test_sold_out_is_skipped(self):
        p = product(variants=[{"option1": "S", "price": "50", "available": False}])
        self.assertIsNone(self.n(p))

    def test_gift_card_is_skipped(self):
        self.assertIsNone(self.n(product(title="Gift Card")))

    def test_compare_at_not_higher_is_ignored(self):
        p = product(variants=[{"option1": "S", "price": "80", "compare_at_price": "80", "available": True}])
        self.assertIsNone(self.n(p)["compareAt"])

    def test_cheapest_available_variant_wins(self):
        p = product(variants=[
            {"option1": "S", "price": "90", "available": True},
            {"option1": "XL", "price": "70", "available": True},
            {"option1": "M", "price": "40", "available": False},
        ])
        self.assertEqual(self.n(p)["price"], 70.0)

    def test_size_option_found_when_not_first(self):
        p = product(options=[{"name": "Color"}, {"name": "Size"}],
                    variants=[{"option1": "Black", "option2": "M", "price": "60", "available": True}])
        self.assertEqual(self.n(p)["sizes"], ["M"])

    def test_kinds(self):
        for title, kind in [("Flare Jeans", "pants"), ("Studded Leather Jacket", "jacket"),
                            ("Boxy Tee", "tee"), ("Runner Sneaker", "sneaker"), ("Logo Cap", "other")]:
            self.assertEqual(shopify.kind_of({"title": title, "product_type": ""}), kind, title)

    def test_string_tags(self):
        self.assertEqual(self.n(product(tags="a, b"))["tags"], ["a", "b"])


    def test_kind_words_not_substrings(self):
        self.assertEqual(shopify.kind_of({"title": "Oublie bootcut jeans"}), "pants")
        self.assertEqual(shopify.kind_of({"title": "Leather boots"}), "boot")
        self.assertEqual(shopify.kind_of({"title": "Stop sign tee"}), "tee")

    def test_retailer_keeps_only_taste_brands(self):
        from vibe import Catalog
        store = {"name": "DSM", "region": "UK", "catalog": Catalog()}
        base = {"id": 1, "title": "Hoodie", "handle": "h", "variants": [{"available": True, "price": "300.00"}]}
        x = shopify.normalise({**base, "vendor": "UNDERCOVER"}, None, "shop.example.com", "GBP", "t", store)
        self.assertEqual(x["brand"], "Undercover")
        self.assertEqual(x["store"], "DSM")
        self.assertEqual(shopify.compact(x)["st"], "DSM")
        self.assertIsNone(shopify.normalise({**base, "vendor": "Nike"}, None, "shop.example.com", "GBP", "t", store))
        self.assertIsNone(shopify.normalise({**base, "vendor": "CDG Parfum", "title": "Eau de Parfum"}, None, "s", "GBP", "t", store))

    def test_skips_service_items(self):
        base = {"id": 1, "handle": "h", "variants": [{"available": True, "price": "0.98"}]}
        for title in ["Order Protection", "Worry-Free Purchase", "Make up the difference special"]:
            self.assertIsNone(shopify.normalise({**base, "title": title}, "B", "x.com", "USD", "t"))

if __name__ == "__main__":
    unittest.main()
