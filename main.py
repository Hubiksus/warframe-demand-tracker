"""Jeden skan dla CLI i aplikacji lokalnej."""

from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

import config
from build_excel import build_workbook
from demand import METRICS, compute_demand_scores, ranking, weights
from sources import items_db, market

log = logging.getLogger(__name__)


def save_scan_cache(rows, cache_path, info):
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 3,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "info": info,
        "rows": rows,
    }
    with NamedTemporaryFile("w", dir=cache_path.parent, encoding="utf-8", delete=False) as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    Path(f.name).replace(cache_path)


def load_scan_cache(cache_path):
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("version") == 3 and data.get("rows"):
            return data
    except (OSError, ValueError):
        return None


def enrich(rows, budget):
    """WFCD jest opcjonalne. Niedostępność dodatków nie usuwa cen i wolumenu."""
    for row in rows:
        name = row["item_name"]
        try:
            row["category"] = items_db.get_category(name) or row["category"]
            uses = items_db.get_crafting_uses(name)
            row["crafting_uses_text"] = ", ".join(uses[:8])
            row["acquisition_note"] = items_db.get_acquisition_note(name)
            if row["variant"] in ("", "R0"):
                row["estimated_grind_yield"] = items_db.estimate_platinum_per_minute(
                    name, row["avg_sell_price_top5"]
                )
            if config.OVERFRAME_ENABLED and budget > 0:
                from sources import overframe

                budget -= 1
                signal = overframe.get_build_usage_signal(name)
                if signal["raw_found"]:
                    row["overframe_usage_text"] = (
                        f"{signal['build_count']} buildów, {signal['total_votes']} głosów"
                    )
        except Exception:
            log.exception("Błąd dodatkowych danych dla %s", name)
            return False
    return True


def scan(
    slugs,
    *,
    mode="live",
    use_statistics=True,
    refresh=False,
    tradable_only=True,
    include_wfcd=True,
    overframe_budget=0,
    progress_callback=None,
):
    if mode not in ("live", "daily"):
        raise ValueError("Nieznany tryb.")
    catalog = {item["slug"]: item for item in market.get_all_items()}
    slugs = list(dict.fromkeys(slugs))
    snapshot = market.daily_orders() if mode == "daily" else None
    history = mode == "live" and use_statistics
    info = {
        "mode": mode,
        "history": history,
        "selected": len(slugs),
        "failed": 0,
        "empty": 0,
        "cached": 0,
        "history_failed": 0,
        "wfcd": include_wfcd,
        "skipped": 0,
    }
    rows = []
    consecutive_errors = 0
    for i, slug in enumerate(slugs, 1):
        item = catalog.get(slug)
        if not item or (tradable_only and item.get("tradable") is False):
            info["skipped"] += 1
        else:
            try:
                if snapshot:
                    variants = market.snapshot_rows(item, snapshot)
                else:
                    variants, cached, history_failed = market.live_rows(slug, history, refresh)
                    info["cached"] += int(cached)
                    info["history_failed"] += int(history_failed)
                consecutive_errors = 0
                if not variants:
                    info["empty"] += 1
                for variant in variants:
                    rows.append(
                        dict(
                            variant,
                            slug=slug,
                            item_name=item["item_name"],
                            category=", ".join(item["tags"][:3]),
                            tradable=item.get("tradable"),
                            estimated_grind_yield=None,
                        )
                    )
            except market.MarketError as exc:
                log.warning("%s: %s", slug, exc)
                info["failed"] += 1
                consecutive_errors += 1
                if not snapshot and consecutive_errors >= 5:
                    raise market.MarketError("Pięć kolejnych błędów API. Przerwano skan.") from exc
        if progress_callback:
            progress_callback(i, len(slugs))

    if not rows:
        raise market.MarketError("Brak wyników. Sprawdź wybór przedmiotów i dostępność źródła.")
    info["wfcd_failed"] = False
    if include_wfcd:
        info["wfcd"] = enrich(rows, overframe_budget)
        info["wfcd_failed"] = not info["wfcd"]
    if history and not any(r["volume_48h"] is not None for r in rows):
        history = info["history"] = False
    info["weights"] = weights(history).copy()
    return compute_demand_scores(rows, history), info


def process_slug_batch(slugs, top_n_by="market_demand_index", max_output=200, **options):
    rows, _ = scan(slugs, **options)
    return ranking(rows, top_n_by, max_output)


def export(rows, info, metric, limit, save=True):
    selected = ranking(rows, metric, limit)
    build_workbook(selected, config.OUTPUT_XLSX, METRICS[metric])
    if save:
        save_scan_cache(rows, config.SCAN_CACHE_JSON, info)
    return selected


def main():
    parser = argparse.ArgumentParser(description="Warframe Demand Tracker")
    parser.add_argument(
        "--live", action="store_true", help="Aktualne oferty i historia zamiast dziennego TOP 5"
    )
    parser.add_argument("--watchlist", action="store_true")
    parser.add_argument("--no-history", action="store_true")
    parser.add_argument(
        "--wfcd", action="store_true", help="Dodaj informacje o zdobywaniu przedmiotów"
    )
    parser.add_argument("--sort", choices=METRICS, default=config.TOP_N_BY)
    parser.add_argument("--limit", type=int, default=config.MAX_ITEMS_OUTPUT)
    args = parser.parse_args()
    if args.limit < 0:
        parser.error("Limit nie może być ujemny.")
    slugs = config.WATCHLIST
    if config.USE_ALL_MARKET_ITEMS and not args.watchlist:
        slugs = [i["slug"] for i in market.get_all_items()][: config.ALL_MARKET_ITEMS_LIMIT or None]
    mode = "live" if args.live else "daily"
    print(f"Tryb {mode}, wybrano {len(slugs)} przedmiotów.", flush=True)
    rows, info = scan(
        slugs,
        mode=mode,
        use_statistics=not args.no_history,
        tradable_only=config.TRADABLE_ONLY,
        overframe_budget=config.OVERFRAME_MAX_ITEMS_PER_RUN,
        include_wfcd=args.wfcd or args.sort == "estimated_grind_yield" or config.OVERFRAME_ENABLED,
        progress_callback=lambda n, total: (
            print(f"{n}/{total}", flush=True) if args.live and n % 25 == 0 else None
        ),
    )
    selected = export(rows, info, args.sort, args.limit)
    print(info)
    print(f"{len(selected)} wierszy z {len(rows)} wariantów. Wynik w {config.OUTPUT_XLSX}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        main()
    except (ValueError, market.MarketError, OSError) as exc:
        raise SystemExit(str(exc))
