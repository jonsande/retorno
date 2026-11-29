"""Directed survival and electrical cuts on the internal ordinary path."""

import pytest

from retorno.bootstrap import create_initial_state_sandbox
from retorno.config.balance import Balance
from retorno.core.engine import Engine
from retorno.model.events import EventType
from retorno.model.jobs import JobStatus
from retorno.model.systems import SystemState
from tests.temporal_ordinary_probe import base_state, job
from tests.test_temp_01b2b import local_arrival


def run(state, seconds):
    return Engine()._advance_ordinary_causal_interval(state, seconds)


def offline_life_support(state):
    system = state.ship.systems["life_support"]
    system.health = 0.0
    system.state = SystemState.OFFLINE


def test_life_support_grace_starts_once_and_stops_at_exact_expiry():
    state = base_state()
    offline_life_support(state)
    result = run(state, Balance.LIFE_SUPPORT_CRITICAL_GRACE_S + 20)
    assert result.advanced_s == Balance.LIFE_SUPPORT_CRITICAL_GRACE_S
    assert result.remaining_s == 20
    assert result.blocked_reason == "terminal survival: life_support_offline"
    assert state.clock.t == Balance.LIFE_SUPPORT_CRITICAL_GRACE_S
    assert state.ship.life_support_offline_s == Balance.LIFE_SUPPORT_CRITICAL_GRACE_S
    assert state.os.terminal_lock
    assert [(event.t, event.data.get("message_key")) for event in result.events] == [
        (0, "life_support_offline_grace_started")]
    assert run(state, 20).blocked_reason == result.blocked_reason
    assert state.clock.t == Balance.LIFE_SUPPORT_CRITICAL_GRACE_S


def test_life_support_expiry_at_requested_horizon_reports_terminal():
    state = base_state()
    offline_life_support(state)
    result = run(state, Balance.LIFE_SUPPORT_CRITICAL_GRACE_S)
    assert (result.advanced_s, result.remaining_s) == (
        Balance.LIFE_SUPPORT_CRITICAL_GRACE_S, 0)
    assert result.blocked_reason == "terminal survival: life_support_offline"
    assert state.os.terminal_lock


def test_zero_duration_reports_new_and_existing_terminal_state():
    state = base_state()
    core = state.ship.systems["core_os"]
    core.health = 0.0
    core.state = SystemState.OFFLINE
    first = run(state, 0)
    assert (first.advanced_s, first.remaining_s) == (0, 0)
    assert first.blocked_reason == "terminal survival: core_os_offline"
    assert state.os.terminal_lock
    assert run(state, 0).blocked_reason == first.blocked_reason


def test_grace_uses_previous_offline_interval_and_resets_after_restoration():
    state = base_state()
    offline_life_support(state)
    first = run(state, 100)
    assert first.blocked_reason is None
    assert state.ship.life_support_offline_s == 100
    system = state.ship.systems["life_support"]
    system.health = 1.0
    system.state = SystemState.NOMINAL
    second = run(state, 250)
    assert second.blocked_reason is None
    assert state.ship.life_support_offline_s == 0
    assert not state.os.terminal_lock


def test_core_os_offline_is_an_immediate_terminal_result():
    state = base_state()
    system = state.ship.systems["core_os"]
    system.health = 0.0
    system.state = SystemState.OFFLINE
    result = run(state, 10)
    assert result.advanced_s == 0 and result.remaining_s == 10
    assert result.blocked_reason == "terminal survival: core_os_offline"
    assert state.os.terminal_lock and state.clock.t == 0


def test_arrival_and_job_at_grace_expiry_resolve_before_terminal_stop():
    state = base_state()
    offline_life_support(state)
    local_arrival(state, Balance.LIFE_SUPPORT_CRITICAL_GRACE_S)
    job(state, "J1", Balance.LIFE_SUPPORT_CRITICAL_GRACE_S)
    result = run(state, Balance.LIFE_SUPPORT_CRITICAL_GRACE_S + 1)
    assert result.advanced_s == Balance.LIFE_SUPPORT_CRITICAL_GRACE_S
    assert result.blocked_reason == "terminal survival: life_support_offline"
    assert [(event.type, event.t) for event in result.events
            if event.type in {EventType.ARRIVED, EventType.JOB_COMPLETED}] == [
                (EventType.ARRIVED, Balance.LIFE_SUPPORT_CRITICAL_GRACE_S),
                (EventType.JOB_COMPLETED, Balance.LIFE_SUPPORT_CRITICAL_GRACE_S)]


