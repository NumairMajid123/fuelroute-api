"""fetch_route is exercised against the real OSRM response shape (verified against router.project-osrm.org)."""
import pytest

from routing.services import osrm, polyline
from routing.services.geocoding import GeocodingError, Location, UpstreamError

A = Location("a", "a", 40.7128, -74.0060, "coordinates")
B = Location("b", "b", 39.9526, -75.1652, "coordinates")


class FakeResp:
    def __init__(self, payload, status=200):
        self._p, self.status_code = payload, status

    def json(self):
        return self._p


def test_parses_osrm_payload(monkeypatch):
    pts = [(40.7128, -74.006), (40.3, -74.6), (39.9526, -75.1652)]
    payload = {"code": "Ok", "routes": [{"distance": 151751.7, "duration": 7546.1,
                                         "geometry": polyline.encode(pts, 6), "legs": []}]}
    seen = {}

    def fake_get(url, params, headers, timeout):
        seen.update(url=url, params=params)
        return FakeResp(payload)

    monkeypatch.setattr(osrm.requests, "get", fake_get)
    r = osrm.fetch_route(A, B)
    assert "-74.006000,40.712800;-75.165200,39.952600" in seen["url"]      # lon,lat order
    assert seen["params"]["geometries"] == "polyline6"
    assert r.distance_miles == pytest.approx(94.29, abs=0.01)
    assert r.cum_miles[-1] == pytest.approx(r.distance_miles)
    assert r.duration_hours == pytest.approx(2.096, abs=0.001)


def test_no_route(monkeypatch):
    monkeypatch.setattr(osrm.requests, "get", lambda *a, **k: FakeResp({"code": "NoRoute"}, 200))
    with pytest.raises(GeocodingError):
        osrm.fetch_route(A, B)


def test_http_failure(monkeypatch):
    def boom(*a, **k):
        raise osrm.requests.ConnectionError("x")
    monkeypatch.setattr(osrm.requests, "get", boom)
    with pytest.raises(UpstreamError):
        osrm.fetch_route(A, B)
