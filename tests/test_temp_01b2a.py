"""Read-only ordinary causal cut selection, before productive B2B slicing."""

from copy import deepcopy
import math
import pickle

import pytest

from retorno.config.balance import Balance
from retorno.core.engine import Engine
from retorno.core.nav_boundaries import TemporalLimit
from retorno.core.nav_coordinator import (TemporalResolutionError,
                                          select_duration_boundary)
from retorno.core.nav_electricity import (capture_power_snapshot, power_limits,
                                          resolve_electrical_limit)
from retorno.model.drones import DroneStatus
from retorno.model.jobs import JobStatus, RiskProfile
from retorno.model.world import SpaceNode
from tests.temporal_ordinary_probe import base_state, job


def kinds(selection):
    return [cause.limit.kind for cause in selection.causes]


def prepared(state):
    engine = Engine()
    interval, events = engine._begin_job_interval(state)
    assert events == []
    return engine, interval


def arriving(state, seconds):
    state.ship.in_transit = True
    state.ship.last_travel_is_local = True
    state.ship.arrival_t = state.clock.t + seconds


def test_no_relevant_cut_keeps_requested_horizon():
    state = base_state()
    engine, interval = prepared(state)
    selection = engine._select_ordinary_boundary(state, 10.0, interval)
    assert selection.advance_galactic_s == 10.0
    assert kinds(selection) == ["requested_horizon"]
    assert not selection.requires_reevaluation


@pytest.mark.parametrize("eta,expected", [
    (2.0, ["job_completion"]),
    (5.0, ["local_arrival", "job_completion"]),
    (8.0, ["local_arrival"]),
])
def test_job_before_exactly_at_or_after_local_arrival(eta, expected):
    state = base_state()
    arriving(state, 5.0)
    job(state, "J1", eta)
    engine, interval = prepared(state)
    selection = engine._select_ordinary_boundary(state, 10.0, interval)
    assert selection.advance_galactic_s == min(eta, 5.0)
    assert kinds(selection) == expected


def test_concurrent_jobs_preserve_order_and_queued_job_has_no_eta_cut():
    state = base_state()
    job(state, "J1", 2.0, owner="same")
    job(state, "J2", 0.0, status=JobStatus.QUEUED, owner="same")
    job(state, "J3", 2.0, owner="other")
    engine, interval = prepared(state)
    assert interval.job_keys == ("J1", "J3")
    selection = engine._select_ordinary_boundary(state, 10.0, interval)
    assert selection.advance_galactic_s == 2.0
    assert [cause.limit.job_id for cause in selection.causes] == ["J1", "J3"]
    assert state.jobs.jobs["J2"].status == JobStatus.QUEUED


def test_zero_eta_and_confirmation_wait_are_distinct():
    state = base_state()
    job(state, "J1", 0.0)
    waiting = job(state, "J2", 0.0)
    waiting.params["awaiting_auto_move_confirmation"] = True
    engine, interval = prepared(state)
    assert interval.job_keys == ("J1",)
    selection = engine._select_ordinary_boundary(state, 10.0, interval)
    assert selection.advance_galactic_s == 0.0
    assert [(cause.limit.kind, cause.limit.job_id) for cause in selection.causes] == [
        ("job_completion", "J1")]
    with pytest.raises(TemporalResolutionError, match="repeated zero"):
        engine._select_ordinary_boundary(state, 10.0, interval,
                                         seen_zero_selections=(selection,))


@pytest.mark.parametrize("failure_s,expected", [
    (2.0, ["job_failure"]),
    (4.0, ["job_failure", "job_completion"]),
    (8.0, ["job_completion"]),
])
def test_emergency_failure_order_and_exact_tie(failure_s, expected):
    state = base_state()
    work = job(state, "J1", 4.0)
    work.params["emergency"] = True
    work.risk = RiskProfile(p_fail_per_s=.03)
    engine = Engine()
    work.emergency_hazard_threshold = engine._emergency_hazard_rate(work) * failure_s
    interval, _ = engine._begin_job_interval(state)
    selection = engine._select_ordinary_boundary(state, 10.0, interval)
    assert selection.advance_galactic_s == min(failure_s, 4.0)
    assert kinds(selection) == expected


