"""In-memory station index and route-corridor search."""
from __future__ import annotations

import csv
import threading
from dataclasses import dataclass

import numpy as np
from django.conf import settings

from .geo import MILES_PER_DEG_LAT, planar_miles


@dataclass(frozen=True)
class Station:
    id: str
    name: str
    address: str
    city: str
    state: str
    price: float
    lat: float
    lng: float

    def as_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "address": self.address,
            "city": self.city, "state": self.state,
            "lat": self.lat, "lng": self.lng,
        }


@dataclass(frozen=True)
class Match:
    """A station near the route."""
    station: Station
    route_mile: float      # distance along the route where the station is closest
    off_route_miles: float  # straight-line distance from the route


class StationIndex:
    def __init__(self, stations: list[Station]):
        self.stations = stations
        self.lat = np.array([s.lat for s in stations])
        self.lng = np.array([s.lng for s in stations])

    def __len__(self) -> int:
        return len(self.stations)

    @classmethod
    def from_csv(cls, path) -> "StationIndex":
        with open(path, newline="", encoding="utf-8") as fh:
            stations = [
                Station(r["id"], r["name"], r["address"], r["city"], r["state"],
                        float(r["price"]), float(r["lat"]), float(r["lng"]))
                for r in csv.DictReader(fh)
            ]
        return cls(stations)

    # ------------------------------------------------------------------ search
    def nearest_to(self, lat: float, lng: float) -> tuple[Station, float]:
        d = planar_miles(lat, lng, self.lat, self.lng)
        i = int(np.argmin(d))
        return self.stations[i], float(d[i])

    def near_route(self, coords: np.ndarray, cum_miles: np.ndarray, corridor_miles: float) -> list[Match]:
        """Stations within `corridor_miles` of the polyline, with their position along it.

        `coords`/`cum_miles` should be a ~1 mile resampling of the route. Two passes: a
        cheap coarse filter (every ~10th vertex) discards most of the country, then
        the survivors are matched exactly against every vertex.
        """
        if len(coords) < 2:
            return []
        lat_pad = corridor_miles / MILES_PER_DEG_LAT
        lat_lo, lat_hi = coords[:, 0].min() - lat_pad, coords[:, 0].max() + lat_pad
        cos_min = np.cos(np.radians(min(89.0, max(abs(lat_lo), abs(lat_hi)))))
        lng_pad = corridor_miles / (MILES_PER_DEG_LAT * cos_min)
        lng_lo, lng_hi = coords[:, 1].min() - lng_pad, coords[:, 1].max() + lng_pad
        box = np.flatnonzero(
            (self.lat >= lat_lo) & (self.lat <= lat_hi) & (self.lng >= lng_lo) & (self.lng <= lng_hi)
        )
        if box.size == 0:
            return []

        # Pass 1: coarse vertices (~10 mi apart) with a generous radius.
        step = max(1, int(round(10.0 / max(np.median(np.diff(cum_miles)), 0.1))))
        coarse = coords[::step]
        coarse_radius = corridor_miles + 10.0
        keep = []
        for chunk in np.array_split(box, max(1, box.size // 512 + 1)):
            d = planar_miles(self.lat[chunk, None], self.lng[chunk, None],
                             coarse[None, :, 0], coarse[None, :, 1])
            keep.append(chunk[d.min(axis=1) <= coarse_radius])
        survivors = np.concatenate(keep) if keep else np.array([], dtype=int)
        if survivors.size == 0:
            return []

        # Pass 2: exact nearest vertex.
        matches: list[Match] = []
        for chunk in np.array_split(survivors, max(1, survivors.size // 256 + 1)):
            d = planar_miles(self.lat[chunk, None], self.lng[chunk, None],
                             coords[None, :, 0], coords[None, :, 1])
            j = d.argmin(axis=1)
            dmin = d[np.arange(len(chunk)), j]
            for si, vj, dm in zip(chunk, j, dmin):
                if dm <= corridor_miles:
                    matches.append(Match(self.stations[si], float(cum_miles[vj]), float(dm)))
        matches.sort(key=lambda m: (m.route_mile, m.station.price))
        return matches


_index: StationIndex | None = None
_lock = threading.Lock()


def get_index() -> StationIndex:
    global _index
    if _index is None:
        with _lock:
            if _index is None:
                _index = StationIndex.from_csv(settings.FUELROUTE["STATIONS_CSV"])
    return _index
