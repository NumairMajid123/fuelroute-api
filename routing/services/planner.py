"""Orchestrates geocoding -> routing -> corridor search -> optimisation -> response payload."""
from __future__ import annotations

import hashlib
import time

from django.conf import settings
from django.core.cache import cache

from .geocoding import Geocoder, GeocodingError
from .optimizer import Candidate, NoFeasiblePlan, plan_fuel_stops
from .osrm import fetch_route, resample
from .stations import get_index


def _cache_key(start: str, finish: str, corridor: float) -> str:
    raw = f"{start.strip().lower()}|{finish.strip().lower()}|{corridor:.2f}"
    return "route:" + hashlib.sha256(raw.encode()).hexdigest()


def build_route_plan(start_q: str, finish_q: str, corridor_miles: float | None = None) -> dict:
    cfg = settings.FUELROUTE
    corridor = float(corridor_miles or cfg["DEFAULT_CORRIDOR_MILES"])
    key = _cache_key(start_q, finish_q, corridor)
    if (hit := cache.get(key)) is not None:
        hit = {**hit, "meta": {**hit["meta"], "cached": True, "routing_api_calls": 0, "geocoding_api_calls": 0}}
        return hit

    t0 = time.perf_counter()
    geocoder = Geocoder()
    start = geocoder.geocode(start_q)
    finish = geocoder.geocode(finish_q)
    if abs(start.lat - finish.lat) < 1e-6 and abs(start.lng - finish.lng) < 1e-6:
        raise GeocodingError("Start and finish are the same location.")

    route = fetch_route(start, finish)                    # the ONE routing API call
    pts, cum = resample(route, 1.0)                       # 1-mile spacing for matching
    index = get_index()
    matches = index.near_route(pts, cum, corridor)

    range_miles, mpg = cfg["VEHICLE_RANGE_MILES"], cfg["VEHICLE_MPG"]
    cands = [
        Candidate(i, m.route_mile, m.station.price, 2.0 * m.off_route_miles)
        for i, m in enumerate(matches)
    ]
    plan = plan_fuel_stops(
        cands, route.distance_miles,
        range_miles=range_miles, mpg=mpg, stop_penalty=cfg["STOP_PENALTY_USD"],
    )

    # Value of the fuel the vehicle departs with: a full tank assumed bought at the
    # listed station closest to the origin.
    origin_station, origin_gap = index.nearest_to(start.lat, start.lng)
    initial_gal_used = max(0.0, plan.consumed_gallons - plan.purchased_gallons)
    initial_cost = initial_gal_used * origin_station.price
    initial_cost = round(initial_cost, 2)

    stops_out = []
    for n, s in enumerate(plan.stops, 1):
        m = matches[s.candidate.key]
        stops_out.append({
            "stop": n,
            "station": m.station.as_dict(),
            "price_per_gallon": round(m.station.price, 3),
            "route_mile": round(m.route_mile, 1),
            "off_route_miles": round(m.off_route_miles, 1),
            "gallons_purchased": round(s.gallons, 2),
            "cost_usd": round(s.cost, 2),
            "fuel_on_arrival_gallons": round(s.fuel_on_arrival, 2),
            "fuel_after_fill_gallons": round(s.fuel_after, 2),
        })

    # Line items are rounded to cents first so that the displayed parts add up exactly.
    purchases_cost = round(sum(s["cost_usd"] for s in stops_out), 2)
    total_cost = round(purchases_cost + initial_cost, 2)

    geometry = [[round(lon, 5), round(lat, 5)] for lat, lon in resample(route, 0.4)[0]]
    features = [
        {"type": "Feature", "properties": {"kind": "route"},
         "geometry": {"type": "LineString", "coordinates": geometry}},
        {"type": "Feature", "properties": {"kind": "start", "label": start.label},
         "geometry": {"type": "Point", "coordinates": [start.lng, start.lat]}},
        {"type": "Feature", "properties": {"kind": "finish", "label": finish.label},
         "geometry": {"type": "Point", "coordinates": [finish.lng, finish.lat]}},
    ]
    for s in stops_out:
        st = s["station"]
        features.append({
            "type": "Feature",
            "properties": {
                "kind": "fuel_stop", "stop": s["stop"], "name": st["name"],
                "city": st["city"], "state": st["state"],
                "price_per_gallon": s["price_per_gallon"], "gallons": s["gallons_purchased"],
                "cost_usd": s["cost_usd"], "route_mile": s["route_mile"],
            },
            "geometry": {"type": "Point", "coordinates": [st["lng"], st["lat"]]},
        })

    payload = {
        "start": start.as_dict(),
        "finish": finish.as_dict(),
        "route": {
            "distance_miles": round(route.distance_miles, 1),
            "duration_hours": round(route.duration_hours, 2),
        },
        "vehicle": {"range_miles": range_miles, "mpg": mpg, "tank_gallons": range_miles / mpg},
        "fuel_stops": stops_out,
        "fuel_summary": {
            "total_fuel_cost_usd": total_cost,
            "total_gallons_burned": round(plan.consumed_gallons, 2),
            "gallons_purchased_at_stops": round(plan.purchased_gallons, 2),
            "cost_of_purchases_at_stops_usd": purchases_cost,
            "initial_tank": {
                "gallons_used": round(initial_gal_used, 2),
                "price_per_gallon": round(origin_station.price, 3),
                "cost_usd": initial_cost,
                "priced_at_station": {**origin_station.as_dict(), "miles_from_start": round(origin_gap, 1)},
            },
            "gallons_left_at_destination": round(plan.leftover_gallons, 2),
            "average_price_per_gallon": round(total_cost / plan.consumed_gallons, 3) if plan.consumed_gallons else None,
        },
        "map": {"geojson": {"type": "FeatureCollection", "features": features}},
        "assumptions": [
            "Vehicle starts with a full 500-mile tank, valued at the price of the listed station nearest the start.",
            f"Only stations within {corridor:g} miles of the route are considered; station positions are city-level.",
            "Fuel stops are chosen by an exact dynamic programme that minimises money spent, including detour fuel.",
            "Station price is the lowest price listed for that station in the supplied file.",
        ],
        "meta": {
            "cached": False,
            "routing_api_calls": 1,
            "geocoding_api_calls": geocoder.external_calls,
            "candidate_stations_in_corridor": len(cands),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000),
        },
    }
    cache.set(key, payload, cfg["CACHE_TTL_SECONDS"])
    return payload
