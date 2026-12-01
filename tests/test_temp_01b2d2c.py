"""Selected ordinary causal wear and hull frontiers."""

from copy import deepcopy
import math
from types import SimpleNamespace

import pytest

from retorno.core.engine import Engine
from retorno.core.nav_electricity import capture_power_snapshot, integrate_quality
from retorno.core.nav_radiation import integrate_segment_radiation, integrated_system_wear
from retorno.model.events import EventType
from retorno.model.jobs import Job, JobStatus, JobType, RiskProfile, TargetRef
from retorno.model.systems import SystemState
from tests.temporal_ordinary_probe import base_state, job
from tests.test_temp_01b2b import local_arrival


def advance(state, seconds):
    return Engine()._advance_ordinary_causal_interval(state, seconds)


def set_health(state, key, health, decay):
    system = state.ship.systems[key]
    system.health = health
    system.base_decay_per_s = decay
    Engine()._apply_health_state(system, state, [], cause="degradation")
    return system


def predicted_wear(state, key, seconds):
    engine = Engine()
    profile, segment = engine._ordinary_causal_radiation_geometry(
        state, state.clock.t, seconds)
    exposure = integrate_segment_radiation(
        profile, segment, 0, seconds, state.ship.hull_integrity,
        in_transit=state.ship.in_transit, hibernating=state.ship.is_hibernating)
    snapshot = capture_power_snapshot(
        state, engine._compute_p_gen(state), engine._compute_load_kw(state))
    return integrated_system_wear(
        state.ship.systems[key], exposure,
        integrate_quality(snapshot, exposure.proper_s).quality_proper_s,
        in_transit=state.ship.in_transit, op_mode=state.ship.op_mode)


@pytest.mark.parametrize("threshold,expected", [
    (0.85, SystemState.LIMITED),
    (0.60, SystemState.DAMAGED),
    (0.35, SystemState.CRITICAL),
    (0.0, SystemState.OFFLINE),
])
def test_selected_health_bands_and_strict_equality(threshold, expected):
    state = base_state()
    set_health(state, "sensors", threshold + 0.01, 0.01)
    result = advance(state, 2)
    assert result.blocked_reason is None
    assert state.ship.systems["sensors"].state == expected
    assert any(event.type == EventType.SYSTEM_STATE_CHANGED
               and event.source.id == "sensors" for event in result.events)

    if threshold > 0:
        exact = base_state()
        at = set_health(exact, "sensors", threshold, 0.01)
        assert at.state != expected
        second = advance(exact, 1)
        assert second.blocked_reason is None
        assert exact.ship.systems["sensors"].state == expected
    else:
        exact = base_state()
        at = set_health(exact, "sensors", 0.0, 0.01)
        assert at.state == SystemState.OFFLINE
        assert advance(exact, 1).blocked_reason is None
        assert exact.ship.systems["sensors"].state == SystemState.OFFLINE


def test_power_core_wear_rebuilds_generation_and_energy():
    large = base_state()
    large.ship.power.p_gen_base_kw = 10
    large.ship.systems["comms"].p_nom_kw = 5
    set_health(large, "power_core", 0.86, 0.01)
    split = deepcopy(large)
    assert advance(large, 4).blocked_reason is None
    for seconds in (0.5, 0.5, 3):
        assert advance(split, seconds).blocked_reason is None
    assert large.ship.systems["power_core"].state == SystemState.LIMITED
    assert large.ship.power.p_gen_kw < 10
    assert large.ship.power.e_batt_kwh == pytest.approx(split.ship.power.e_batt_kwh)
    assert large.ship.systems["power_core"].health == pytest.approx(
        split.ship.systems["power_core"].health)


def test_distribution_wear_sheds_noncritical_service_at_frontier():
    state = base_state()
    state.ship.systems["comms"].p_nom_kw = 5
    set_health(state, "energy_distribution", 0.01, 0.01)
    result = advance(state, 2)
    assert result.blocked_reason is None
    assert state.ship.systems["energy_distribution"].state == SystemState.OFFLINE
    assert state.ship.systems["comms"].forced_offline
    assert state.ship.systems["comms"].auto_offline_reason == "energy_distribution_offline"
    assert result.advanced_s == 2


