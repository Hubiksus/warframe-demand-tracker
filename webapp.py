"""Lokalny interfejs. Tylko jeden zapis raportu w danej chwili."""

from __future__ import annotations

import logging
import threading
import time
import webbrowser
from io import BytesIO

from flask import Flask, jsonify, render_template, request, send_file
from xlsxwriter import Workbook

import config
from build_excel import write_report
from demand import METRICS, compute_demand_scores, weights
from live_market import LiveMarket
from main import export, load_scan_cache, scan
from sources import market

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024
lock = threading.Lock()
cancel = threading.Event()
live = LiveMarket(config.RADAR_DB, lock)


@app.get("/api/live")
def live_ranking():
    data = live.snapshot()
    rows = data.pop("rows")
    response = jsonify(**data, count=len(rows), preview=rows[:50], weights=weights(data["history"]))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/live/pause")
def live_pause():
    payload = request.get_json()
    if not isinstance(payload, dict) or type(payload.get("paused")) is not bool:
        return jsonify(error="Nieprawidłowy stan pauzy."), 400
    if payload["paused"]:
        live.paused.set()
    else:
        live.paused.clear()
    return jsonify(paused=live.paused.is_set())


@app.get("/download/live.xlsx")
def live_excel():
    rows = live.snapshot()["rows"]
    if not rows:
        return jsonify(error="Brak aktualnych wyników."), 404
    output = BytesIO()
    with Workbook(
        output, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}
    ) as wb:
        write_report(wb, rows, "Rynek na żywo")
    output.seek(0)
    return send_file(output, as_attachment=True, download_name="warframe_live.xlsx", max_age=0)


class Cancelled(Exception):
    pass


@app.post("/api/cancel")
def cancel_scan():
    if request.is_json and lock.locked():
        cancel.set()
    return jsonify(ok=True)


state = {"status": "idle"}
log = logging.getLogger(__name__)


@app.route("/")
def index():
    return render_template("index.html", metrics=METRICS, interval=config.RADAR_REFRESH)


@app.route("/instructions")
def instructions():
    return render_template("instructions.html")


@app.route("/api/items")
def api_items():
    try:
        items = market.get_all_items()
    except market.MarketError as exc:
        return jsonify(error=str(exc), has_cache=bool(load_scan_cache(config.SCAN_CACHE_JSON))), 503
    cache = load_scan_cache(config.SCAN_CACHE_JSON)
    cached = None
    if cache:
        cached = {"created": cache["created"], "count": len(cache["rows"]), "info": cache["info"]}
    return jsonify(items=items, watchlist=config.WATCHLIST, cache=cached)


@app.route("/api/progress")
def progress():
    return jsonify(state)


def run(options, from_cache, metric, limit):
    global state
    start = time.monotonic()

    def update(n, total):
        global state
        if cancel.is_set():
            raise Cancelled
        elapsed = time.monotonic() - start
        if n == total or n % 50 == 0 or options["mode"] == "live":
            state = {
                "status": "running",
                "processed": n,
                "total": total,
                "eta_seconds": round(elapsed * (total - n) / n),
            }

    try:
        if from_cache:
            cached = load_scan_cache(config.SCAN_CACHE_JSON)
            if not cached:
                raise ValueError("Brak zapisanego skanu.")
            rows, info = cached["rows"], cached["info"]
            info["weights"] = weights(info["history"]).copy()
            compute_demand_scores(rows, info["history"])
        else:
            rows, info = scan(**options, progress_callback=update)

        if cancel.is_set():
            raise Cancelled
        selected = export(rows, info, metric, limit, save=not from_cache)
        state = {
            "status": "finished",
            "count": len(selected),
            "available": len(rows),
            "metric": metric,
            "preview": selected[:50],
            "info": info,
            "from_cache": from_cache,
            "started": min(r["observed_at"] for r in rows),
            "ended": max(r["observed_at"] for r in rows),
            "seconds": round(time.monotonic() - start, 3),
            "download_url": "/download/output.xlsx",
        }
    except Cancelled:
        state = {"status": "cancelled"}
    except Exception as exc:
        log.exception("Błąd skanu")
        state = {"status": "error", "error": str(exc)}
    finally:
        lock.release()


@app.post("/api/run")
@app.post("/api/build-cache")
def start_scan():
    global state
    from_cache = request.path.endswith("build-cache")
    payload = request.get_json()
    if not isinstance(payload, dict):
        return jsonify(error="Niepoprawne parametry."), 400
    slugs = payload.get("slugs")
    metric = payload.get("top_n_by", config.TOP_N_BY)
    mode = payload.get("mode", "live")
    limit = payload.get("max_output", config.MAX_ITEMS_OUTPUT)
    if not isinstance(metric, str) or metric not in METRICS or type(limit) is not int or limit < 0:
        return jsonify(error="Sprawdź sortowanie i limit wyników."), 400
    if mode not in ("daily", "live"):
        return jsonify(error="Nieznany tryb."), 400
    if not from_cache and (
        not isinstance(slugs, list) or not slugs or not all(isinstance(s, str) for s in slugs)
    ):
        return jsonify(error="Wybierz przedmioty."), 400
    for field in ("refresh", "use_statistics", "tradable_only", "wfcd"):
        if field in payload and type(payload[field]) is not bool:
            return jsonify(error="Niepoprawne opcje skanu."), 400
    if not lock.acquire(blocking=False):
        return jsonify(error="Skanowanie już trwa."), 409
    cancel.clear()
    options = {
        "slugs": slugs,
        "mode": mode,
        "use_statistics": payload.get("use_statistics", True),
        "refresh": payload.get("refresh", False),
        "tradable_only": payload.get("tradable_only", True),
        "include_wfcd": payload.get("wfcd", False) or metric == "estimated_grind_yield",
    }
    state = {"status": "running", "processed": 0, "total": 0 if from_cache else len(slugs)}

    threading.Thread(target=run, args=(options, from_cache, metric, limit), daemon=True).start()
    return jsonify(started=True)


@app.route("/download/output.xlsx")
def download_output():
    if state["status"] != "finished" or not config.OUTPUT_XLSX.exists():
        return jsonify(error="Brak gotowego raportu."), 404
    return send_file(config.OUTPUT_XLSX, as_attachment=True, max_age=0)


if __name__ == "__main__":
    import sys

    from werkzeug.serving import make_server

    server = make_server("127.0.0.1", 8000, app, threaded=True)
    live.start()
    print("Warframe Demand Tracker • http://127.0.0.1:8000", flush=True)
    if "--no-browser" not in sys.argv and ("--open" in sys.argv or getattr(sys, "frozen", False)):
        threading.Timer(1, webbrowser.open, args=("http://127.0.0.1:8000",)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        live.stop()
        server.server_close()
