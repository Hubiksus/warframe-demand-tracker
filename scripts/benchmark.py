"""Pomiar od wywołania skanu po zapis XLSX, bez kosztu startu interpretera i UI."""

import sys
import time
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main

SLUGS = [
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


def run(path):
    start = time.perf_counter()
    rows = main.process_slug_batch(SLUGS)
    main.build_workbook(rows, path)
    return time.perf_counter() - start, rows


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        output = Path(folder) / "benchmark.xlsx"
        elapsed, fresh = run(output)
        print(f"Live + Excel: {elapsed:.6f} s, {len(fresh)} wierszy")
        if hasattr(main.market, "_live"):
            with patch.object(main.market, "_get", side_effect=AssertionError("Wywołanie API")):
                repeats = [run(output) for _ in range(15)]
            assert all(rows == fresh for _, rows in repeats)
            cached = median(t for t, _ in repeats)
            print(f"Mediana 15 powtórzeń + Excel: {cached:.6f} s")