def test_core_shutdown_stops_due_job_and_later_opportunities():
    state = base_state()
    set_health(state, "core_os", 0.01, 0.01)
    job(state, "J1", 2)
    result = advance(state, 5)
    assert result.blocked_reason == "terminal survival: core_os_offline"
    assert 0 < result.advanced_s < 2
    assert state.ship.systems["core_os"].state == SystemState.OFFLINE
    assert state.jobs.jobs["J1"].status == JobStatus.RUNNING
    assert state.jobs.jobs["J1"].eta_s == pytest.approx(2 - result.advanced_s)
    assert not any(event.type == EventType.JOB_COMPLETED for event in result.events)


@pytest.mark.parametrize("outcome", ["completion", "failure", "both"])
def test_terminal_tie_debits_eta_and_risk_without_job_outcome(outcome):
    state = base_state()
    core = set_health(state, "core_os", 0.02, 0.01)
    core.health = predicted_wear(state, "core_os", 1)
    work = job(state, "J1", 2 if outcome == "failure" else 1)
    if outcome != "completion":
        work.params["emergency"] = True
        work.risk = RiskProfile(p_fail_per_s=.03)
        work.emergency_hazard_threshold = Engine()._emergency_hazard_rate(work)
    result = advance(state, 3)
    committed = state.jobs.jobs["J1"]
    assert result.blocked_reason == "terminal survival: core_os_offline"
    assert result.advanced_s == 1
    assert committed.eta_s == (1 if outcome == "failure" else 0)
    assert committed.emergency_hazard_accumulated == pytest.approx(
        0 if outcome == "completion" else committed.emergency_hazard_threshold)
    assert committed.status == JobStatus.RUNNING
    assert not any(event.type in {EventType.JOB_COMPLETED, EventType.JOB_FAILED}
                   for event in result.events)


def test_nonterminal_wear_cut_debits_job_once():
    state = base_state()
    set_health(state, "sensors", 0.86, 0.01)
    work = job(state, "J1", 5)
    work.params["emergency"] = True
    work.risk = RiskProfile(p_fail_per_s=.03)
    work.emergency_hazard_threshold = Engine()._emergency_hazard_rate(work) * 10
    result = advance(state, 2)
    assert result.blocked_reason is None
    assert state.jobs.jobs["J1"].eta_s == pytest.approx(3)
    assert state.jobs.jobs["J1"].emergency_hazard_accumulated == pytest.approx(
        Engine()._emergency_hazard_rate(state.jobs.jobs["J1"]) * 2)


@pytest.mark.parametrize("threshold,expected", [
    (0.85, SystemState.LIMITED),
    (0.60, SystemState.DAMAGED),
    (0.35, SystemState.CRITICAL),
])
def test_advanced_clocks_select_strict_health_change_directly(threshold, expected):
    state = base_state()
    state.clock.t = 1e9
    state.clock.ship_elapsed_s = 1e9
    state.world.lore_placements.next_non_forced_eval_t = 1e9 + 100
    set_health(state, "sensors", threshold + 0.01, 0.01)
    result = advance(state, 2)
    assert result.blocked_reason is None
    assert result.advanced_s == 2
    assert state.ship.systems["sensors"].state == expected
    assert any(event.source.id == "sensors"
               and event.data.get("health", threshold) < threshold
               for event in result.events)


def test_exact_strict_health_at_advanced_clock_settles_instantly():
    state = base_state()
    state.clock.t = 1e9
    state.clock.ship_elapsed_s = 1e9
    state.world.lore_placements.next_non_forced_eval_t = 1e9 + 100
    set_health(state, "sensors", 0.85, 0.01)
    result = advance(state, 2)
    assert result.blocked_reason is None
    assert result.advanced_s == 2
    assert state.ship.systems["sensors"].state == SystemState.LIMITED
    assert state.ship.systems["sensors"].health < 0.85
    assert state.clock.t == state.clock.ship_elapsed_s == 1e9 + 2
    assert sum(event.type == EventType.SYSTEM_STATE_CHANGED
               and event.source.id == "sensors" for event in result.events) == 1


