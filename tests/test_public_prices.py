import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from urllib.error import HTTPError

import jumbo_api_client
from scripts.check_public_prices import _product_from_grid, parse_entry, structure_raw_products
from public_catalog import PennyOffers, EdekaCards, read_page, TransientFailure
from scripts import catalog_count_policy as policy


class PublicPrices(unittest.TestCase):
    def test_penny_only_unconditional_current_shelf_prices(self):
        for change, count in [({}, 1), ({"validFrom": "2026-07-14"}, 0),
                              ({"validThrough": "2026-07-05"}, 0), ({"description": "Nur mit App"}, 0),
                              ({"priceCurrency": "GBP"}, 0), ({"availability": "OutOfStock"}, 0)]:
            offer = {"@type": "Offer", "priceCurrency": "EUR", "price": "1.49",
                     "validFrom": "2026-07-06", "validThrough": "2026-07-12", **change}
            product = {"@type": "Product", "name": "Bio Milch", "description": "je 1.300 ml (1 l = 1.15)",
                       "url": "/angebote/milch", "offers": offer}
            doc = {"@graph": [{"@type": "OfferCatalog", "itemListElement": [{"item": product}]}]}
            parser = PennyOffers(datetime(2026, 7, 5, 22, 30, tzinfo=timezone.utc))
            parser.feed('<script type="application/ld+json">' + json.dumps(doc) + '</script>')
            rows = structure_raw_products(parser.rows)
            self.assertEqual(len(rows), count)
            if count:
                self.assertEqual(rows[0]["priceExpiresAt"], "2026-07-13T00:00:00+02:00")
                self.assertIn(rows[0]["s"], ("1.3 l", "1300 ml"))

    def test_edeka_ignores_unit_price_sold_out_and_session_params(self):
        html = ('<div class="product-item"><a class="title" title="Bio Milch 2L" href="/milch.html?sid=x"></a>'
                '<div class="price">3,58 €</div><p class="price-note">1,79 €/l</p>'
                '<a title="In den Warenkorb"></a></div>')
        parser = EdekaCards()
        parser.feed(html + html.replace("In den Warenkorb", "Ausverkauft") + html.replace("/milch", "//evil.test/milch"))
        self.assertEqual([(r["i"], r["p"]) for r in parser.rows], [("https://edeka24.de/milch.html", "3.58")])

    def test_lidl_pack_is_not_price(self):
        data = {"title": "Koffie 2.50", "price": {"price": 4, "packaging": {"text": "625 g"}}}
        row = parse_entry(_product_from_grid(data, "Other"))
        self.assertEqual((row["p"], row["s"]), ("4.00", "625 g"))
        data["price"]["variantsHaveDifferentPrices"] = True
        self.assertIsNone(_product_from_grid(data, "Other"))

    def test_only_legacy_penny_snapshot_uses_reviewed_feed_reference(self):
        from hashlib import sha256
        original = b"old feed"
        with patch.object(policy, "_PENNY_SEARCH_SHA", sha256(original).hexdigest()):
            baseline = policy.reference_count("de", "penny", original, 64)
            self.assertEqual(baseline, 138)
            self.assertTrue(policy.count_change_errors(baseline, 250))
            self.assertTrue(policy.count_change_errors(baseline, 80))
            self.assertEqual(policy.reference_count("de", "penny", b"new", 64), 64)
            self.assertEqual(policy.reference_count("de", "edeka", original, 64), 64)
            self.assertEqual(policy.reference_count("de", "penny", b"new", 142), 142)

    def test_edeka_bounded_retries_and_no_access_bypass(self):
        with patch("public_catalog.time.sleep") as pause, patch("public_catalog._page") as page:
            page.side_effect = [TimeoutError(), TransientFailure(), "ok"]
            self.assertEqual(read_page("edeka", "milk"), "ok")
            self.assertEqual(pause.call_count, 2)
            page.reset_mock()
            page.side_effect = RuntimeError("HTTP 403")
            with self.assertRaises(RuntimeError):
                read_page("edeka", "milk")
            self.assertEqual(page.call_count, 1)
            page.reset_mock()
            page.side_effect = TimeoutError()
            with self.assertRaises(TransientFailure):
                read_page("edeka", "milk")
            self.assertEqual(page.call_count, 3)

    def test_jumbo_denial_stops_without_retrying(self):
        with patch("urllib.request.urlopen", side_effect=HTTPError("https://example.org", 403, "", {}, None)) as get:
            with self.assertRaises(jumbo_api_client.JumboAccessDenied):
                jumbo_api_client._graphql_request({})
            self.assertEqual(get.call_count, 1)
