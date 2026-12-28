"""Geocoding, route retrieval, and fuel stop planning."""
import csv
import json
import math
import os
from functools import lru_cache
from pathlib import Path

import requests
from django.conf import settings

MAX_RANGE_MILES = 500.0
MPG = 10.0
MILES_PER_METER = 1 / 1609.344
GEOCODER_URL = os.getenv("GEOCODER_URL", "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress")
OSRM_URL = os.getenv("OSRM_URL", "https://router.project-osrm.org")
FUEL_PRICES_FILE = Path(os.getenv("FUEL_PRICES_FILE", settings.BASE_DIR / "data" / "fuel_prices_geocoded.csv"))


class RouteError(Exception):
    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.status_code = status_code


def _is_us_address(address):
    """Require an explicit US state/ZIP or USA marker, avoiding international inputs."""
    lowered = address.lower()
    return any(token in lowered for token in (" united states", ", usa", " usa", " us")) or bool(__import__("re").search(r"\b(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC)\s+\d{5}\b|,\s*(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC)\b", address, __import__("re").I))


@lru_cache(maxsize=512)
def geocode(address):
    if not _is_us_address(address):
        raise RouteError("Use a US address that includes a state, ZIP code, or USA.")
    try:
        response = requests.get(GEOCODER_URL, params={"address": address, "benchmark": "Public_AR_Current", "format": "json"}, timeout=(2, 5))
        response.raise_for_status()
        matches = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise RouteError("Geocoding service is unavailable. Try again shortly.", 502) from exc
    matches = matches.get("result", {}).get("addressMatches", [])
    if not matches:
        raise RouteError(f"Could not find a US location for '{address}'.", 404)
    item = matches[0]
    return {"lat": float(item["coordinates"]["y"]), "lon": float(item["coordinates"]["x"]), "label": item.get("matchedAddress", address)}


def _route(start, finish):
    coords = f"{start['lon']},{start['lat']};{finish['lon']},{finish['lat']}"
    try:
        response = requests.get(f"{OSRM_URL.rstrip('/')}/route/v1/driving/{coords}", params={"overview": "full", "geometries": "geojson", "steps": "false"}, timeout=(2, 12))
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise RouteError("Routing service is unavailable. Try again shortly.", 502) from exc
    if payload.get("code") != "Ok" or not payload.get("routes"):
        raise RouteError("No drivable route was found between those locations.", 422)
    route = payload["routes"][0]
    return route["geometry"]["coordinates"], route["distance"] * MILES_PER_METER, route.get("duration", 0)


@lru_cache(maxsize=1)
def load_fuel_prices():
    """CSV columns: name,latitude,longitude,price_per_gallon[,address]."""
    rows = []
    if not FUEL_PRICES_FILE.exists():
        return rows
    with FUEL_PRICES_FILE.open(newline="", encoding="utf-8-sig") as source:
        for row in csv.DictReader(source):
            try:
                lat = float(row.get("latitude") or row.get("lat"))
                lon = float(row.get("longitude") or row.get("lon") or row.get("lng"))
                price = float(row.get("price_per_gallon") or row.get("Retail Price") or row.get("price") or row.get("price_per_gal"))
                if not (-90 <= lat <= 90 and -180 <= lon <= 180 and price > 0):
                    continue
            except (TypeError, ValueError):
                continue
            rows.append({"name": row.get("name") or row.get("Truckstop Name") or row.get("station") or "Fuel stop", "lat": lat, "lon": lon, "price_per_gallon": price, "address": row.get("address") or ", ".join(filter(None, (row.get("Address"), row.get("City"), row.get("State"))))})
    return rows


