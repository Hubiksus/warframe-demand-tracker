import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

import main
import webapp
from build_excel import build_workbook
from demand import compute_demand_scores, ranking
from sources import market

STAMP = "2026-01-02T00:00:00Z"
ITEM = {"id": "1", "slug": "one", "item_name": "One", "tags": []}


def order(side="buy", status="online", **extra):
    return {
        "type": side,
        "platinum": 20,
        "quantity": 3,
        "user": {"status": status},
        "itemId": "1",
        "updatedAt": STAMP,
        **extra,
    }


class TrackerTests(unittest.TestCase):
    def setUp(self):
        market._live.clear()

    def tearDown(self):
        market._live.clear()

    def test_only_visible_online_and_unit_prices(self):
        offers = [
            order(status="offline"),
            order(visible=False),
            order(platinum=0),
            order("sell", "offline"),
            order("sell", "ingame", platinum=42, perTrade=6, quantity=6),
            order(),
        ]
        (row,) = market.summarize(offers, None, STAMP, "live")
        self.assertEqual((row["buy_orders_count"], row["sell_orders_count"]), (1, 1))
        self.assertEqual(row["lowest_sell_price"], 7)
        self.assertEqual(row["avg_sell_price_top5"], 7)
        self.assertIsNone(row["volume_48h"])

    def test_no_mixing_variants(self):
        stats = {
            "48hours": [{"mod_rank": 0, "volume": 2}, {"mod_rank": 5, "volume": 80}],
            "90days": [{"mod_rank": 0, "volume": 8}, {"mod_rank": 0, "volume": 12}],
        }
        rows = market.summarize([order(rank=0), order("sell", rank=5)], stats, STAMP, "live")
        self.assertEqual([r["volume_48h"] for r in rows], [2, 80])
        self.assertEqual(rows[0]["volume_90d_avg"], 10)
        self.assertIsNone(rows[0]["lowest_sell_price"])
        self.assertEqual(
            market.variant({"cyanStars": 2, "amberStars": 1}),
            market.variant({"cyan_stars": 2, "amber_stars": 1}),
        )
        self.assertNotEqual(
            market.variant({"subtype": "intact"}), market.variant({"subtype": "radiant"})
        )

    def test_abnormally_large_bid_does_not_inflate_index(self):
        a, b = market.summarize(
            [order(rank=0, quantity=1), order(rank=1, quantity=9999)], None, STAMP, "live"
        )
        compute_demand_scores([a, b], False)
        self.assertEqual(a["market_demand_index"], b["market_demand_index"])
        self.assertEqual(market.buy_activity([order(updatedAt="2026-01-01T00:00:00Z")], STAMP), 0.5)

    @patch.object(market, "_get", return_value={"data": [order()]})
    def test_cache_and_stats_switch(self, get):
        with patch.object(market.time, "monotonic", return_value=10):
            market.live_rows("one", False)
            self.assertTrue(market.live_rows("one", False)[1])
            market.live_rows("one", False, refresh=True)
        with patch.object(market.time, "monotonic", return_value=200):
            self.assertFalse(market.live_rows("one", False)[1])
        self.assertEqual(get.call_count, 3)
        self.assertTrue(all(call.args[0] == "/v2/orders/item/one" for call in get.call_args_list))

    @patch.object(market, "get_all_items", return_value=[ITEM])
    @patch.object(market, "_get", side_effect=[{"data": [order()]}, market.MarketError("404")])
    def test_history_error_does_not_forge_volume(self, get, catalog):
        rows, info = main.scan(["one", "one", "unknown"], include_wfcd=False)
        self.assertEqual(info["history_failed"], 1)
        self.assertFalse(info["history"])
        self.assertEqual(info["skipped"], 1)
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]["volume_48h"])
        self.assertFalse(market._live)

    @patch.object(market, "_get", return_value={"data": None})
    def test_no_orders_response_is_error(self, get):
        with self.assertRaises(market.MarketError):
            market.live_rows("one")
        self.assertFalse(market._live)

    @patch.object(market, "_snapshot", None)
    @patch.object(market.requests, "get")
    def test_reject_stale_snapshot(self, get):
        get.return_value.json.return_value = {"generatedAt": "2020-03-01T00:00:00Z"}
        with self.assertRaisesRegex(market.MarketError, "nieaktualne"):
            market.daily_orders()

    def test_snapshot_identity(self):
        record = {"slug": "one", "topOrders": {"buy": [order(itemId="2")], "sell": []}}
        with self.assertRaises(market.MarketError):
            market.snapshot_rows(ITEM, (STAMP, {"1": record}))

    def test_cache_full_and_excel_score_after_limit(self):
        rows = market.summarize([order(rank=0), order(rank=1), order(rank=1)], None, STAMP, "live")
        for r in rows:
            r.update(item_name="One", acquisition_note="Notatka")
        compute_demand_scores(rows, False)
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d) / "cache.json"
            main.save_scan_cache(rows, cache, {"history": False})
            all_rows = main.load_scan_cache(cache)["rows"]
            self.assertEqual(len(all_rows), 2)
            selected = ranking(all_rows, "market_demand_index", 1)
            self.assertEqual(selected[0]["variant"], "R1")
            self.assertEqual(ranking(all_rows, "market_demand_index", 0)[1]["rank"], 2)
            path = Path(d) / "test.xlsx"
            build_workbook(selected, path)
            with ZipFile(path) as book:
                xml = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
                cell = xml.find(".//{*}c[@r='M2']")
                self.assertEqual(float(cell.find("{*}v").text), selected[0]["market_demand_index"])
                self.assertIn("Metoda!", cell.find("{*}f").text)
                self.assertIn(b"Notatka", book.read("xl/sharedStrings.xml"))

    def test_bad_request_and_parallel_scan(self):
        client = webapp.app.test_client()
        self.assertEqual(client.post("/api/run", json={"slugs": []}).status_code, 400)
        with webapp.lock:
            self.assertEqual(client.post("/api/run", json={"slugs": ["one"]}).status_code, 409)
            client.post("/api/cancel", json={})
            self.assertTrue(webapp.cancel.is_set())
            webapp.cancel.clear()


if __name__ == "__main__":
    unittest.main()
