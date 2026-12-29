import pytest

from routing.services import polyline
from routing.services.geocoding import GeocodingError, Geocoder, in_usa, normalize_city


def test_polyline_known_vector_precision5():
    # Example from Google's polyline algorithm documentation
    pts = polyline.decode("_p~iF~ps|U_ulLnnqC_mqNvxq`@", 5)
    assert pts == [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]


def test_polyline_roundtrip_precision6():
    pts = [(32.776664, -96.796988), (29.760427, -95.369803), (-0.000001, 179.999999)]
    assert polyline.decode(polyline.encode(pts, 6), 6) == pytest.approx(pts, abs=1e-6)


@pytest.mark.parametrize("query,expected_label,source", [
    ("Dallas, TX", "Dallas, TX", "city"),
    ("dallas tx", "Dallas, TX", "city"),
    ("Dallas, Texas", "Dallas, TX", "city"),
    ("Chicago,IL", "Chicago, IL", "city"),
    ("New York NY", "New York, NY", "city"),
    ("Dallas, TX, USA", "Dallas, TX", "city"),
    ("Charlotte, North Carolina", "Charlotte, NC", "city"),
    ("St. Louis, MO", "Saint Louis, MO", "city"),
    ("10001", "New York, NY 10001", "zip"),
    ("40.7128, -74.0060", "40.71280, -74.00600", "coordinates"),
])
def test_offline_geocoding_makes_no_external_call(query, expected_label, source):
    g = Geocoder()
    loc = g.geocode(query)
    assert loc.source == source and loc.label == expected_label
    assert g.external_calls == 0
    assert in_usa(loc.lat, loc.lng)


def test_outside_usa_rejected():
    with pytest.raises(GeocodingError):
        Geocoder().geocode("51.5074, -0.1278")  # London


def test_empty_rejected():
    with pytest.raises(GeocodingError):
        Geocoder().geocode("   ")


def test_normalize_city():
    assert normalize_city("De Forest") == normalize_city("DeForest")
    assert normalize_city("Ft. Worth") == normalize_city("Fort Worth")
