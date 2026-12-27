"""Publiczne oferty PC, opcjonalna historia i dzienne zestawienie TOP 5."""

from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone

import requests

from config import LIVE_TTL_SECONDS, USER_AGENT

log = logging.getLogger(__name__)
API = "https://api.warframe.market"
SNAPSHOT = (
    "https://git.yumeo.dev/Yumeo/wfmarket-prices/raw/branch/main/data/warframe-market-prices.json"
)
SESSION = requests.Session()
SESSION.headers.update(
    {"User-Agent": USER_AGENT, "Accept": "application/json", "Platform": "pc", "Language": "en"}
)
_lock = threading.Lock()
_next_request = 0.0
_catalog = None
_snapshot = None


class MarketError(RuntimeError):
    pass


def _get(path):
    """Jeden limit dla katalogu, ofert, historii i ponowień."""
    global _next_request
    with _lock:
        for attempt in range(3):
            time.sleep(max(0, _next_request - time.monotonic()))
            _next_request = time.monotonic() + 0.35
            try:
                response = SESSION.get(API + path, timeout=15)
                if response.status_code == 429 or response.status_code >= 500:
                    delay = response.headers.get("Retry-After", "")
                    wait = max(2**attempt, int(delay) if delay.isdigit() else 0)
                    _next_request = time.monotonic() + wait
                    if attempt < 2:
                        continue
                response.raise_for_status()
                body = response.json()
                if not isinstance(body, dict) or body.get("error"):
                    raise MarketError(f"Błędna odpowiedź API dla {path}")
                return body
            except (requests.RequestException, ValueError) as exc:
                if isinstance(exc, (requests.Timeout, requests.ConnectionError)) and attempt < 2:
                    _next_request = time.monotonic() + 2**attempt
                    continue
                raise MarketError(f"Nie udało się pobrać {path} ({exc})") from exc


def get_all_items():
    global _catalog
    if _catalog and time.monotonic() - _catalog[0] < 3600:
        return _catalog[1]
    raw = _get("/v2/items").get("data")
    if not isinstance(raw, list) or not raw:
        raise MarketError("Brak katalogu warframe.market.")
    items = []
    for item in raw:
        name = item.get("name") or item.get("i18n", {}).get("en", {}).get("name")
        if item.get("slug") and name:
            items.append(
                {
                    "slug": item["slug"],
                    "item_name": name,
                    "id": item["id"],
                    "tags": item.get("tags", []),
                    "tradable": item.get("tradable"),
                }
            )
    if not items:
        raise MarketError("Nieznany format katalogu warframe.market.")
    _catalog = time.monotonic(), items
    return items


