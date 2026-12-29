"""Resolve a user supplied location to (lat, lng) inside the USA.

Resolution order (cheapest first, so the external geocoder is rarely hit):
  1. "lat,lng"            -> parsed locally
  2. 5-digit ZIP          -> offline ZIP table
  3. "City, ST" / "City, State Name" -> offline city table
  4. anything else (street address, landmark...) -> Nominatim (OpenStreetMap), US only
"""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass

import requests
import zipcodes
from django.conf import settings


class GeocodingError(Exception):
    """The location could not be resolved or is not in the USA."""


class UpstreamError(Exception):
    """An external provider (geocoder/router) failed."""


@dataclass(frozen=True)
class Location:
    query: str
    label: str
    lat: float
    lng: float
    source: str  # coordinates | zip | city | nominatim

    def as_dict(self) -> dict:
        return {
            "query": self.query,
            "label": self.label,
            "lat": round(self.lat, 6),
            "lng": round(self.lng, 6),
            "resolved_by": self.source,
        }


STATE_NAMES = {
    "ALABAMA": "AL", "ALASKA": "AK", "ARIZONA": "AZ", "ARKANSAS": "AR", "CALIFORNIA": "CA",
    "COLORADO": "CO", "CONNECTICUT": "CT", "DELAWARE": "DE", "DISTRICT OF COLUMBIA": "DC",
    "FLORIDA": "FL", "GEORGIA": "GA", "HAWAII": "HI", "IDAHO": "ID", "ILLINOIS": "IL",
    "INDIANA": "IN", "IOWA": "IA", "KANSAS": "KS", "KENTUCKY": "KY", "LOUISIANA": "LA",
    "MAINE": "ME", "MARYLAND": "MD", "MASSACHUSETTS": "MA", "MICHIGAN": "MI", "MINNESOTA": "MN",
    "MISSISSIPPI": "MS", "MISSOURI": "MO", "MONTANA": "MT", "NEBRASKA": "NE", "NEVADA": "NV",
    "NEW HAMPSHIRE": "NH", "NEW JERSEY": "NJ", "NEW MEXICO": "NM", "NEW YORK": "NY",
    "NORTH CAROLINA": "NC", "NORTH DAKOTA": "ND", "OHIO": "OH", "OKLAHOMA": "OK", "OREGON": "OR",
    "PENNSYLVANIA": "PA", "RHODE ISLAND": "RI", "SOUTH CAROLINA": "SC", "SOUTH DAKOTA": "SD",
    "TENNESSEE": "TN", "TEXAS": "TX", "UTAH": "UT", "VERMONT": "VT", "VIRGINIA": "VA",
    "WASHINGTON": "WA", "WEST VIRGINIA": "WV", "WISCONSIN": "WI", "WYOMING": "WY",
}
STATE_CODES = set(STATE_NAMES.values())

# Rough bounding boxes (lat_min, lat_max, lon_min, lon_max): CONUS, Alaska, Hawaii.
USA_BOXES = [
    (24.3, 49.5, -125.2, -66.8),
    (51.0, 71.6, -170.0, -129.9),
    (18.7, 22.4, -160.4, -154.6),
]

_COORD_RE = re.compile(r"^\s*(-?\d{1,3}(?:\.\d+)?)\s*[,;\s]\s*(-?\d{1,3}(?:\.\d+)?)\s*$")
_ZIP_RE = re.compile(r"^\s*(\d{5})(?:-\d{4})?\s*$")
_COUNTRY_SUFFIX_RE = re.compile(r"[,\s]+(?:USA|US|United States(?: of America)?)\s*$", re.I)

_PREFIX_CANON = {"ST": "SAINT", "MT": "MOUNT", "FT": "FORT"}


def normalize_city(name: str) -> str:
    """Canonical key: 'St. Louis' == 'Saint Louis', 'De Forest' == 'DeForest'."""
    tokens = re.sub(r"[^A-Za-z0-9 ]", " ", name.upper()).split()
    if tokens and tokens[0] in _PREFIX_CANON:
        tokens[0] = _PREFIX_CANON[tokens[0]]
    return "".join(tokens)


