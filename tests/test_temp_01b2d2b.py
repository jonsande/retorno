"""Electrical endpoint regulation and preceding ordinary causal wear."""

from copy import deepcopy
import math
from types import SimpleNamespace

import pytest

from retorno.config.balance import Balance
from retorno.core.engine import Engine
from retorno.core.nav_electricity import capture_power_snapshot, integrated_wear, power_limits
from retorno.model.events import EventType, Severity, SourceRef
from retorno.model.jobs import JobStatus
from retorno.model.systems import SystemState
from tests.temporal_ordinary_probe import base_state, job
from tests.test_temp_01b2b import local_arrival


def shedding_state():
    state = base_state()
    power = state.ship.power
    power.quality_offset = 0.0
    power.e_batt_kwh = 15.0
    power.p_discharge_max_kw = 10.0
    comms = state.ship.systems["comms"]
    comms.priority = 100
    comms.p_nom_kw = 4.0
    comms.base_decay_per_s = 0.001
    return state


def advance(state, seconds):
    return Engine()._advance_ordinary_causal_interval(state, seconds)


def threshold_state(*, generation=0.0, offset=-0.010000000000000009):
    state = base_state()
    power = state.ship.power
    power.e_batt_kwh = 20
    power.p_gen_base_kw = generation
    power.p_discharge_max_kw = 10
    power.quality_offset = offset
    comms = state.ship.systems["comms"]
    comms.priority = 100
    comms.p_nom_kw = 5
    comms.base_decay_per_s = 0.001
    return state


def electrical_limits(state):
    engine = Engine()
    snapshot = capture_power_snapshot(
        state, engine._compute_p_gen(state), engine._compute_load_kw(state))
    return {(limit.kind, limit.time_s) for limit in power_limits(snapshot)}


def test_exact_descending_critical_quality_sheds_at_forecast_time():
    state = threshold_state()
    assert ("quality_040", 0.0) in electrical_limits(state)
    assert ("low_quality_shed_timer", 10.0) in electrical_limits(state)
    result = advance(state, 10)
    assert result.blocked_reason is None
    assert state.ship.systems["comms"].forced_offline
    assert state.ship.power.low_q_shed_timer_s == 0
    assert state.ship.power.e_batt_kwh == pytest.approx(20 - 5 * 10 / 3600)
    assert [(event.t, event.source.id) for event in result.events
            if event.type == EventType.SYSTEM_STATE_CHANGED
            and event.source.id == "comms"] == [(10, "comms")]
    assert state.ship.systems["comms"].health < 1.0


def test_critical_quality_ascending_and_stationary_do_not_start_timer():
    for generation in (5, 10):
        state = threshold_state(generation=generation, offset=-0.15)
        engine = Engine()
        assert engine._compute_power_quality(
            state, engine._compute_p_gen(state), engine._compute_load_kw(state)) == 0.4
        if generation == 10:
            assert ("quality_040", 0.0) in electrical_limits(state)
        else:
            assert ("quality_040", 0.0) not in electrical_limits(state)
        assert not any(kind == "low_quality_shed_timer"
                       for kind, _ in electrical_limits(state))
        result = advance(state, 10)
        assert result.blocked_reason is None
        assert not state.ship.systems["comms"].forced_offline
        assert state.ship.power.low_q_shed_timer_s == 0
        if generation == 5:
            assert state.ship.power.e_batt_kwh == 20
        else:
            assert state.ship.power.e_batt_kwh > 20


def test_critical_quality_shed_never_precedes_timer_frontier():
    state = threshold_state()
    just_before = math.nextafter(10.0, 0.0)
    first = advance(state, just_before)
    assert first.blocked_reason is None
    assert not state.ship.systems["comms"].forced_offline
    assert state.ship.power.low_q_shed_timer_s == just_before
    second = advance(state, 10.0 - just_before)
    assert second.blocked_reason is None
    assert state.ship.systems["comms"].forced_offline
    assert state.clock.t == 10

    late_clock = threshold_state()
    late_clock.clock.t = 100_000_000.0
    late_clock.ship.power.low_q_shed_timer_s = 10.0 - 2e-7
    short = advance(late_clock, 1e-7)
    assert short.blocked_reason is None
    assert not late_clock.ship.systems["comms"].forced_offline
    assert late_clock.ship.power.low_q_shed_timer_s < 10