def test_wear_interrupts_boot_before_its_later_completion():
    state = base_state()
    set_health(state, "sensors", 0.02, 0.01)
    work = Job("BOOT", JobType.BOOT_SERVICE, JobStatus.RUNNING, 2,
               target=TargetRef("service", "sensord"),
               params={"system_id": "sensors"})
    state.jobs.jobs["BOOT"] = work
    state.jobs.active_job_ids.append("BOOT")
    result = advance(state, 2)
    assert result.blocked_reason is None
    assert state.jobs.jobs["BOOT"].status == JobStatus.FAILED
    assert any(event.type == EventType.JOB_FAILED and event.t < 2
               for event in result.events)
    assert not any(event.type == EventType.JOB_COMPLETED
                   for event in result.events)


def test_work_finishes_before_later_wear_frontier():
    state = base_state()
    set_health(state, "sensors", 0.02, 0.01)
    job(state, "J1", 0.5)
    result = advance(state, 2)
    assert result.blocked_reason is None
    assert state.jobs.jobs["J1"].status == JobStatus.COMPLETED
    assert next(event.t for event in result.events
                if event.type == EventType.JOB_COMPLETED) == 0


def test_comms_wear_rechecks_known_radio_admission(monkeypatch):
    import retorno.core.engine as engine_module

    state = base_state()
    set_health(state, "comms", 0.02, 0.01)
    state.world.radio_opportunities["R"] = SimpleNamespace(
        status="pending", emitter=object(), emission=object())
    observed = []

    def reason(candidate, opportunity=None):
        value = ("receiver_offline" if candidate.ship.systems["comms"].state
                 == SystemState.OFFLINE else "weak_signal")
        observed.append((candidate.clock.t, value))
        return value

    monkeypatch.setattr(engine_module, "radio_block_reason", reason)
    monkeypatch.setattr(engine_module, "retry_radio_opportunities", lambda candidate: [])
    result = advance(state, 2)
    assert result.blocked_reason is None
    assert any(0 < at < 2 and value == "receiver_offline"
               for at, value in observed)


def test_life_support_wear_starts_grace_only_at_offline_frontier():
    state = base_state()
    set_health(state, "life_support", 0.01, 0.01)
    result = advance(state, 3)
    assert result.blocked_reason is None
    assert state.ship.systems["life_support"].state == SystemState.OFFLINE
    assert 0 < state.ship.life_support_offline_s < 3
    assert any(event.data.get("message_key") == "life_support_offline_grace_started"
               for event in result.events)


def test_hull_floor_is_selected_without_new_terminal_consequence():
    state = base_state()
    state.ship.hull_integrity = 1e-11
    result = advance(state, 3)
    assert result.blocked_reason is None
    assert result.advanced_s == 3
    assert state.ship.hull_integrity == 0
    assert not state.os.terminal_lock


def test_health_and_soc_at_same_frontier_and_one_ulp_apart():
    state = base_state()
    state.ship.power.e_batt_kwh = 10 + 5 * 2 / 3600
    state.ship.systems["comms"].p_nom_kw = 5
    state.ship.systems["comms"].priority = 100
    core = set_health(state, "power_core", 0.86, 0.005)
    core.health = 0.85 + predicted_wear(state, "power_core", 2)
    split = deepcopy(state)
    large = advance(state, 3)
    assert large.blocked_reason is None
    for seconds in (math.nextafter(2.0, 0.0), 3 - math.nextafter(2.0, 0.0)):
        assert advance(split, seconds).blocked_reason is None
    assert state.ship.systems["power_core"].state == split.ship.systems["power_core"].state
    assert state.ship.power.e_batt_kwh == pytest.approx(split.ship.power.e_batt_kwh)


