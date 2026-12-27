import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import config
import webapp
from live_market import LiveMarket
from sources import market


def item(slug):
    return {"slug": slug, "id": slug, "item_name": slug.title(), "tags": []}


def result(volume):
    stats = {"48hours": [{"volume": volume}]}
    rows = market.summarize([], stats, "2026-12-27T12:00:00Z", "live")
    return rows, False, False


class LiveTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.live = LiveMarket(Path(folder.name) / "live.db", threading.Lock())
        self.addCleanup(self.live.stop)
        refresh = patch.object(config, "RADAR_REFRESH", 0)
        refresh.start()
        self.addCleanup(refresh.stop)

    def test_autostart_repeats_full_catalog_once_per_cycle(self):
        catalog = [item(f"slug{i}") for i in range(4005)]
        seen = []
        done = threading.Event()

        def read(slug, use_statistics, refresh):
            if not (use_statistics and refresh):
                raise AssertionError("Live must bypass cached order books")
            seen.append(slug)
            if len(seen) == 2 * len(catalog):
                self.live.stopped.set()
                done.set()
            return result(len(seen))

        with (
            patch.object(market, "get_all_items", return_value=catalog),
            patch.object(market, "live_rows", side_effect=read),
            patch.object(self.live, "_open", return_value=None),
        ):
            self.live.start()
            worker = self.live.worker
            self.live.start()
            self.assertIs(worker, self.live.worker)
            self.assertTrue(done.wait(10))
            self.live.stop()
        self.assertEqual(self.live.cycle, 2)
        self.assertEqual(len(set(seen[:4005])), 4005)
        self.assertEqual(len(set(seen[4005:])), 4005)
        snap = self.live.snapshot()
        self.assertEqual(len(snap["rows"]), 4005)
        self.assertEqual(snap["rows"][0]["volume_48h"], 8010)

    @patch.object(
        market, "live_rows", side_effect=[result(15), result(5), result(30), ([], False, False)]
    )
    def test_rolling_ranking_and_empty_replacement(self, read):
        a, b = item("a"), item("b")
        self.live._begin_cycle([a, b])
        self.live._read_item(a, None)
        self.assertEqual(self.live.snapshot()["covered"], 1)
        self.live._read_item(b, None)
        self.assertEqual(self.live.snapshot()["rows"][0]["slug"], "a")
        self.live._begin_cycle([a, b])
        self.live._read_item(b, None)
        self.assertEqual(self.live.snapshot()["rows"][0]["slug"], "b")
        self.live._read_item(a, None)
        self.assertEqual(len(self.live.snapshot()["rows"]), 1)
        self.assertEqual(self.live.snapshot()["covered"], 2)

    @patch.object(market, "live_rows", return_value=result(5))
    def test_resume_and_expiry(self, read):
        a, b = item("a"), item("b")
        db = self.live._open()
        self.live._read_item(a, db)
        db.close()
        resumed = LiveMarket(self.live.path, threading.Lock())
        resumed._open().close()
        self.assertEqual(resumed._begin_cycle([a, b]), [b, a])
        self.assertEqual(resumed.snapshot()["covered"], 1)
        with patch("live_market.time.time", return_value=time.time() + config.RADAR_MAX_AGE + 2):
            self.assertFalse(resumed.snapshot()["rows"])
        self.assertEqual(resumed._begin_cycle([b]), [b])
        self.assertFalse(resumed.snapshot()["rows"])

    @patch.object(market, "live_rows", return_value=result(5))
    def test_public_view_and_export(self, read):
        with patch.object(webapp, "live", self.live):
            client = webapp.app.test_client()
            self.assertEqual(client.get("/download/live.xlsx").status_code, 404)
            self.assertEqual(client.post("/api/live/pause", json={"paused": "no"}).status_code, 400)
            self.assertTrue(client.post("/api/live/pause", json={"paused": True}).json["paused"])
            self.assertFalse(client.post("/api/live/pause", json={"paused": False}).json["paused"])
            self.live._read_item(item("a"), None)
            self.assertEqual(client.get("/api/live").json["preview"][0]["slug"], "a")
            self.assertTrue(client.get("/download/live.xlsx").data.startswith(b"PK"))

    @patch.object(market, "get_all_items", return_value=[item("a")])
    def test_paused_and_manual_no_requests(self, catalog):
        self.live.paused.set()
        self.live.start()
        time.sleep(0.1)
        self.assertFalse(catalog.called)
        with self.live.manual_lock:
            self.live.paused.clear()
            time.sleep(0.4)
            self.assertFalse(catalog.called)
            self.live.stop()

    def test_api_error_does_not_replace_previous_quote(self):
        a, b = item("a"), item("b")
        with patch.object(market, "live_rows", return_value=result(8)):
            db = self.live._open()
            self.live._read_item(a, db)
            db.close()

        def read(slug, **options):
            if slug == "a":
                self.live.stopped.set()
                raise market.MarketError("temporary")
            return result(20)

        with (
            patch.object(market, "live_rows", side_effect=read),
            patch.object(market, "get_all_items", return_value=[a, b]),
        ):
            self.live.start()
            self.live.worker.join(timeout=3)
            snap = self.live.snapshot()
            self.assertEqual(snap["failed"], 1)
            self.assertEqual(snap["covered"], 2)
            self.assertEqual([r["volume_48h"] for r in snap["rows"]], [20, 8])
