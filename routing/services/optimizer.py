"""Cost-optimal refuelling plan along a fixed route.

Problem
-------
A vehicle with a tank of `range_miles / mpg` gallons drives a route of
`total_miles`. Candidate stations sit at known route positions with a price per
gallon and an off-route detour (round trip miles). The tank starts FULL (that
initial fuel is a sunk cost, valued separately by the caller). Choose where to
stop and how much to buy so the vehicle reaches the destination at minimum cost.

Method
------
Exact dynamic programme over (station, fuel level) with fuel discretised to
`resolution` miles of range (default 0.1 mi = 0.01 gal at 10 mpg).

  * driving between stations shifts the fuel axis,
  * stopping at a station burns the detour fuel, then buying is a running
    minimum over fuel levels (computed with numpy `minimum.accumulate`, O(K)),
  * decisions are stored so the plan can be reconstructed.

This is optimal for arbitrary prices *and* detours (a greedy "next cheaper
station" rule is not once detours cost fuel), and runs in O(stations x levels).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


class NoFeasiblePlan(Exception):
    """The destination cannot be reached with the vehicle's range from the available stations."""

    def __init__(self, message: str, *, after_mile: float | None = None):
        super().__init__(message)
        self.after_mile = after_mile


@dataclass(frozen=True)
class Candidate:
    key: int
    route_mile: float
    price: float          # USD / gallon
    detour_miles: float   # extra miles driven to visit it (round trip)


@dataclass
class PlannedStop:
    candidate: Candidate
    gallons: float
    cost: float
    fuel_on_arrival: float  # gallons in tank when pulling up to the pump
    fuel_after: float       # gallons in tank when rejoining the route


@dataclass
class Plan:
    stops: list[PlannedStop] = field(default_factory=list)
    purchase_cost: float = 0.0
    purchased_gallons: float = 0.0
    consumed_gallons: float = 0.0     # (route + detours) / mpg
    leftover_gallons: float = 0.0     # fuel still in tank at the destination


def plan_fuel_stops(
    candidates: list[Candidate],
    total_miles: float,
    *,
    range_miles: float = 500.0,
    mpg: float = 10.0,
    stop_penalty: float = 0.01,
    resolution: float = 0.1,
) -> Plan:
    unit_gal = resolution / mpg
    K = int(round(range_miles / resolution))            # tank capacity in units
    to_units = lambda miles: int(round(miles / resolution))  # noqa: E731
    D = to_units(total_miles)

    cands = sorted(candidates, key=lambda c: (c.route_mile, c.price))
    inf = np.inf
    idx = np.arange(K + 1)

    A = np.full(K + 1, inf)
    A[K] = 0.0                      # full tank at the origin, cost 0 (sunk)
    cur = 0
    deltas: list[int] = []
    stopped: list[np.ndarray] = []
    from_m: list[np.ndarray] = []
    det_units: list[int] = []

    def advance(arr: np.ndarray, delta: int, at_mile: float) -> np.ndarray:
        if delta > K:
            raise NoFeasiblePlan(
                f"No fuel station is reachable within {range_miles:.0f} miles after mile {at_mile:.0f}.",
                after_mile=at_mile,
            )
        if delta == 0:
            return arr
        out = np.full_like(arr, inf)
        out[: K + 1 - delta] = arr[delta:]
        if not np.isfinite(out).any():
            raise NoFeasiblePlan(
                f"No fuel station is reachable within {range_miles:.0f} miles after mile {at_mile:.0f}.",
                after_mile=at_mile,
            )
        return out

    prev_mile = 0.0
    for c in cands:
        pos = min(max(to_units(c.route_mile), cur), D)
        delta = pos - cur
        A = advance(A, delta, prev_mile)
        d = to_units(c.detour_miles)
        deltas.append(delta)
        det_units.append(d)
        cur = pos
        prev_mile = c.route_mile

        unit_price = c.price * unit_gal
        if d > K:
            stopped.append(np.zeros(K + 1, dtype=bool))
            from_m.append(np.zeros(K + 1, dtype=np.int16))
            continue

        C = np.full(K + 1, inf)
        C[: K + 1 - d] = A[d:]                      # C[m] = cost to be at fuel m after the detour
        vals = C - unit_price * idx
        cm = np.minimum.accumulate(vals)
        arg = np.maximum.accumulate(np.where(vals == cm, idx, 0))
        stop_cost = np.full(K + 1, inf)
        stop_cost[1:] = unit_price * idx[1:] + cm[:-1] + stop_penalty   # must buy >= 1 unit
        best_m = np.zeros(K + 1, dtype=np.int16)
        best_m[1:] = arg[:-1]

        take = stop_cost < A
        A = np.where(take, stop_cost, A)
        stopped.append(take)
        from_m.append(best_m)

    final_delta = D - cur
    A = advance(A, final_delta, prev_mile)
    k_end = int(np.argmin(A))
    if not np.isfinite(A[k_end]):
        raise NoFeasiblePlan("Destination is not reachable with the available stations.")

    # ---- reconstruct -------------------------------------------------------
    k = k_end + final_delta           # fuel index at the last station's "B" level
    stops_rev: list[PlannedStop] = []
    for i in range(len(cands) - 1, -1, -1):
        c = cands[i]
        if stopped[i][k]:
            m = int(from_m[i][k])
            stops_rev.append(
                PlannedStop(
                    candidate=c,
                    gallons=(k - m) * unit_gal,
                    cost=(k - m) * unit_gal * c.price,
                    fuel_on_arrival=m * unit_gal,
                    fuel_after=k * unit_gal,
                )
            )
            k = m + det_units[i]
        k += deltas[i]
    stops = stops_rev[::-1]

    purchased = sum(s.gallons for s in stops)
    consumed = (total_miles + sum(s.candidate.detour_miles for s in stops)) / mpg
    return Plan(
        stops=stops,
        purchase_cost=sum(s.cost for s in stops),
        purchased_gallons=purchased,
        consumed_gallons=consumed,
        leftover_gallons=max(0.0, range_miles / mpg + purchased - consumed),
    )
