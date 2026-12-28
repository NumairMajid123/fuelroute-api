"""Convert the assessment CSV into route-ready station coordinates in one batch call."""
import csv
import io
from pathlib import Path

import requests
from django.core.management.base import BaseCommand, CommandError

US_STATES = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split())
CENSUS_BATCH_URL = "https://geocoding.geo.census.gov/geocoder/locations/addressbatch"


class Command(BaseCommand):
    help = "Geocode the supplied truckstop CSV once and write local station coordinates."

    def add_arguments(self, parser):
        parser.add_argument("source", nargs="?", default="data/fuel-prices-for-be-assessment.csv")
        parser.add_argument("--output", default="data/fuel_prices_geocoded.csv")

    def handle(self, *args, **options):
        source = Path(options["source"])
        output = Path(options["output"])
        if not source.exists():
            raise CommandError(f"CSV not found: {source}")
        with source.open(newline="", encoding="utf-8-sig") as stream:
            rows = list(csv.DictReader(stream))
        eligible = [(index, row) for index, row in enumerate(rows) if row.get("State", "").strip().upper() in US_STATES]
        if len(eligible) > 10000:
            raise CommandError("Census batch geocoding accepts at most 10,000 records per request.")

        request_csv = io.StringIO()
        writer = csv.writer(request_csv, lineterminator="\n")
        for index, row in eligible:
            # Assessment addresses are highway exits. Census may match some, but unmatched
            # records are omitted from the priced-station output rather than guessed.
            writer.writerow([index, row.get("Address", ""), row.get("City", ""), row.get("State", ""), ""])
        try:
            response = requests.post(CENSUS_BATCH_URL, data={"benchmark": "Public_AR_Current"}, files={"addressFile": (source.name, request_csv.getvalue().encode(), "text/csv")}, timeout=(5, 120))
            response.raise_for_status()
        except requests.RequestException as exc:
            raise CommandError(f"Census batch geocoder failed: {exc}") from exc

        coordinates = {}
        for result in csv.reader(io.StringIO(response.text)):
            if len(result) < 6 or result[2].strip().lower() != "match":
                continue
            try:
                longitude, latitude = (float(value.strip()) for value in result[5].split(","))
                coordinates[int(result[0])] = (latitude, longitude)
            except (ValueError, TypeError):
                continue

        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("w", newline="", encoding="utf-8") as stream:
            fields = ["name", "latitude", "longitude", "price_per_gallon", "address"]
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            for index, row in eligible:
                if index not in coordinates:
                    continue
                latitude, longitude = coordinates[index]
                writer.writerow({"name": row.get("Truckstop Name", "Fuel stop"), "latitude": latitude, "longitude": longitude, "price_per_gallon": row.get("Retail Price", ""), "address": ", ".join(filter(None, (row.get("Address", ""), row.get("City", ""), row.get("State", ""))))})
        self.stdout.write(self.style.SUCCESS(f"Wrote {len(coordinates)} matched US stations from {len(eligible)} US price rows to {output}."))