def test_quality_and_soc_post_crossing_regulation_at_exact_equality():
    descending_soc = base_state()
    descending_soc.ship.power.e_batt_kwh = 10
    descending_soc.ship.power.quality_offset = 1
    descending_soc.ship.systems["comms"].p_nom_kw = 5
    descending_soc.ship.systems["comms"].priority = 100
    assert ("low_soc_regulation", 0.0) in electrical_limits(descending_soc)
    assert advance(descending_soc, 0).blocked_reason is None
    assert descending_soc.ship.systems["comms"].forced_offline
    assert descending_soc.ship.power.e_batt_kwh == 10

    ascending_soc = base_state()
    ascending_soc.ship.power.e_batt_kwh = 10
    ascending_soc.ship.power.p_gen_base_kw = 10
    ascending_soc.ship.power.quality_offset = 1
    ascending_soc.ship.systems["comms"].p_nom_kw = 5
    assert ("low_soc_regulation", 0.0) not in electrical_limits(ascending_soc)
    assert advance(ascending_soc, 0).blocked_reason is None
    assert not ascending_soc.ship.systems["comms"].forced_offline

    descending_collapse = threshold_state(offset=-0.16)
    assert ("quality_collapse_regulation", 0.0) in electrical_limits(descending_collapse)
    assert advance(descending_collapse, 0).blocked_reason is None
    assert descending_collapse.ship.systems["comms"].forced_offline

    ascending_collapse = threshold_state(generation=10, offset=-0.30000000000000004)
    assert ("quality_collapse_regulation", 0.0) not in electrical_limits(ascending_collapse)
    assert advance(ascending_collapse, 0).blocked_reason is None
    assert not ascending_collapse.ship.systems["comms"].forced_offline


@pytest.mark.parametrize("due_timer", [False, True])
def test_unperformed_instantaneous_regulation_is_not_marked_resolved(
    monkeypatch, due_timer,
):
    if due_timer:
        state = threshold_state()
        state.ship.power.low_q_shed_timer_s = 10
    else:
        state = base_state()
        state.ship.power.e_batt_kwh = 10
        state.ship.power.quality_offset = 1
        state.ship.systems["comms"].p_nom_kw = 5
        state.ship.systems["comms"].priority = 100
    engine = Engine()
    original = engine._integrate_power_interval

    def skip_zero(candidate, seconds, **kwargs):
        if seconds == 0:
            return []
        return original(candidate, seconds, **kwargs)

    monkeypatch.setattr(engine, "_integrate_power_interval", skip_zero)
    result = engine._advance_ordinary_causal_interval(state, 0)
    assert result.blocked_reason == (
        "OrdinaryCausalBlocked: unresolved instantaneous electrical regulation")
    assert not state.ship.systems["comms"].forced_offline


def test_critical_quality_boundary_matches_subdivided_causal_advance():
    large = threshold_state()
    split = deepcopy(large)
    assert advance(large, 20).blocked_reason is None
    for seconds in (4, 6, 10):
        assert advance(split, seconds).blocked_reason is None
    assert large.ship.power.e_batt_kwh == pytest.approx(split.ship.power.e_batt_kwh)
    assert large.ship.systems["comms"].health == pytest.approx(
        split.ship.systems["comms"].health, abs=1e-12)
    assert large.ship.systems["comms"].forced_offline


def test_timed_shed_at_endpoint_prices_old_load_and_wear_once():
    state = shedding_state()
    engine = Engine()
    engine._integrate_power_interval(state, 0.0)
    snapshot = capture_power_snapshot(
        state, engine._compute_p_gen(state), engine._compute_load_kw(state))
    comms = state.ship.systems["comms"]
    expected_wear = integrated_wear(
        comms, snapshot, 10.0,
        engine._compute_internal_radiation_rad_per_s(
            state, engine._compute_env_radiation_rad_per_s(state)),
        in_transit=False, op_mode=state.ship.op_mode)
    result = engine._advance_ordinary_causal_interval(state, 10.0)
    assert (result.advanced_s, result.remaining_s, result.blocked_reason) == (10, 0, None)
    assert state.ship.power.e_batt_kwh == pytest.approx(15 - 4 * 10 / 3600)
    assert state.ship.power.low_q_shed_timer_s == 0
    assert state.ship.systems["comms"].health == pytest.approx(1 - expected_wear)
    assert state.ship.systems["comms"].state == SystemState.OFFLINE
    assert state.ship.systems["comms"].forced_offline
    assert [(event.type, event.t) for event in result.events
            if event.type == EventType.SYSTEM_STATE_CHANGED
            and event.source.id == "comms"] == [(EventType.SYSTEM_STATE_CHANGED, 10)]