@pytest.mark.parametrize("elapsed,eta,requested_s", [
    (0, Balance.LIFE_SUPPORT_CRITICAL_GRACE_S,
     Balance.LIFE_SUPPORT_CRITICAL_GRACE_S),
    (Balance.LIFE_SUPPORT_CRITICAL_GRACE_S, 0, 0),
])
def test_life_support_restoration_at_exact_expiry_prevents_terminal(
    monkeypatch, elapsed, eta, requested_s,
):
    state = base_state()
    offline_life_support(state)
    state.ship.life_support_offline_s = elapsed
    job(state, "RESTORE", eta)
    engine = Engine()
    original = engine._apply_job_effect

    def restore(candidate, current):
        if current.internal_id == "RESTORE":
            system = candidate.ship.systems["life_support"]
            system.health = 1.0
            system.state = SystemState.NOMINAL
        return original(candidate, current)

    monkeypatch.setattr(engine, "_apply_job_effect", restore)
    result = engine._advance_ordinary_causal_interval(state, requested_s)
    assert result.blocked_reason is None
    assert state.ship.life_support_offline_s == 0
    assert not state.os.terminal_lock
    assert state.jobs.jobs["RESTORE"].status == JobStatus.COMPLETED


def test_core_shutdown_in_zero_eta_chain_prevents_successor_and_initial_lore(
    monkeypatch,
):
    import retorno.core.engine as engine_module

    state = base_state()
    state.world.lore_placements.next_non_forced_eval_t = 0
    job(state, "SHUT", 0, owner="same")
    job(state, "SUCCESSOR", 0, status=JobStatus.QUEUED, owner="same")
    engine = Engine()
    original = engine._apply_job_effect
    lore_calls = []

    def shutdown(candidate, current):
        if current.internal_id == "SHUT":
            core = candidate.ship.systems["core_os"]
            core.health = 0
            core.state = SystemState.OFFLINE
        return original(candidate, current)

    monkeypatch.setattr(engine, "_apply_job_effect", shutdown)
    monkeypatch.setattr(engine_module, "run_lore_scheduler_tick",
                        lambda *args, **kwargs: lore_calls.append(1))
    result = engine._advance_ordinary_causal_interval(state, 10)
    assert (result.advanced_s, result.remaining_s) == (0, 10)
    assert result.blocked_reason == "terminal survival: core_os_offline"
    assert state.jobs.jobs["SHUT"].status == JobStatus.COMPLETED
    assert state.jobs.jobs["SUCCESSOR"].status == JobStatus.QUEUED
    assert lore_calls == []


def test_terminal_expiry_at_horizon_skips_later_opportunities(monkeypatch):
    import retorno.core.engine as engine_module
    import retorno.core.structural_recovery as structural

    state = base_state()
    offline_life_support(state)
    state.world.lore_placements.next_non_forced_eval_t = (
        Balance.LIFE_SUPPORT_CRITICAL_GRACE_S)
    calls = []
    monkeypatch.setattr(engine_module, "run_lore_scheduler_tick",
                        lambda *args, **kwargs: calls.append("lore"))
    monkeypatch.setattr(engine_module, "retry_radio_opportunities",
                        lambda *args: calls.append("radio"))
    monkeypatch.setattr(structural, "advance_recovery_plans",
                        lambda *args: calls.append("recovery"))
    result = run(state, Balance.LIFE_SUPPORT_CRITICAL_GRACE_S)
    assert result.blocked_reason == "terminal survival: life_support_offline"
    assert calls == []


def test_battery_depletion_and_recharge_reforecast_without_duplicate_energy():
    state = base_state()
    state.ship.power.e_batt_kwh = 1.0
    job(state, "J1", 200, draw=36)
    first = run(state, 120)
    assert first.blocked_reason is None
    assert state.ship.power.e_batt_kwh == pytest.approx(0.0)
    assert state.jobs.jobs["J1"].eta_s == pytest.approx(80)
    charging = base_state()
    charging.ship.power.e_batt_kwh = 0.0
    charging.ship.power.p_gen_base_kw = 36
    second = run(charging, 120)
    assert second.blocked_reason is None
    assert charging.ship.power.e_batt_kwh == pytest.approx(1.2)


def test_unsupported_wear_transition_rolls_back_current_leg_only():
    state = base_state()
    job(state, "J1", 2)
    core = state.ship.systems["power_core"]
    core.health = 0.88
    core.base_decay_per_s = 0.01
    result = run(state, 10)
    assert result.blocked_reason == (
        "OrdinaryCausalBlocked: system operating state changed inside an ordinary leg")
    assert result.advanced_s == 2 and result.remaining_s == 8
    assert state.clock.t == 2
    assert 0.85 < state.ship.systems["power_core"].health < 0.88
    state.ship.systems["power_core"].base_decay_per_s = 0
    resumed = run(state, result.remaining_s)
    assert resumed.blocked_reason is None
    assert state.clock.t == 10


def test_unsimplified_new_game_keeps_partial_progress_before_timed_shed():
    state = create_initial_state_sandbox(seed=1810)
    result = run(state, 1_000_000)
    assert result.advanced_s == pytest.approx(4624)
    assert result.remaining_s == pytest.approx(1_000_000 - result.advanced_s)
    assert result.blocked_reason == (
        "OrdinaryCausalBlocked: system operating state changed inside an ordinary leg")
    interval, _ = Engine()._begin_job_interval(state)
    next_cut = Engine()._select_ordinary_boundary(
        state, result.remaining_s, interval, coordinate_opportunities=True)
    assert next_cut.advance_galactic_s == 10
    assert [cause.limit.kind for cause in next_cut.causes] == ["low_quality_shed_timer"]
