"""Indeks względny dla całej próby, przed ograniczeniem liczby wierszy."""

from math import log1p

from config import MARKET_DEMAND_WEIGHTS, ORDER_WEIGHTS

METRICS = {
    "market_demand_index": "Indeks popytu",
    "buy_orders_count": "Oferty kupna",
    "sell_orders_count": "Oferty sprzedaży",
    "volume_48h": "Wolumen 48 h",
    "buy_activity": "Aktywność kupna",
    "total_buy_quantity": "Sztuki poszukiwane",
    "estimated_grind_yield": "Szacowane plat/min",
}


def weights(history):
    return MARKET_DEMAND_WEIGHTS if history else ORDER_WEIGHTS


def compute_demand_scores(rows, history=True):
    model = weights(history)
    maxima = {k: max((r.get(k) or 0 for r in rows), default=0) for k in model}
    for row in rows:
        row["history"] = history
        row["market_demand_index"] = None
        row["_unrounded"] = None
        row["signals"] = []
        if any(row.get(k) is None for k in model):
            continue
        row["signals"] = [100 * log1p(row[k]) / log1p(maxima[k]) if maxima[k] else 0 for k in model]
        score = sum(s * w for s, w in zip(row["signals"], model.values())) / sum(model.values())
        row["_unrounded"] = score
        row["market_demand_index"] = round(score, 1)
    return rows


def ranking(rows, metric, limit):
    if metric not in METRICS:
        raise ValueError("Nieznany sposób sortowania.")
    if not any(row.get(metric) is not None for row in rows):
        raise ValueError(
            f"Brak danych dla metryki „{METRICS[metric]}”. Wybierz inną metrykę lub tryb."
        )
    ordered = sorted(
        rows,
        key=lambda r: (
            r.get(metric) is not None,
            r.get(metric) or 0,
            (r.get("_unrounded") or 0) if metric == "market_demand_index" else 0,
            r["buy_orders_count"],
            r.get("buy_activity") or 0,
        ),
        reverse=True,
    )
    return [dict(row, rank=i) for i, row in enumerate(ordered[: limit or None], 1)]