def test_timed_shed_energy_and_wear_agree_for_large_and_split_intervals():
    large = shedding_state()
    split = deepcopy(large)
    assert advance(large, 20).blocked_reason is None
    assert advance(split, 10).blocked_reason is None
    assert advance(split, 10).blocked_reason is None
    assert large.ship.power.e_batt_kwh == pytest.approx(split.ship.power.e_batt_kwh)
    assert large.ship.power.e_batt_kwh == pytest.approx(15 - 4 * 10 / 3600)
    assert large.ship.systems["comms"].health == pytest.approx(
        split.ship.systems["comms"].health)
    assert large.ship.systems["comms"].forced_offline


def test_varying_quality_is_integrated_for_wear():
    state = shedding_state()
    state.ship.power.e_batt_kwh = 30
    state.ship.systems["comms"].base_decay_per_s = 0.00001
    engine = Engine()
    engine._integrate_power_interval(state, 0.0)
    snapshot = capture_power_snapshot(
        state, engine._compute_p_gen(state), engine._compute_load_kw(state))
    rad = engine._compute_internal_radiation_rad_per_s(
        state, engine._compute_env_radiation_rad_per_s(state))
    expected = integrated_wear(state.ship.systems["comms"], snapshot, 1000, rad,
                               in_transit=False, op_mode=state.ship.op_mode)
    start_rate = integrated_wear(state.ship.systems["comms"], snapshot, 0, rad,
                                 in_transit=False, op_mode=state.ship.op_mode)
    assert start_rate == 0
    result = engine._advance_ordinary_causal_interval(state, 1000)
    assert result.blocked_reason is None
    assert state.ship.systems["comms"].health == pytest.approx(1 - expected, abs=1e-12)
    assert state.ship.power.power_quality < snapshot.sampled_quality
    split = shedding_state()
    split.ship.power.e_batt_kwh = 30
    split.ship.systems["comms"].base_decay_per_s = 0.00001
    for _ in range(10):
        assert advance(split, 100).blocked_reason is None
    assert split.ship.systems["comms"].health == pytest.approx(
        state.ship.systems["comms"].health, abs=1e-12)


def test_battery_empty_endpoint_starts_brownout_timer_after_crossing():
    state = base_state()
    state.ship.power.e_batt_max_kwh = 0.1
    state.ship.power.e_batt_kwh = 4 * 10 / 3600
    state.ship.power.quality_offset = 1.0
    state.ship.systems["core_os"].p_nom_kw = 4
    first = advance(state, 10)
    assert first.blocked_reason is None
    assert state.ship.power.e_batt_kwh == pytest.approx(0)
    assert state.ship.power.brownout
    assert state.ship.power.brownout_sustained_s == 0
    second = advance(state, 5)
    assert second.blocked_reason is None
    assert state.ship.power.brownout_sustained_s == pytest.approx(5)


def test_quality_threshold_and_sustained_brownout_match_subdivision():
    quality_large = shedding_state()
    quality_large.ship.power.e_batt_kwh = 30
    quality_large.ship.systems["comms"].base_decay_per_s = 0.000001
    quality_split = deepcopy(quality_large)
    assert advance(quality_large, 3000).blocked_reason is None
    for _ in range(3):
        assert advance(quality_split, 1000).blocked_reason is None
    assert quality_large.ship.power.power_quality < Balance.POWER_QUALITY_BLOCK_THRESHOLD
    assert quality_large.ship.power.e_batt_kwh == pytest.approx(
        quality_split.ship.power.e_batt_kwh)
    assert quality_large.ship.systems["comms"].health == pytest.approx(
        quality_split.ship.systems["comms"].health, abs=1e-12)

    brownout_large = base_state()
    brownout_large.ship.power.e_batt_kwh = 0
    brownout_large.ship.power.quality_offset = 1
    brownout_large.ship.systems["core_os"].p_nom_kw = 4
    brownout_large.ship.systems["power_core"].base_decay_per_s = 0.00001
    brownout_split = deepcopy(brownout_large)
    assert advance(brownout_large, 60).blocked_reason is None
    assert advance(brownout_split, 30).blocked_reason is None
    assert advance(brownout_split, 30).blocked_reason is None
    assert brownout_large.ship.power.brownout_sustained_s == 60
    assert brownout_large.ship.systems["power_core"].health == pytest.approx(
        brownout_split.ship.systems["power_core"].health, abs=1e-12)


