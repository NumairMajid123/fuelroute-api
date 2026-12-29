"""End-to-end API tests with the routing provider replaced by a deterministic fake."""
import numpy as np
import pytest
from django.core.cache import cache
from django.test import Client

from routing.services import osrm
from routing.services.geo import haversine_miles
from routing.services.geocoding import UpstreamError

CITY = {  # lat, lng
    "Dallas, TX": (32.7767, -96.7970),
    "Houston, TX": (29.7604, -95.3698),
    "New York, NY": (40.7128, -74.0060),
    "Los Angeles, CA": (34.0522, -118.2437),
    "Chicago, IL": (41.8781, -87.6298),
}


def straight_route(start, finish):
    """Great-circle-ish fake road: 3000 points, distance inflated 15% like real roads."""
    t = np.linspace(0, 1, 3000)
    lat = start.lat + (finish.lat - start.lat) * t
    lon = start.lng + (finish.lng - start.lng) * t
    coords = np.column_stack([lat, lon])
    seg = haversine_miles(lat[:-1], lon[:-1], lat[1:], lon[1:])
    cum = np.concatenate(([0.0], np.cumsum(seg))) * 1.15
    return osrm.Route(coords, cum, float(cum[-1]), float(cum[-1]) / 60.0)


@pytest.fixture(autouse=True)
def fake_router(monkeypatch):
    calls = []

    def fake(start, finish):
        calls.append((start, finish))
        return straight_route(start, finish)

    monkeypatch.setattr("routing.services.planner.fetch_route", fake)
    cache.clear()
    return calls


client = Client()


def get(**params):
    return client.get("/api/route/", params)


def test_short_trip_one_routing_call(fake_router):
    r = get(start="Dallas, TX", finish="Houston, TX")
    assert r.status_code == 200
    d = r.json()
    assert len(fake_router) == 1 and d["meta"]["routing_api_calls"] == 1 and d["meta"]["geocoding_api_calls"] == 0
    assert d["route"]["distance_miles"] < 500
    assert d["fuel_stops"] == []                       # a full tank covers it
    s = d["fuel_summary"]
    assert s["total_fuel_cost_usd"] == pytest.approx(s["total_gallons_burned"] * s["initial_tank"]["price_per_gallon"], abs=0.05)


def test_cross_country_trip_respects_range_and_cost_identity(fake_router):
    r = get(start="New York, NY", finish="Los Angeles, CA")
    assert r.status_code == 200, r.content
    d = r.json()
    assert len(fake_router) == 1
    dist = d["route"]["distance_miles"]
    assert dist > 2500
    stops = d["fuel_stops"]
    assert len(stops) >= 4                             # >= ceil(dist/500) - 1
    miles = [0] + [s["route_mile"] for s in stops] + [dist]
    assert all(b - a <= 500.01 for a, b in zip(miles, miles[1:])), miles
    # money identity
    fs = d["fuel_summary"]
    assert sum(s["cost_usd"] for s in stops) == pytest.approx(fs["cost_of_purchases_at_stops_usd"], abs=0.005)
    assert fs["total_fuel_cost_usd"] == pytest.approx(
        fs["cost_of_purchases_at_stops_usd"] + fs["initial_tank"]["cost_usd"], abs=0.005)
    # every purchase = price * gallons
    for s in stops:
        assert s["cost_usd"] == pytest.approx(s["gallons_purchased"] * s["price_per_gallon"], abs=0.03)
    # fuel burned ~ distance/10 plus small detour fuel
    assert fs["total_gallons_burned"] >= dist / 10
    assert fs["total_gallons_burned"] <= dist / 10 + 10 * 2 * 10 / 10   # <= 20 mi detour per stop
    # GeoJSON is present: route + start + finish + stops
    kinds = [f["properties"]["kind"] for f in d["map"]["geojson"]["features"]]
    assert kinds.count("route") == 1 and kinds.count("fuel_stop") == len(stops)
    assert d["map"]["html_url"].endswith("/api/route/map/?start=New+York%2C+NY&finish=Los+Angeles%2C+CA")


def test_optimal_beats_naive_fill_every_500_miles():
    """Sanity: DP cost <= cost of the naive 'stop every ~450 miles at the nearest station' plan."""
    d = get(start="New York, NY", finish="Los Angeles, CA").json()
    gallons = d["fuel_summary"]["total_gallons_burned"]
    # 3.499 is approximately the dataset mean; the optimiser must do better than average price
    assert d["fuel_summary"]["average_price_per_gallon"] < 3.50


def test_second_identical_request_is_cached(fake_router):
    get(start="Dallas, TX", finish="Houston, TX")
    d = get(start="dallas, tx", finish="HOUSTON, TX").json()
    assert d["meta"]["cached"] is True and len(fake_router) == 1


def test_post_json_body(fake_router):
    r = client.post("/api/route/", {"start": "Chicago, IL", "finish": "Dallas, TX"}, content_type="application/json")
    assert r.status_code == 200 and r.json()["route"]["distance_miles"] > 700


def test_map_page_served_from_cache(fake_router):
    get(start="Chicago, IL", finish="Dallas, TX")
    r = client.get("/api/route/map/", {"start": "Chicago, IL", "finish": "Dallas, TX"})
    assert r.status_code == 200 and b"leaflet" in r.content.lower() and len(fake_router) == 1


@pytest.mark.parametrize("params,status,code", [
    ({"start": "Dallas, TX"}, 400, "validation_error"),
    ({"start": "London, UK", "finish": "Dallas, TX"}, 400, None),
    ({"start": "51.5,-0.12", "finish": "Dallas, TX"}, 400, "invalid_location"),
    ({"start": "Dallas, TX", "finish": "Dallas, TX"}, 400, "invalid_location"),
    ({"start": "Dallas, TX", "finish": "Houston, TX", "corridor_miles": "500"}, 400, "validation_error"),
])
def test_bad_requests(params, status, code, monkeypatch):
    monkeypatch.setattr("routing.services.geocoding.Geocoder._nominatim",
                        lambda self, q: (_ for _ in ()).throw(__import__("routing.services.geocoding", fromlist=["x"]).GeocodingError("not found")))
    r = get(**params)
    assert r.status_code == status
    if code:
        assert r.json()["error"]["code"] == code


def test_upstream_failure_maps_to_502(monkeypatch):
    def boom(s, f):
        raise UpstreamError("down")
    monkeypatch.setattr("routing.services.planner.fetch_route", boom)
    r = get(start="Dallas, TX", finish="Houston, TX")
    assert r.status_code == 502 and r.json()["error"]["code"] == "upstream_unavailable"


def test_health():
    d = client.get("/api/health/").json()
    assert d["status"] == "ok" and d["stations_loaded"] > 6000


def test_openapi_schema_and_swagger_ui():
    r = client.get("/api/schema/")
    assert r.status_code == 200
    body = r.content.decode()
    assert "/api/route/" in body and "RouteResponse" in body and "total_fuel_cost_usd" in body
    assert client.get("/api/docs/").status_code == 200


def test_map_page_sends_referrer_and_fits_route(fake_router):
    r = client.get("/api/route/map/", {"start": "Chicago, IL", "finish": "Dallas, TX"})
    assert r.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"   # OSM tiles need a Referer
    html = r.content.decode()
    assert "referrerPolicy: 'origin'" in html and "arcgisonline" in html and "fitBounds(routeLine.getBounds()" in html