def in_usa(lat: float, lng: float) -> bool:
    return any(a <= lat <= b and c <= lng <= d for a, b, c, d in USA_BOXES)


_city_index: dict[tuple[str, str], tuple[float, float, str]] | None = None
_index_lock = threading.Lock()


def city_index() -> dict[tuple[str, str], tuple[float, float, str]]:
    """(normalised city, state) -> (lat, lng, display name); mean of the city's ZIP centroids."""
    global _city_index
    if _city_index is None:
        with _index_lock:
            if _city_index is None:
                acc: dict[tuple[str, str], list] = {}
                for z in zipcodes.list_all():
                    if not z.get("lat") or z.get("zip_code_type") == "MILITARY":
                        continue
                    acc.setdefault((normalize_city(z["city"]), z["state"]), []).append(
                        (float(z["lat"]), float(z["long"]), z["city"].title())
                    )
                _city_index = {
                    k: (sum(p[0] for p in v) / len(v), sum(p[1] for p in v) / len(v), v[0][2])
                    for k, v in acc.items()
                }
    return _city_index


def lookup_city(city: str, state: str) -> tuple[float, float, str] | None:
    return city_index().get((normalize_city(city), state.upper()))


def _state_code(text: str) -> str | None:
    t = re.sub(r"\s+", " ", text.replace(".", "").strip().upper())
    if t in STATE_CODES:
        return t
    return STATE_NAMES.get(t)


def _city_state_splits(query: str):
    """Yield plausible (city, STATE) readings of 'City, ST', 'City ST', 'City, State Name'."""
    text = _COUNTRY_SUFFIX_RE.sub("", query).strip()
    if "," in text:
        city, _, tail = text.rpartition(",")
        if (code := _state_code(tail)) and city.strip():
            yield city.strip(), code
        return
    words = text.split()
    for n in (2, 1):  # "North Carolina" / "NC"
        if len(words) > n and (code := _state_code(" ".join(words[-n:]))):
            yield " ".join(words[:-n]), code


class Geocoder:
    def __init__(self) -> None:
        self.external_calls = 0

    def geocode(self, query: str) -> Location:
        query = (query or "").strip()
        if not query:
            raise GeocodingError("Location is empty.")

        if m := _COORD_RE.match(query):
            lat, lng = float(m.group(1)), float(m.group(2))
            if not in_usa(lat, lng):
                raise GeocodingError(f"Coordinates ({lat}, {lng}) are outside the USA.")
            return Location(query, f"{lat:.5f}, {lng:.5f}", lat, lng, "coordinates")

        if m := _ZIP_RE.match(query):
            matches = zipcodes.matching(m.group(1))
            if not matches or not matches[0].get("lat"):
                raise GeocodingError(f"Unknown ZIP code '{m.group(1)}'.")
            z = matches[0]
            return Location(query, f"{z['city'].title()}, {z['state']} {z['zip_code']}",
                            float(z["lat"]), float(z["long"]), "zip")

        for city, state in _city_state_splits(query):
            hit = lookup_city(city, state)
            if hit:
                return Location(query, f"{hit[2]}, {state}", hit[0], hit[1], "city")

        return self._nominatim(query)

    def _nominatim(self, query: str) -> Location:
        cfg = settings.FUELROUTE
        self.external_calls += 1
        try:
            resp = requests.get(
                cfg["NOMINATIM_URL"],
                params={"q": query, "format": "jsonv2", "countrycodes": "us", "limit": 1},
                headers={"User-Agent": cfg["HTTP_USER_AGENT"]},
                timeout=cfg["HTTP_TIMEOUT_SECONDS"],
            )
            resp.raise_for_status()
            results = resp.json()
        except (requests.RequestException, ValueError) as exc:
            raise UpstreamError(f"Geocoding service failed for '{query}': {exc}") from exc
        if not results:
            raise GeocodingError(f"Could not find '{query}' in the USA.")
        top = results[0]
        lat, lng = float(top["lat"]), float(top["lon"])
        if not in_usa(lat, lng):
            raise GeocodingError(f"'{query}' resolved outside the USA.")
        return Location(query, top.get("display_name", query), lat, lng, "nominatim")