def _haversine(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 3958.7613 * 2 * math.asin(min(1, math.sqrt(h)))


def _route_candidates(stations, coordinates):
    """Project stations to the nearest route vertex; reject stations far from the route."""
    route_latlon = [(lat, lon) for lon, lat in coordinates]
    output = []
    for station in stations:
        best = min(enumerate(route_latlon), key=lambda pair: _haversine((station["lat"], station["lon"]), pair[1]))
        offset = _haversine((station["lat"], station["lon"]), best[1])
        if offset <= 8:
            output.append({**station, "route_index": best[0], "route_offset_miles": offset})
    return output


def _optimal_stops(distance, stations, coordinates):
    """Choose the cheapest reachable stop at each full-tank interval.

    Every trip begins with a full tank. Candidate prices must be local to the route.
    If price rows are unavailable, return required generic fuel intervals with unknown price.
    """
    if distance <= MAX_RANGE_MILES:
        return []
    candidates = _route_candidates(stations, coordinates)
    if not candidates:
        return [{"sequence": i, "route_distance_miles": round(min(i * MAX_RANGE_MILES, distance), 1), "fuel_price": None, "station": None, "reason": "No matching fuel-price rows were available near this route."} for i in range(1, math.ceil(distance / MAX_RANGE_MILES))]
    # Route vertices are ordered; their index approximates route order. Greedy lowest price
    # among stations reachable before the next mandatory stop gives a cost-effective plan.
    stations_by_progress = sorted(candidates, key=lambda item: item["route_index"])
    progress_miles = []
    cumulative = 0.0
    for index, coord in enumerate(coordinates):
        if index:
            cumulative += _haversine((coordinates[index - 1][1], coordinates[index - 1][0]), (coord[1], coord[0]))
        progress_miles.append(cumulative)
    for station in stations_by_progress:
        station["route_distance_miles"] = progress_miles[station["route_index"]]
    stops, current_mile = [], 0.0
    while distance - current_mile > MAX_RANGE_MILES:
        reachable = [s for s in stations_by_progress if current_mile + 30 < s["route_distance_miles"] <= current_mile + MAX_RANGE_MILES]
        if reachable:
            # If a cheaper station exists beyond an affordable nearby station, favor it;
            # otherwise buy at the cheapest option in the reachable window.
            chosen = min(reachable, key=lambda s: (s["price_per_gallon"], -s["route_distance_miles"]))
            next_mile = chosen["route_distance_miles"]
            stops.append({"sequence": len(stops) + 1, "route_distance_miles": round(next_mile, 1), "fuel_price": chosen["price_per_gallon"], "station": {"name": chosen["name"], "address": chosen["address"], "location": {"latitude": chosen["lat"], "longitude": chosen["lon"]}}, "route_offset_miles": round(chosen["route_offset_miles"], 2)})
            current_mile = next_mile
        else:
            # A real stop is needed before the range expires. Mark the waypoint so a caller
            # can see the gap in the supplied station data rather than claim a feasible plan.
            current_mile += MAX_RANGE_MILES
            stops.append({"sequence": len(stops) + 1, "route_distance_miles": round(current_mile, 1), "fuel_price": None, "station": None, "reason": "No listed station is within vehicle range at this point."})
    return stops


def plan_route(start_text, finish_text):
    start = geocode(start_text)
    finish = geocode(finish_text)
    coordinates, distance, duration = _route(start, finish)
    prices = load_fuel_prices()
    stops = _optimal_stops(distance, prices, coordinates)
    priced_stops = [stop for stop in stops if stop["fuel_price"] is not None]
    gallons = distance / MPG
    if distance <= MAX_RANGE_MILES:
        # Use the cheapest route-local price as the trip's fill-up price estimate.
        nearby = _route_candidates(prices, coordinates)
        effective_price = min((station["price_per_gallon"] for station in nearby), default=None)
        estimated_cost = gallons * effective_price if effective_price is not None else None
    else:
        # The route begins with a full tank, but its purchase price is unknown. Use the
        # average of the selected route prices as a disclosed estimate for all consumed fuel.
        effective_price = sum(stop["fuel_price"] for stop in priced_stops) / len(priced_stops) if priced_stops else None
        estimated_cost = gallons * effective_price if effective_price is not None and len(priced_stops) == len(stops) else None
    return {
        "start": start,
        "finish": finish,
        "distance_miles": round(distance, 2),
        "duration_seconds": round(duration),
        "vehicle": {"max_range_miles": MAX_RANGE_MILES, "miles_per_gallon": MPG},
        "fuel_stops": stops,
        "fuel_estimate": {"total_gallons": round(gallons, 2), "estimated_total_cost_usd": round(estimated_cost, 2) if estimated_cost is not None else None, "method": "distance / 10 MPG; for trips over 500 miles, uses the average price of selected listed stops as a proxy for all gallons, including the starting tank; null when station coverage is incomplete"},
        "map": {"type": "LineString", "coordinates": coordinates, "coordinate_order": "longitude,latitude", "tiles_url_template": "https://tile.openstreetmap.org/{z}/{x}/{y}.png", "attribution": "© OpenStreetMap contributors"},
        "data": {"fuel_price_source": str(FUEL_PRICES_FILE), "fuel_price_rows_loaded": len(prices), "routing_provider": "OSRM public demo server", "geocoding_provider": "Nominatim"},
    }