def test_local_transit_uses_proper_wear_and_preserves_g_cut():
    state = base_state()
    state.ship.in_transit = True
    state.ship.last_travel_is_local = False
    state.ship.transit_speed_ly_per_year = 0.8
    state.ship.transit_from = state.ship.current_node_id
    state.ship.transit_to = state.ship.current_node_id
    state.ship.transit_start_t = 0
    state.ship.arrival_t = 100
    set_health(state, "sensors", 0.86, 0.01)
    result = advance(state, 4)
    assert result.blocked_reason is None
    assert state.clock.t == 4
    assert state.clock.ship_elapsed_s == pytest.approx(2.4)
    assert state.ship.systems["sensors"].state == SystemState.LIMITED


def test_radiological_frontier_precedes_legacy_arrival():
    state = base_state()
    local_arrival(state, 10)
    state.world.space.nodes[state.ship.transit_from].radiation_rad_per_s = 0
    state.world.space.nodes[state.ship.transit_to].radiation_rad_per_s = 0.01
    leg = Engine()._advance_ordinary_causal_candidate(state, 10)
    assert 0 < leg.selection.advance_galactic_s < 10
    assert any(cause.limit.kind == "ambient_elevated"
               for cause in leg.selection.causes)
    assert state.ship.in_transit


def test_local_galactic_proper_conversion_at_electrical_and_wear_tie():
    state = base_state()
    state.ship.in_transit = True
    state.ship.last_travel_is_local = False
    state.ship.transit_speed_ly_per_year = 0.8
    state.ship.transit_from = state.ship.current_node_id
    state.ship.transit_to = state.ship.current_node_id
    state.ship.transit_start_t = 0
    state.ship.arrival_t = 100
    state.ship.systems["comms"].p_nom_kw = 5
    state.ship.systems["comms"].priority = 100
    state.ship.power.e_batt_kwh = 10 + 5 * 1.2 / 3600
    core = set_health(state, "power_core", 0.86, 0.005)
    core.health = 0.85 + predicted_wear(state, "power_core", 2)
    split = deepcopy(state)
    assert advance(state, 3).blocked_reason is None
    assert advance(split, 2).blocked_reason is None
    assert advance(split, 1).blocked_reason is None
    assert state.clock.ship_elapsed_s == pytest.approx(1.8)
    assert state.ship.systems["power_core"].health == pytest.approx(
        split.ship.systems["power_core"].health)
    assert state.ship.power.e_batt_kwh == pytest.approx(split.ship.power.e_batt_kwh)


def test_unselected_injected_health_transition_rolls_back_current_leg(monkeypatch):
    state = base_state()
    job(state, "J1", 2)
    engine = Engine()
    original = engine._apply_health_state

    def unexpected(system, candidate, events, cause):
        original(system, candidate, events, cause)
        if (cause == "degradation" and system.system_id == "sensors"
                and candidate.clock.t > 2):
            system.state = SystemState.OFFLINE

    monkeypatch.setattr(engine, "_apply_health_state", unexpected)
    result = engine._advance_ordinary_causal_interval(state, 5)
    assert result.advanced_s == 2
    assert result.blocked_reason == (
        "OrdinaryCausalBlocked: system operating state changed inside an ordinary leg")
    assert state.clock.t == 2
    assert state.jobs.jobs["J1"].status == JobStatus.COMPLETED


def test_rejected_candidate_rolls_back_eta_and_emergency_exposure(monkeypatch):
    state = base_state()
    local_arrival(state, 1)
    state.world.space.nodes[state.ship.transit_to].radiation_rad_per_s = (
        state.world.space.nodes[state.ship.transit_from].radiation_rad_per_s)
    work = job(state, "J1", 2)
    work.params["emergency"] = True
    work.risk = RiskProfile(p_fail_per_s=.03)
    work.emergency_hazard_threshold = Engine()._emergency_hazard_rate(work) * 4
    engine = Engine()
    monkeypatch.setattr(engine, "_resolve_ordinary_arrival",
                        lambda candidate, events: False)
    result = engine._advance_ordinary_causal_interval(state, 1)
    assert result.advanced_s == 0
    assert result.blocked_reason == (
        "OrdinaryCausalBlocked: selected ordinary arrival did not resolve")
    assert state.jobs.jobs["J1"].eta_s == 2
    assert state.jobs.jobs["J1"].emergency_hazard_accumulated == 0
    assert state.clock.t == 0
