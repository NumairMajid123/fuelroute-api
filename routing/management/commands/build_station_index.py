"""Build routing/data/stations_geocoded.csv from the raw OPIS fuel price file.

    python manage.py build_station_index

Why this exists: the supplied CSV has street-level text but no coordinates, and
geocoding ~6,700 stations against a rate-limited free API at request time would
be slow and unreliable. We geocode once, offline, to the station's city (mean of
the city's ZIP-code centroids) and commit the result.

Cleaning rules (documented in the README):
  * Canadian provinces are dropped (the API is USA-only).
  * Several rows can share one OPIS Truckstop ID with different prices; we keep
    the LOWEST price per station.
  * Whitespace is normalised.
"""
import csv
from pathlib import Path

from django.core.management.base import BaseCommand

from routing.services.geocoding import lookup_city

CANADA = {"AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"}
DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def clean(value: str) -> str:
    return " ".join((value or "").split())


class Command(BaseCommand):
    help = "Geocode the OPIS fuel price CSV (city level, offline) into stations_geocoded.csv"

    def add_arguments(self, parser):
        parser.add_argument("--source", default=str(DATA_DIR / "fuel_prices.csv"))
        parser.add_argument("--output", default=str(DATA_DIR / "stations_geocoded.csv"))

    def handle(self, *args, **opts):
        best: dict[str, dict] = {}
        total = canada = 0
        with open(opts["source"], newline="", encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                total += 1
                state = clean(row["State"]).upper()
                if state in CANADA:
                    canada += 1
                    continue
                sid = clean(row["OPIS Truckstop ID"])
                price = float(row["Retail Price"])
                rec = {
                    "id": sid,
                    "name": clean(row["Truckstop Name"]),
                    "address": clean(row["Address"]),
                    "city": clean(row["City"]),
                    "state": state,
                    "price": price,
                }
                if sid not in best or price < best[sid]["price"]:
                    best[sid] = rec

        unresolved = []
        rows = []
        for rec in best.values():
            hit = lookup_city(rec["city"], rec["state"])
            if not hit:
                unresolved.append(rec)
                continue
            rec["lat"], rec["lng"] = round(hit[0], 5), round(hit[1], 5)
            rows.append(rec)
        rows.sort(key=lambda r: int(r["id"]) if r["id"].isdigit() else r["id"])

        with open(opts["output"], "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(
                fh, fieldnames=["id", "name", "address", "city", "state", "price", "lat", "lng"]
            )
            writer.writeheader()
            for r in rows:
                r["price"] = f"{r['price']:.5f}"
                writer.writerow(r)

        self.stdout.write(
            f"{total} raw rows -> {canada} Canadian dropped -> {len(best)} unique US stations "
            f"-> {len(rows)} geocoded, {len(unresolved)} unresolved"
        )
        for rec in unresolved:
            self.stdout.write(self.style.WARNING(f"  unresolved: {rec['city']}, {rec['state']} (id {rec['id']})"))
