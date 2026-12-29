"""The DP optimiser is checked against an independent brute-force solver."""
import functools
import random

import pytest

from routing.services.optimizer import Candidate, NoFeasiblePlan, plan_fuel_stops

MPG, RANGE = 10.0, 100.0  # small tank (10 gal) keeps brute force cheap; all data in 10-mile steps


def brute_force(cands, total_miles, tank_gal=10):
    """Exhaustive integer-gallon search: state = (station index, fuel gallons)."""
    cands = sorted(cands, key=lambda c: c.route_mile)
    n = len(cands)
    pos = [c.route_mile / 10 for c in cands]  # gallons of driving from origin
    det = [c.detour_miles / 10 for c in cands]
    end = total_miles / 10

    @functools.lru_cache(maxsize=None)
    def go(i, fuel):
        # standing on the route at station i's position (before deciding to stop) with `fuel` gallons
        here = pos[i] if i < n else end
        best = float("inf")
        if i >= n:
            return 0.0
        # option 1: skip station i
        nxt = pos[i + 1] if i + 1 < n else end
        need = nxt - here
        if fuel >= need:
            best = go(i + 1, fuel - need) if i + 1 < n else 0.0
        # option 2: stop, burn detour, buy b>=1 gallons
        f2 = fuel - det[i]
        if f2 >= 0:
            for b in range(1, int(tank_gal - f2) + 1):
                f3 = f2 + b
                if f3 >= need:
                    rest = go(i + 1, f3 - need) if i + 1 < n else 0.0
                    best = min(best, b * cands[i].price + rest)
        return best

    if not cands:
        return 0.0 if total_miles <= RANGE else float("inf")
    start_need = pos[0]
    if start_need > tank_gal:
        return float("inf")
    return go(0, tank_gal - start_need)


def make(seed):
    rng = random.Random(seed)
    total = rng.randrange(15, 40) * 10.0
    n = rng.randrange(0, 8)
    cands = [
        Candidate(i, rng.randrange(0, int(total / 10) + 1) * 10.0, round(rng.uniform(2.5, 4.5), 2),
                  rng.choice([0.0, 0.0, 10.0, 20.0]))
        for i in range(n)
    ]
    return cands, total


@pytest.mark.parametrize("seed", range(150))
def test_matches_brute_force(seed):
    cands, total = make(seed)
    expected = brute_force(cands, total)
    if expected == float("inf"):
        with pytest.raises(NoFeasiblePlan):
            plan_fuel_stops(cands, total, range_miles=RANGE, mpg=MPG, stop_penalty=0.0)
        return
    plan = plan_fuel_stops(cands, total, range_miles=RANGE, mpg=MPG, stop_penalty=0.0)
    assert plan.purchase_cost == pytest.approx(expected, abs=1e-6)


def test_plan_is_physically_feasible():
    cands = [Candidate(i, 80.0 * (i + 1), 3.0 + 0.1 * (i % 3), 0.0) for i in range(10)]
    plan = plan_fuel_stops(cands, 900.0, range_miles=500, mpg=10)
    miles = [0.0] + [s.candidate.route_mile for s in plan.stops] + [900.0]
    assert all(b - a <= 500 + 1e-6 for a, b in zip(miles, miles[1:]))
    for s in plan.stops:
        assert 0 <= s.fuel_on_arrival <= s.fuel_after <= 50 + 1e-9
    # energy balance: initial tank + purchases - consumed = leftover
    assert 50 + plan.purchased_gallons - plan.consumed_gallons == pytest.approx(plan.leftover_gallons, abs=0.05)


def test_short_trip_needs_no_stop():
    plan = plan_fuel_stops([Candidate(0, 100.0, 3.0, 0.0)], 300.0)
    assert plan.stops == [] and plan.purchase_cost == 0


def test_buys_only_what_is_needed_at_cheap_station_then_tops_up():
    # cheap station at mile 450, expensive at 200; 1000-mile trip must stop once and fill up at the cheap one
    cands = [Candidate(0, 200.0, 4.50, 0.0), Candidate(1, 450.0, 2.50, 0.0)]
    plan = plan_fuel_stops(cands, 900.0)
    assert [s.candidate.key for s in plan.stops] == [1]
    # 900 mi = 90 gal; 50 initial; so exactly 40 gal bought at $2.50
    assert plan.purchased_gallons == pytest.approx(40.0, abs=0.02)
    assert plan.purchase_cost == pytest.approx(100.0, abs=0.1)


def test_gap_larger_than_range_is_infeasible():
    with pytest.raises(NoFeasiblePlan):
        plan_fuel_stops([Candidate(0, 100.0, 3.0, 0.0)], 900.0)


def test_detour_fuel_is_accounted_for():
    # Station 0 is slightly cheaper but needs a 40-mile round-trip detour (4 gal burned).
    cands = [Candidate(0, 300.0, 3.00, 40.0), Candidate(1, 300.0, 3.02, 0.0)]
    plan = plan_fuel_stops(cands, 700.0)
    assert len(plan.stops) == 1
    assert plan.stops[0].candidate.key == 1
