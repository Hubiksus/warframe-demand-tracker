"""Ranking zgodny z podglądem także przed przeliczeniem w Excelu."""

from pathlib import Path
from tempfile import NamedTemporaryFile

from xlsxwriter import Workbook

from demand import METRICS, weights


def build_workbook(rows, output_path, report_name="Indeks popytu"):
    if not rows:
        raise ValueError("Brak wyników do eksportu.")
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output_path.parent, suffix=".xlsx", delete=False) as f:
        tmp = Path(f.name)
    try:
        with Workbook(
            tmp, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}
        ) as wb:
            write_report(wb, rows, report_name)
        tmp.replace(output_path)
    finally:
        tmp.unlink(missing_ok=True)


def write_report(wb, rows, report_name):
    daily = rows[0]["source"] == "daily"
    history = rows[0]["history"]
    sheet = wb.add_worksheet("Ranking")
    notes = wb.add_worksheet("Metoda")
    header = wb.add_format(
        {"bg_color": "#153349", "font_color": "white", "bold": True, "valign": "vcenter"}
    )
    number = wb.add_format({"num_format": "0.0", "bold": True})
    editable = wb.add_format({"num_format": "0%", "bg_color": "#FFF1A3"})
    source = "Yumeo • TOP 5 dziennie" if daily else "warframe.market • PC"
    columns = [
        ("Lp.", "rank", 7),
        ("Przedmiot", "item_name", 38),
        ("Wariant", "variant", 15),
        ("Min. sprz. / szt.", "lowest_sell_price", 18),
        ("Śr. 5 / szt.", "avg_sell_price_top5", 15),
        ("Kupno ≤5" if daily else "Kupno online", "buy_orders_count", 17),
        ("Sprzedaż ≤5" if daily else "Sprzedaż online", "sell_orders_count", 19),
        ("Wol. 48 h", "volume_48h", 13),
        ("Śr. / aktywny dzień", "volume_90d_avg", 22),
        ("Dni z danymi", "days_reported", 16),
        ("Maks. kup. / szt.", "highest_buy_price", 19),
        ("Kupno (szt.)", "total_buy_quantity", 16),
        ("Indeks", "market_demand_index", 12),
        ("Szac. plat/min", "estimated_grind_yield", 17),
        ("Kategoria", "category", 32),
        ("Overframe", "overframe_usage_text", 25),
        ("Jak zdobyć", "acquisition_note", 64),
        ("Czas źródła UTC", "observed_at", 32),
        ("Użycie", "crafting_uses_text", 46),
        ("Źródło", "source", 29),
        ("Aktywność kupna", "buy_activity", 21),
        ("Slug", "slug", 40),
    ]
    sheet.freeze_panes(1, 3)
    sheet.set_row(0, 27)
    for col, (title, _, width) in enumerate(columns):
        sheet.write(0, col, title, header)
        sheet.set_column(col, col, width)
    sheet.set_column("W:X", 14, None, {"hidden": True})
    sheet.write_row("W1", ["Sygnał 1", "Sygnał 2"], header)
    for i, row in enumerate(rows, 1):
        sheet.write_row(
            i, 0, [source if key == "source" else row.get(key) for _, key, _ in columns]
        )
        if row["signals"]:
            sheet.write_row(i, 22, row["signals"])
            formula = (
                f"=IF(SUM(Metoda!$B$2:$B$3)>0,ROUND((W{i + 1}*Metoda!$B$2+"
                f'X{i + 1}*Metoda!$B$3)/SUM(Metoda!$B$2:$B$3),1),"")'
            )
            sheet.write_formula(i, 12, formula, number, row["market_demand_index"])
    sheet.autofilter(0, 0, len(rows), len(columns) - 1)
    sheet.conditional_format(
        1,
        12,
        len(rows),
        12,
        {"type": "2_color_scale", "min_color": "#F1F6FA", "max_color": "#42CFAC"},
    )
    notes.set_column("A:A", 110)
    notes.set_column("B:B", 15)
    notes.write_row("A1", ["Sygnały indeksu • " + source, "Waga"], header)
    for i, (key, weight) in enumerate(weights(history).items(), 1):
        notes.write(i, 0, METRICS[key])
        notes.write(i, 1, weight, editable)
    for i, line in enumerate(
        [
            "Sortowanie przy eksporcie • " + report_name,
            "Indeks 0–100 jest względny. Sygnały w W i X obliczono logarytmicznie przed ograniczeniem wyników.",
            "Aktywność kupna sumuje wagi ofert. Waga spada z 1 o połowę co dobę od aktualizacji.",
            "Po edycji wag posortuj ponownie. Puste pole oznacza brak danych. Ceny w platynie za sztukę.",
            "Wolumen oznacza zgłoszone zamknięcia w warframe.market. Średnia obejmuje dni z wpisami w oknie 90 dni.",
            "R oznacza rangę, C i A liczbę gwiazdek cyan i amber. Plat/min jest szacunkiem.",
            "https://git.yumeo.dev/Yumeo/wfmarket-prices"
            if daily
            else "https://api.warframe.market",
            "Próbka do 5 ofert każdej strony na przedmiot, przed rozdzieleniem wariantów."
            if daily
            else "Oferty użytkowników online i w grze w chwili pobrania. Historia z API v1, jeśli dostępna.",
        ],
        4,
    ):
        notes.write(i, 0, line)
