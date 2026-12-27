import sys
from pathlib import Path

BASE_DIR = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
CACHE_DIR = BASE_DIR / "cache"
OUTPUT_DIR = BASE_DIR / "output"
OUTPUT_XLSX = OUTPUT_DIR / "warframe_demand_tracker.xlsx"
SCAN_CACHE_JSON = OUTPUT_DIR / "warframe_demand_tracker_cache.json"

WATCHLIST = [
    "ash_prime_set",
    "wisp_prime_set",
    "gara_prime_set",
    "braton_prime_receiver",
    "arcane_energize",
    "primed_flow",
    "ember_prime_set",
    "primed_pressure_point",
    "primed_chamber",
    "revenant_prime_set",
]
# Domyślnie CLI pobiera dzienny przegląd rynku. Opcja --live włącza pełny skan API.
USE_ALL_MARKET_ITEMS = True
ALL_MARKET_ITEMS_LIMIT = 0
MAX_ITEMS_OUTPUT = 200
TOP_N_BY = "market_demand_index"
TRADABLE_ONLY = True
LIVE_TTL_SECONDS = 120
WFCD_CACHE_TTL_HOURS = 24
OVERFRAME_ENABLED = False
OVERFRAME_MAX_ITEMS_PER_RUN = 20
OVERFRAME_DELAY_SECONDS = 2.0
USER_AGENT = "WarframeDemandTracker/2.0 (github.com/Hubiksus/warframe-demand-tracker)"

# Dwa różne modele. Wagi są normalizowane do sumy 1.
MARKET_DEMAND_WEIGHTS = {"volume_48h": 0.70, "buy_orders_count": 0.30}
ORDER_WEIGHTS = {"buy_orders_count": 0.70, "buy_activity": 0.30}

# Automatyczny skan przy uruchomieniu aplikacji okienkowej.
RADAR_DB = CACHE_DIR / "live.sqlite3"
RADAR_MAX_AGE = 2 * 3600
RADAR_REFRESH = 4
