"""Jeden ciągły skan PC dla wszystkich kart. Zapisujemy tylko agregaty ofert."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time

import config
from demand import compute_demand_scores, ranking
from sources import market

log = logging.getLogger(__name__)


class LiveMarket:
    def __init__(self, path, manual_lock):
        self.path = path
        self.manual_lock = manual_lock
        self.paused = threading.Event()
        self.stopped = threading.Event()
        self.guard = threading.Lock()
        self.storage_error = False
        self.worker = None
        self.records = {}
        self.total = self.cycle = self.processed = self.failed = 0
        self.status = "starting"
        self.last_error = None
        self.revision = 0
        self._view = None
        self._next_view = 0

    def start(self):
        with self.guard:
            if self.worker and self.worker.is_alive():
                return
            self.stopped.clear()
            self.worker = threading.Thread(target=self._run, daemon=True, name="live-market")
            self.worker.start()

    def stop(self):
        self.stopped.set()
        if self.worker:
            self.worker.join(timeout=2)

    def _open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path)
        try:
            db.execute("""CREATE TABLE IF NOT EXISTS quotes (
                slug TEXT PRIMARY KEY, checked REAL, payload TEXT)""")
            cutoff = time.time() - config.RADAR_MAX_AGE
            with db:
                db.execute(
                    "DELETE FROM quotes WHERE checked < ? OR checked > ?", (cutoff, time.time())
                )
            restored = {}
            for slug, checked, payload in db.execute("SELECT slug, checked, payload FROM quotes"):
                try:
                    record = json.loads(payload)
                    if record["slug"] == slug and isinstance(record["rows"], list):
                        restored[slug] = (checked, record)
                except (KeyError, ValueError, TypeError):
                    log.warning("Pominięto błędny zapis %s", slug)
            with self.guard:
                self.records = restored
                self.revision += 1
            return db
        except Exception:
            db.close()
            raise

    def _begin_cycle(self, items):
        catalog = {i["slug"]: i for i in items if i.get("tradable") is not False}
        if not catalog:
            raise market.MarketError("Pusty katalog PC.")
        with self.guard:
            self.records = {
                slug: pair
                for slug, pair in self.records.items()
                if slug in catalog and catalog[slug]["id"] == pair[1]["id"]
            }
            self.total = len(catalog)
            self.cycle += 1
            self.processed = self.failed = 0
            self.revision += 1
            # Po restarcie pierwszeństwo mają jeszcze niesprawdzone i najstarsze pozycje.
            return sorted(
                catalog.values(),
                key=lambda item: (
                    self.records.get(item["slug"], (0,))[0],
                    item["slug"] not in config.WATCHLIST,
                ),
            )

    def _read_item(self, item, db):
        slug = item["slug"]
        rows, _, no_history = market.live_rows(slug, use_statistics=True, refresh=True)
        record = {
            "slug": slug,
            "id": item["id"],
            "name": item["item_name"],
            "tags": item["tags"],
            "rows": rows,
            "no_history": no_history,
        }
        checked = time.time()
        if db is not None:
            try:
                with db:
                    db.execute(
                        "INSERT OR REPLACE INTO quotes VALUES (?,?,?)",
                        (slug, checked, json.dumps(record, ensure_ascii=False)),
                    )
            except sqlite3.Error:
                log.exception("Błąd zapisu stanu rynku")
                self.storage_error = True
        with self.guard:
            self.records[slug] = (checked, record)
            self.processed += 1
            self.last_error = None
            self.revision += 1

    def _ready(self):
        while not self.stopped.is_set():
            if not self.paused.is_set() and not self.manual_lock.locked():
                self.status = "running"
                return True
            self.status = "paused" if self.paused.is_set() else "manual"
            self.stopped.wait(0.25)
        return False

    def _run(self):
        db = None
        try:
            try:
                db = self._open()
            except (OSError, sqlite3.Error):
                log.exception("Brak lokalnego zapisu, skan działa w pamięci")
                self.storage_error = True
            failures = 0
            while self._ready():
                try:
                    queue = self._begin_cycle(market.get_all_items())
                    for item in queue:
                        if not self._ready():
                            return
                        try:
                            self._read_item(item, db)
                            failures = 0
                        except (
                            market.MarketError,
                            KeyError,
                            ValueError,
                            TypeError,
                            AttributeError,
                        ) as exc:
                            log.warning("Błąd skanu %s: %s", item["slug"], exc)
                            failures += 1
                            with self.guard:
                                self.failed += 1
                                self.processed += 1
                                self.last_error = item["slug"]
                            if failures >= 3:
                                self.status = "retry"
                                self.stopped.wait(30)
                                failures = 0
                    self.stopped.wait(2)
                except Exception:
                    log.exception("Przerwa w automatycznym skanie")
                    self.status = "retry"
                    self.stopped.wait(30)
        finally:
            if db is not None:
                db.close()
            self.status = "stopped"

    def snapshot(self):
        """Jeden ranking na wszystkie karty. Nie modyfikuj wierszy zapisanych w pamięci."""
        with self.guard:
            now = time.time()
            if (
                self._view is None
                or self._view["revision"] != self.revision
                or time.monotonic() >= self._next_view
            ):
                recent = [
                    (stamp, rec)
                    for stamp, rec in self.records.values()
                    if 0 <= now - stamp <= config.RADAR_MAX_AGE
                ]
                rows = [
                    dict(
                        row,
                        slug=rec["slug"],
                        item_name=rec["name"],
                        category=", ".join(rec["tags"][:3]),
                    )
                    for _, rec in recent
                    for row in rec["rows"]
                ]
                history = any(r["volume_48h"] is not None for r in rows)
                compute_demand_scores(rows, history)
                ordered = ranking(rows, "market_demand_index", 0) if rows else []
                self._view = {
                    "history": history,
                    "covered": len(recent),
                    "rows": ordered,
                    "history_failed": sum(rec["no_history"] for _, rec in recent),
                    "last": max((stamp for stamp, _ in recent), default=None),
                    "oldest": min((stamp for stamp, _ in recent), default=None),
                    "revision": self.revision,
                }
                self._next_view = time.monotonic() + config.RADAR_REFRESH
            return dict(
                self._view,
                cycle=self.cycle,
                total=self.total,
                processed=self.processed,
                failed=self.failed,
                status=self.status,
                last_error=self.last_error,
                paused=self.paused.is_set(),
                storage_error=self.storage_error,
            )
