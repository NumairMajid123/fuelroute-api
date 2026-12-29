"""Routing via OSRM (free, no API key). One HTTP call per route."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import requests
from django.conf import settings

from . import polyline
from .geo import haversine_miles
from .geocoding import GeocodingError, UpstreamError

METERS_PER_MILE = 1609.344


@dataclass
class Route:
    coords: np.ndarray       # (n, 2) lat, lon
    cum_miles: np.ndarray    # (n,) cumulative miles, scaled so the last value == distance_miles
    distance_miles: float
    duration_hours: float


def fetch_route(start, finish) -> Route:
    """`start`/`finish` are Location objects. Exactly one upstream call."""
    cfg = settings.FUELROUTE
    url = (
        f"{cfg['OSRM_BASE_URL'].rstrip('/')}/route/v1/driving/"
        f"{start.lng:.6f},{start.lat:.6f};{finish.lng:.6f},{finish.lat:.6f}"
    )
    try:
        resp = requests.get(
            url,
            params={"overview": "full", "geometries": "polyline6", "steps": "false", "alternatives": "false"},
            headers={"User-Agent": cfg["HTTP_USER_AGENT"]},
            timeout=cfg["HTTP_TIMEOUT_SECONDS"],
        )
        payload = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise UpstreamError(f"Routing service request failed: {exc}") from exc

    code = payload.get("code")
    if code in {"NoRoute", "NoSegment"}:
        raise GeocodingError("No drivable route exists between those two locations.")
    if resp.status_code != 200 or code != "Ok" or not payload.get("routes"):
        raise UpstreamError(f"Routing service error: {payload.get('message') or code or resp.status_code}")

    best = payload["routes"][0]
    coords = np.asarray(polyline.decode(best["geometry"], 6), dtype=float)
    if len(coords) < 2:
        raise UpstreamError("Routing service returned an empty geometry.")

    seg = haversine_miles(coords[:-1, 0], coords[:-1, 1], coords[1:, 0], coords[1:, 1])
    cum = np.concatenate(([0.0], np.cumsum(seg)))
    distance_miles = float(best["distance"]) / METERS_PER_MILE
    if cum[-1] > 0:
        cum *= distance_miles / cum[-1]  # trust the router's road distance
    return Route(coords, cum, distance_miles, float(best.get("duration", 0.0)) / 3600.0)


def resample(route: Route, spacing_miles: float) -> tuple[np.ndarray, np.ndarray]:
    """Pick vertices roughly `spacing_miles` apart (always keeps first and last)."""
    targets = np.arange(0.0, route.distance_miles, spacing_miles)
    idx = np.unique(np.concatenate((np.searchsorted(route.cum_miles, targets), [len(route.cum_miles) - 1])))
    idx = np.clip(idx, 0, len(route.cum_miles) - 1)
    return route.coords[idx], route.cum_miles[idx]
