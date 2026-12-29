# FuelRoute API

Django API that takes a **start** and **finish** inside the USA and returns the driving route, the
cost-optimal fuel stops along it (500-mile range), the total fuel spend (10 MPG) and a map.

* Django 6.1 (latest stable) + Django REST Framework, no database (stateless)
* Routing: **OSRM** public API (free, no key) – **one call per route**
* Geocoding: offline for `City, ST` / ZIP / `lat,lng` (0 calls); Nominatim only for free-form addresses
* Fuel prices: the supplied OPIS CSV, pre-geocoded once and held in memory

## Run

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py runserver            # http://127.0.0.1:8000
python -m pytest                      # 188 tests
```

Optional env vars: `MAP_TILE_URL` (map tiles, default keyless Esri), `OSRM_BASE_URL` (default public demo server – use your own instance in production),
`NOMINATIM_URL`, `FUELROUTE_USER_AGENT`, `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`.
No internet? `python scripts/mock_osrm.py` + `OSRM_BASE_URL=http://127.0.0.1:5001` serves a fake road.

## Endpoints

| | |
|---|---|
| `GET/POST /api/route/` | `start`, `finish` (+ optional `corridor_miles`, 1–25, default 10) → JSON with route, stops, cost and GeoJSON map |
| `GET /api/route/map/?start=..&finish=..` | Interactive map page (Leaflet + Esri tiles) with numbered fuel stops. URL is in `map.html_url` of the JSON |
| `GET /api/health/` | liveness + station count |
| `GET /api/docs/` | **Swagger UI** (try the API in the browser) · `/api/redoc/` ReDoc · `/api/schema/` OpenAPI 3 |

`start` / `finish` accept `"Dallas, TX"`, `"Dallas, Texas"`, `"75201"`, `"32.77,-96.80"`, or a street address.
A Postman collection is in `postman/`.

```bash
curl "http://127.0.0.1:8000/api/route/?start=New%20York,%20NY&finish=Los%20Angeles,%20CA"
```

Response (abridged): `route.distance_miles`, `fuel_stops[]` (station, price, route mile, gallons, cost),
`fuel_summary.total_fuel_cost_usd`, `map.geojson` (route LineString + start/finish/stop points), `meta`
(external API call counts, elapsed ms). Errors are `{"error": {"code", "message"}}` with 400 (bad/non-US location),
422 (no feasible fuel plan) or 502 (upstream down).

## How it works

1. **Geocode** both ends (offline where possible).
2. **One OSRM call** (`overview=full`, polyline6). Results are cached, so the map page and repeat requests cost 0 calls.
3. **Corridor search**: route resampled to ~1 mile; a coarse numpy pass discards far stations, an exact pass finds each
   remaining station's nearest route point → *route mile* and *off-route distance*.
4. **Optimiser** (`routing/services/optimizer.py`): exact dynamic programme over (station × fuel level, 0.1-mile resolution).
   Optimal for any prices **and** detours (detour fuel is burned and paid for); vectorised with numpy.
   It is verified against an independent brute-force solver on 150 random instances.
5. **Cost**: gallons bought × that station's price. Typical latency 50–250 ms warm, ~0 ms cached.

## Assumptions (please read)

* **Station locations are city-level.** The CSV has highway/exit text but no coordinates, and geocoding 6,700
  stations through a rate-limited free API per request would be slow. `python manage.py build_station_index` geocodes
  each station once, offline, to its city (mean of the city's ZIP centroids; 6,626/6,626 resolved) and writes
  `routing/data/stations_geocoded.csv`. Hence the 10-mile corridor tolerance.
* **Cleaning:** Canadian rows dropped; several rows share an OPIS ID with different prices → the **lowest** price is kept.
* **Starting tank is full** (500 mi). Money spent counts all fuel burned: the starting tank is valued at the price of the
  listed station nearest the start, the rest at the stops chosen. `fuel_summary` breaks both out, so it is easy to
  report only stop purchases (`cost_of_purchases_at_stops_usd`) if preferred.
* Arrive at the destination with ~0 fuel (no reserve); stopping adds a detour of 2 × off-route distance.
* A 1-cent per-stop penalty prevents adding a stop to save a fraction of a cent.
* The OSRM demo server is for light use; self-host or set `OSRM_BASE_URL` for production.

## Layout

```
config/                 settings, urls
routing/views.py        API + map page + error handling
routing/services/       geocoding, osrm client, stations index, optimizer, planner (orchestration)
routing/management/     build_station_index command
routing/data/           raw CSV + geocoded stations
routing/tests/          optimiser vs brute force, API, geocoding, OSRM client
```