def test_varying_legacy_radiation_exposure_agrees_with_subdivision():
    large = base_state()
    local_arrival(large, 10)
    origin = large.world.space.nodes[large.ship.transit_from]
    destination = large.world.space.nodes[large.ship.transit_to]
    origin.radiation_rad_per_s = 0
    destination.radiation_rad_per_s = 0.01
    large.ship.systems["engines"].base_decay_per_s = 0.001
    split = deepcopy(large)
    assert advance(large, 10).blocked_reason is None
    assert advance(split, 5).blocked_reason is None
    assert advance(split, 5).blocked_reason is None
    assert large.ship.systems["engines"].health == pytest.approx(
        split.ship.systems["engines"].health, abs=1e-10)
    assert large.ship.hull_integrity == pytest.approx(
        split.ship.hull_integrity, abs=1e-12)
    assert large.ship.radiation_env_rad_per_s == pytest.approx(0.01)


def test_shed_revalidates_running_job_at_endpoint(monkeypatch):
    state = shedding_state()
    job(state, "WORK", 20)
    engine = Engine()
    original = engine._check_job_interruption

    def interrupt(candidate, current):
        if candidate.ship.systems["comms"].forced_offline:
            return engine._make_event(
                candidate, EventType.JOB_FAILED, Severity.WARN,
                SourceRef(kind="job", id=current.internal_id), "Receiver unavailable")
        return original(candidate, current)

    monkeypatch.setattr(engine, "_check_job_interruption", interrupt)
    result = engine._advance_ordinary_causal_interval(state, 20)
    assert result.blocked_reason is None
    assert state.jobs.jobs["WORK"].status == JobStatus.FAILED
    assert state.clock.t == 20
    assert any(event.type == EventType.JOB_FAILED and event.t == 10
               for event in result.events)


def test_shed_rechecks_pending_radio_regime(monkeypatch):
    import retorno.core.engine as engine_module

    state = shedding_state()
    state.world.radio_opportunities["R"] = SimpleNamespace(
        status="pending", emitter=object(), emission=object())
    observed = []

    def reason(candidate, opportunity=None):
        value = "receiver_offline" if candidate.ship.systems["comms"].forced_offline else "weak_signal"
        observed.append((candidate.clock.t, value))
        return value

    monkeypatch.setattr(engine_module, "radio_block_reason", reason)
    monkeypatch.setattr(engine_module, "retry_radio_opportunities", lambda state: [])
    result = advance(state, 10)
    assert result.blocked_reason is None
    assert (10, "receiver_offline") in observed


def test_unselected_health_transition_still_rolls_back():
    state = shedding_state()
    state.ship.systems["power_core"].health = 0.88
    state.ship.systems["power_core"].base_decay_per_s = 0.01
    result = advance(state, 10)
    assert result.advanced_s == 0
    assert result.blocked_reason == (
        "OrdinaryCausalBlocked: system operating state changed inside an ordinary leg")
    assert state.ship.systems["power_core"].health == 0.88
    assert state.ship.systems["comms"].state == SystemState.NOMINAL


def test_terminal_survival_still_resolves_at_exact_horizon():
    state = base_state()
    life_support = state.ship.systems["life_support"]
    life_support.health = 0
    life_support.state = SystemState.OFFLINE
    result = advance(state, Balance.LIFE_SUPPORT_CRITICAL_GRACE_S)
    assert result.blocked_reason == "terminal survival: life_support_offline"
    assert result.remaining_s == 0
