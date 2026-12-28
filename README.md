# FuelRoute API

A Django API that returns a US driving route, suggested fuel stops, and an estimated fuel bill. It uses two single-result US Census geocoding lookups and one OSRM route lookup per request. Fuel prices are read locally from CSV, so station prices add no external calls.

## Run locally

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp data/fuel_prices.example.csv data/fuel_prices.csv
python manage.py runserver
```

The supplied assessment CSV is in `data/fuel-prices-for-be-assessment.csv`. Run `python manage.py geocode_fuel_prices` once to match US truckstop rows to coordinates using the Census batch geocoder and create `data/fuel_prices_geocoded.csv`. The batch file is under the Census 10,000-record limit. Unmatched rows and Canadian provinces are skipped. The API reads the generated file locally. You may set `FUEL_PRICES_FILE` to another path; accepted columns are `name,latitude,longitude,price_per_gallon,address`.

## Endpoint

`GET /api/route?start=Seattle%2C%20WA&finish=Portland%2C%20OR`

Inputs must identify US locations (include a state, ZIP code, or USA). Response includes an encoded-as-GeoJSON LineString coordinate array that a client can draw on a map, route distance and duration, fuel-stop suggestions, and cost estimate. Coordinates use `[longitude, latitude]` order.

Vehicle assumptions are fixed at 500 miles maximum range and 10 MPG. The route starts with a full tank. Fuel cost is `distance / 10 * listed price`; for trips over 500 miles the average selected stop price estimates all gallons, including the starting tank, since its purchase price is not in the input. It is returned as `null` if station price coverage is incomplete. Stop placement uses route-nearby stations from the CSV (within 8 miles of route) and reports a missing station gap when no listed station is reachable.

## Providers and operational notes

- Routing: [OSRM](https://project-osrm.org/) public demo endpoint. The demo is intended for reasonable non-commercial use, has no uptime guarantee, and should be replaced with a self-hosted OSRM or contracted endpoint for production.
- Geocoding: [US Census Geocoder](https://geocoding.geo.census.gov/geocoder/Geocoding_Services_API.html). Each route request makes two lookups; the one-time station import uses its batch endpoint.
- Map background: OpenStreetMap tiles; display attribution. The API returns route geometry rather than a rendered map image, so clients can use Leaflet or another map viewer.

Environment settings: `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`, `OSRM_URL`, `GEOCODER_URL`, and `FUEL_PRICES_FILE`.