def test_electrical_limit_uses_proper_duration_and_resolved_zero_marker():
    state = base_state()
    state.ship.systems["power_core"].p_nom_kw = 36.0
    state.ship.power.e_batt_kwh = 60.0
    engine, interval = prepared(state)
    selection = engine._select_ordinary_boundary(state, 2000.0, interval)
    assert selection.advance_galactic_s == pytest.approx(1000.0)
    assert kinds(selection) == ["soc_50_percent"]

    state.ship.power.e_batt_kwh = 50.0
    snapshot = capture_power_snapshot(
        state, engine._compute_p_gen(state), engine._compute_load_kw(state))
    zero = next(limit for limit in power_limits(snapshot)
                if limit.kind == "soc_50_percent" and limit.time_s == 0)
    immediate = engine._select_ordinary_boundary(state, 10.0, interval)
    assert "soc_50_percent" in kinds(immediate)
    resolved = frozenset({resolve_electrical_limit(snapshot, zero)})
    after = engine._select_ordinary_boundary(
        state, 10.0, interval, resolved_electrical=resolved)
    assert "soc_50_percent" not in kinds(after)


def test_deployed_drone_return_reserve_is_a_deterministic_cut():
    state = base_state(keep_drone=True)
    drone = state.ship.drones["D1"]
    drone.status = DroneStatus.DEPLOYED
    drone.autorecall_enabled = True
    engine, interval = prepared(state)
    rate = Balance.DRONE_BATTERY_IDLE_DRAIN_DEPLOYED_PER_S
    drone.battery = engine._drone_return_reserve(state, drone) + 1e-12 + 3 * rate
    selection = engine._select_ordinary_boundary(state, 10.0, interval)
    assert selection.advance_galactic_s == pytest.approx(3.0)
    assert kinds(selection) == ["drone_return_reserve:D1"]


def test_advanced_clock_preserves_nearby_positive_job_cuts():
    state = base_state()
    state.clock.t = 1e9
    state.clock.ship_elapsed_s = 1e9
    u = math.ulp(state.clock.t)
    job(state, "J1", 4 * u)
    job(state, "J2", 5 * u)
    arriving(state, 6 * u)
    engine, interval = prepared(state)
    first = engine._select_ordinary_boundary(state, 10 * u, interval)
    assert first.advance_galactic_s == 4 * u
    assert [cause.limit.job_id for cause in first.causes] == ["J1"]
    state.jobs.jobs["J1"].eta_s = 7 * u
    second = engine._select_ordinary_boundary(state, 10 * u, interval)
    assert second.advance_galactic_s == 5 * u
    assert [cause.limit.job_id for cause in second.causes] == ["J2"]


def test_proper_limit_conversion_preserves_distinct_local_cuts():
    u = math.ulp(1e9)
    selection = select_duration_boundary(
        1e9, 100.0, 10 * u,
        (TemporalLimit("electrical", "proper", 2 * u),
         TemporalLimit("later", "galactic", 5 * u)),
        proper_per_galactic_s=.5)
    assert selection.advance_galactic_s == 4 * u
    assert kinds(selection) == ["electrical"]
    assert selection.at_galactic_s == 1e9 + 4 * u


def test_unrepresentable_positive_frontier_blocks_without_rounding_to_zero():
    state = base_state()
    state.clock.t = 1e9
    u = math.ulp(state.clock.t)
    job(state, "J1", u / 4)
    engine, interval = prepared(state)
    with pytest.raises(TemporalResolutionError, match="positive ordinary cut"):
        engine._select_ordinary_boundary(state, 10 * u, interval)


def test_forecast_is_pure_and_does_not_expose_hidden_world_data():
    state = base_state()
    job(state, "J1", 2.0, draw=3.0)
    engine, interval = prepared(state)
    before = pickle.dumps(state)
    first = engine._select_ordinary_boundary(state, 10.0, interval)
    assert pickle.dumps(state) == before
    assert state.meta.rng_counter == 0
    hidden = deepcopy(state)
    hidden.world.space.nodes["SECRET"] = SpaceNode(
        "SECRET", "SECRET", "station", x_ly=1.0, y_ly=2.0, z_ly=3.0)
    hidden_engine, hidden_interval = prepared(hidden)
    second = hidden_engine._select_ordinary_boundary(hidden, 10.0, hidden_interval)
    assert second == first
    assert "SECRET" not in repr(second)
