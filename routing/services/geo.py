"""Small geodesy helpers (miles, numpy-vectorised)."""
from __future__ import annotations

import numpy as np

EARTH_RADIUS_MILES = 3958.7613
MILES_PER_DEG_LAT = 69.0935


def haversine_miles(lat1, lon1, lat2, lon2):
    """Great-circle distance in miles. Accepts scalars or numpy arrays."""
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dphi = p2 - p1
    dlmb = np.radians(np.asarray(lon2) - np.asarray(lon1))
    a = np.sin(dphi / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(a))


def planar_miles(lat1, lon1, lat2, lon2):
    """Fast equirectangular distance in miles, accurate to <0.5% at corridor scale."""
    dlat = (lat2 - lat1) * MILES_PER_DEG_LAT
    dlon = (lon2 - lon1) * np.cos(np.radians((lat1 + lat2) / 2)) * (MILES_PER_DEG_LAT * 1.00175)
    return np.hypot(dlat, dlon)