def daily_orders():
    global _snapshot
    if _snapshot and time.monotonic() - _snapshot[0] < 900:
        return _snapshot[1]
    try:
        response = requests.get(SNAPSHOT, headers={"User-Agent": USER_AGENT}, timeout=25)
        response.raise_for_status()
        data = response.json()
        stamp = data["generatedAt"]
        age = datetime.now(timezone.utc) - datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if not -300 <= age.total_seconds() <= 36 * 3600:
            raise MarketError("Zestawienie dzienne jest nieaktualne. Wybierz skan bieżący.")
        if data["source"]["apiBase"] != API + "/v2":
            raise MarketError("Nieznane źródło zestawienia.")
        by_id = {i["itemId"]: i for i in data["items"] if i.get("topOrders")}
        if not by_id:
            raise MarketError("Brak dziennych ofert.")
        _snapshot = time.monotonic(), (stamp, by_id)
        return _snapshot[1]
    except (requests.RequestException, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise MarketError("Zestawienie dzienne niedostępne. Wybierz skan bieżący.") from exc


def variant(row):
    rank = row.get("rank", row.get("mod_rank"))
    if rank is not None:
        return f"R{rank}"
    if row.get("subtype"):
        return row["subtype"]
    if any(k in row for k in ("cyanStars", "amberStars", "cyan_stars", "amber_stars")):
        return "C{} A{}".format(
            row.get("cyanStars", row.get("cyan_stars", 0)),
            row.get("amberStars", row.get("amber_stars", 0)),
        )
    return ""


def buy_activity(buys, stamp):
    """Jedna oferta waży najwyżej 1. Waga maleje o połowę co dobę od aktualizacji."""
    if not buys:
        return 0
    observed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    activity = 0.0
    for order in buys:
        try:
            updated = datetime.fromisoformat(order["updatedAt"].replace("Z", "+00:00"))
            age = max(0, (observed - updated).total_seconds())
        except (KeyError, ValueError, TypeError, AttributeError):
            return None
        activity += 2 ** (-age / 86400)
    return round(activity, 5)


def summarize(orders, stats, stamp, source):
    """Cena za sztukę. Puste okresy bez obserwacji pozostają puste."""
    groups = defaultdict(lambda: {"buy": [], "sell": [], "48hours": [], "90days": []})
    for order in orders:
        if source == "live" and (order.get("user") or {}).get("status") not in ("online", "ingame"):
            continue
        if not order.get("visible", True) or order.get("type") not in ("buy", "sell"):
            continue
        if not all(
            isinstance(n, int) and n > 0
            for n in (order.get("platinum"), order.get("quantity"), order.get("perTrade", 1))
        ):
            continue
        groups[variant(order)][order["type"]].append(order)
    for period in ("48hours", "90days"):
        for entry in (stats or {}).get(period, []):
            if isinstance(entry.get("volume"), int) and entry["volume"] >= 0:
                groups[variant(entry)][period].append(entry["volume"])

    rows = []
    for label, group in groups.items():
        buys, sells = group["buy"], group["sell"]
        prices = sorted(o["platinum"] / o.get("perTrade", 1) for o in sells)[:5]
        recent, days = group["48hours"], group["90days"]
        rows.append(
            {
                "variant": label,
                "source": source,
                "observed_at": stamp,
                "lowest_sell_price": round(prices[0], 3) if prices else None,
                "avg_sell_price_top5": round(sum(prices) / len(prices), 3) if prices else None,
                "highest_buy_price": round(
                    max(o["platinum"] / o.get("perTrade", 1) for o in buys), 3
                )
                if buys
                else None,
                "buy_orders_count": len(buys),
                "sell_orders_count": len(sells),
                "buy_activity": buy_activity(buys, stamp),
                "total_buy_quantity": sum(o["quantity"] for o in buys),
                "volume_48h": sum(recent) if recent else None,
                "volume_90d_avg": round(sum(days) / len(days), 2) if days else None,
                "days_reported": len(days) or None,
            }
        )
    return rows


def snapshot_rows(item, snapshot):
    stamp, by_id = snapshot
    record = by_id.get(item["id"])
    if not record or record.get("slug") != item["slug"]:
        raise MarketError("Brak przedmiotu w zestawieniu.")
    top = record["topOrders"]
    if not all(isinstance(top.get(side), list) for side in ("buy", "sell")):
        raise MarketError("Brak danych TOP 5.")
    orders = top["buy"] + top["sell"]
    if any(o.get("itemId") != item["id"] for o in orders):
        raise MarketError("Niezgodne ID przedmiotu.")
    return summarize(orders, None, stamp, "daily")


_live = {}


def live_rows(slug, use_statistics=True, refresh=False):
    key = slug, use_statistics
    cached = _live.get(key)
    if not refresh and cached and time.monotonic() - cached[0] < LIVE_TTL_SECONDS:
        return cached[1], True, False
    _live.pop(key, None)
    orders = _get(f"/v2/orders/item/{slug}").get("data")
    if not isinstance(orders, list):
        raise MarketError(f"Brak odpowiedzi z ofertami {slug}.")
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    stats = None
    if use_statistics:
        try:
            stats = _get(f"/v1/items/{slug}/statistics")["payload"]["statistics_closed"]
            if not all(isinstance(stats[k], list) for k in ("48hours", "90days")):
                raise MarketError("Nieprawidłowy format historii.")
        except (MarketError, KeyError, TypeError) as exc:
            log.warning("Brak historii %s: %s", slug, exc)
            stats = None
    rows = summarize(orders, stats, stamp, "live")
    failed = use_statistics and stats is None
    if not failed:
        _live[key] = time.monotonic(), rows
    return rows, False, failed
