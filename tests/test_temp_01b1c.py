"""TEMP-01B1C: characterize the historical ordinary outer-call phases."""

from copy import deepcopy
import math

import pytest

import retorno.core.engine as engine_module
import retorno.core.structural_recovery as structural_recovery
from retorno.core.engine import Engine
from retorno.model.events import EventType
from retorno.model.jobs import JobStatus, RiskProfile
from retorno.model.world import SpaceNode
from tests.temporal_ordinary_probe import base_state, job


def _local_arrival(state):
    origin = state.world.space.nodes[state.world.current_node_id]
    target = "TEMP_PROBE_LOCAL"
    state.world.space.nodes[target] = SpaceNode(
        target, target, "station", x_ly=origin.x_ly + 1e-12,
        y_ly=origin.y_ly, z_ly=origin.z_ly)
    state.ship.in_transit = True
    state.ship.transit_from = origin.node_id
    state.ship.transit_to = target
    state.ship.transit_start_t = state.clock.t
    state.ship.arrival_t = state.clock.t + 5.0
    state.ship.last_travel_is_local = True


@pytest.mark.parametrize("arriving", [False, True])
def test_ordinary_extraction_preserves_legacy_result_and_call_counts(monkeypatch, arriving):
    state = base_state()
    work = job(state, "J1", 2.0)
    if arriving:
        _local_arrival(state)
    engine = Engine()
    calls = []

    for name in ("_integrate_power_interval", "_process_jobs", "_apply_degradation",
                 "_update_drone_maintenance", "_apply_critical_system_consequences",
                 "_update_alerts", "_update_alert_timers"):
        original = getattr(engine, name)

        def traced(*args, _name=name, _original=original, **kwargs):
            calls.append(_name)
            return _original(*args, **kwargs)

        monkeypatch.setattr(engine, name, traced)

    for module, name in ((engine_module, "run_lore_scheduler_tick"),
                         (engine_module, "retry_radio_opportunities"),
                         (structural_recovery, "advance_recovery_plans")):
        original = getattr(module, name)

        def traced(*args, _name=name, _original=original, **kwargs):
            calls.append(_name)
            return _original(*args, **kwargs)

        monkeypatch.setattr(module, name, traced)

    before_rng = state.meta.rng_counter
    before_scrap = state.ship.cargo_scrap
    # B2E keeps the historical orchestrator for reference validation.
    events = engine._tick_interval(state, 10.0)
    timeline = [(event.type, event.t, event.data.get("job_key")) for event in events]
    expected = ([(EventType.ARRIVED, 10.0, None)] if arriving else []) + [
        (EventType.JOB_COMPLETED, 10.0, "J1")]
    assert timeline == expected
    assert work.status == JobStatus.COMPLETED and work.eta_s == -8.0
    assert state.clock.t == 10.0
    assert state.ship.power.e_batt_kwh == 50.0
    assert state.ship.manifest_last_sync_t == 10.0
    assert state.ship.cargo_scrap == before_scrap
    assert state.meta.rng_counter == before_rng

    assert calls.count("_integrate_power_interval") == (2 if arriving else 1)
    assert calls.count("_apply_degradation") == (2 if arriving else 1)
    for name in ("_process_jobs", "run_lore_scheduler_tick",
                 "_update_drone_maintenance", "_apply_critical_system_consequences",
                 "_update_alerts", "retry_radio_opportunities",
                 "_update_alert_timers"):
        assert calls.count(name) == 1
    # Arrival recovery invokes this once inside ensure_exploration_recovery;
    # the historical outer-call opportunity invokes it once more.
    assert calls.count("advance_recovery_plans") == (2 if arriving else 1)
    assert calls.index("_process_jobs") < calls.index("run_lore_scheduler_tick")
    assert calls.index("run_lore_scheduler_tick") < calls.index("_update_drone_maintenance")
    assert calls.index("_update_drone_maintenance") < calls.index("_apply_critical_system_consequences")
    outer_recovery = (len(calls) - 1 - calls[::-1].index("advance_recovery_plans"))
    assert calls.index("_apply_critical_system_consequences") < outer_recovery
    assert outer_recovery < calls.index("retry_radio_opportunities")
    assert calls.index("retry_radio_opportunities") < calls.index("_update_alert_timers")
    if arriving:
        assert calls.index("_integrate_power_interval") < calls.index("_process_jobs")
        assert calls.index("_process_jobs") < calls.index(
            "_integrate_power_interval", calls.index("_integrate_power_interval") + 1)
        assert calls.index("run_lore_scheduler_tick") < calls.index("advance_recovery_plans")
        assert calls.index("advance_recovery_plans") < outer_recovery
    else:
        assert calls.index("run_lore_scheduler_tick") < calls.index("_integrate_power_interval")


def test_ordinary_repair_and_emergency_risk_survive_phase_extraction():
    from tests.test_temp_01b1a import ready_state

    state = ready_state()
    state.ship.drones["D1"].integrity = 0.0
    work = job(state, "J1", 5.0)
    work.params["emergency"] = True
    work.risk = RiskProfile(p_fail_per_s=.2)
    rate = -math.log1p(-.2)
    work.emergency_hazard_threshold = rate * 2.0
    baseline = deepcopy(state)

    events = Engine()._tick_interval(state, 3.0)
    assert work.status == JobStatus.FAILED
    assert work.eta_s == pytest.approx(3.0)
    assert work.emergency_hazard_accumulated == pytest.approx(rate * 2)
    assert [event.type for event in events].count(EventType.JOB_FAILED) == 1
    assert state.ship.drones["D1"].integrity == pytest.approx(.15)
    assert state.ship.cargo_scrap == baseline.ship.cargo_scrap - 3
    assert state.meta.rng_counter == baseline.meta.rng_counter
