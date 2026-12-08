"""Physical life-support grace follows the ordinary G-time survival contract."""

import pytest

from retorno.cli import repl
from retorno.config.balance import Balance
from retorno.core.engine import Engine
from retorno.io.save_load import load_single_slot, save_single_slot
from retorno.model.events import EventType
from retorno.model.jobs import Job, JobStatus, JobType, TargetRef
from retorno.model.systems import SystemState
from retorno.runtime.loop import GameLoop, NavigationAdvanceBlocked
from tests.test_nav_engine_inertial import nominal_cut
from tests.test_nav_public_causal import departed


def offline(state):
    support = state.ship.systems["life_support"]
    support.health = 0.0
    support.state = SystemState.OFFLINE


def restore_job(state, eta):
    job = Job("RESTORE", JobType.SELFTEST_REPAIR, JobStatus.RUNNING, eta,
              target=TargetRef("ship_system", "life_support"),
              params={"repair_amount": 1.0, "repair_scrap": 0})
    state.jobs.jobs[job.internal_id] = job
    state.jobs.active_job_ids.append(job.internal_id)
    return job


def test_initial_outage_expires_after_g_time_and_persists(tmp_path):
    state, loop = departed()
    offline(state)
    fuel = state.ship.antimatter_capsules
    first = loop.advance_interval(20)
    assert state.ship.life_support_offline_s == 20
    assert state.clock.ship_elapsed_s < state.clock.t
    assert [event.data.get("message_key") for event in first].count(
        "life_support_offline_grace_started") == 1
    path = tmp_path / "grace.dat"
    save_single_slot(state, path)
    loaded = load_single_slot(path).state
    assert loaded.ship.life_support_offline_s == 20
    with pytest.raises(NavigationAdvanceBlocked) as stopped:
        GameLoop(Engine(), loaded).advance_interval(Balance.LIFE_SUPPORT_CRITICAL_GRACE_S)
    assert stopped.value.terminal
    assert stopped.value.elapsed_s == pytest.approx(Balance.LIFE_SUPPORT_CRITICAL_GRACE_S - 20)
    assert loaded.os.terminal_reason == "life_support_offline"
    assert loaded.ship.life_support_offline_s == Balance.LIFE_SUPPORT_CRITICAL_GRACE_S
    assert loaded.ship.physical_transit.motion.beta > 0
    assert loaded.ship.antimatter_capsules == fuel
    assert not any(event.type == EventType.ARRIVED for event in stopped.value.events)
    assert not any(event.data.get("message_key") == "life_support_offline_grace_started"
                   for event in stopped.value.events)
    save_single_slot(loaded, path)
    terminal = load_single_slot(path).state
    assert terminal.os.terminal_reason == "life_support_offline"
    assert terminal.ship.life_support_offline_s == Balance.LIFE_SUPPORT_CRITICAL_GRACE_S
    assert terminal.ship.physical_transit.motion == loaded.ship.physical_transit.motion
    with pytest.raises(NavigationAdvanceBlocked) as repeated:
        GameLoop(Engine(), terminal).advance_interval(1)
    assert repeated.value.terminal and repeated.value.elapsed_s == 0


def test_already_exhausted_grace_settles_without_motion():
    state, loop = departed()
    offline(state)
    state.ship.life_support_offline_s = Balance.LIFE_SUPPORT_CRITICAL_GRACE_S
    motion = state.ship.physical_transit.motion
    with pytest.raises(NavigationAdvanceBlocked) as stopped:
        loop.advance_interval(1)
    assert stopped.value.terminal and stopped.value.elapsed_s == 0
    assert state.os.terminal_reason == "life_support_offline"
    assert state.ship.physical_transit.motion == motion


def test_wear_outage_does_not_charge_previous_interval_and_can_recover():
    state, loop = departed()
    support = state.ship.systems["life_support"]
    support.health = .001
    support.base_decay_per_s = .00001
    cut = loop.engine.next_physical_step(state, 200)
    assert 0 < cut < 200
    events = loop.advance_interval(cut)
    assert state.ship.systems["life_support"].state == SystemState.OFFLINE
    assert state.ship.life_support_offline_s == 0
    assert [event.data.get("message_key") for event in events].count(
        "life_support_offline_grace_started") == 1
    later = loop.advance_interval(40)
    assert state.ship.life_support_offline_s == pytest.approx(40)
    assert not any(event.data.get("message_key") == "life_support_offline_grace_started"
                   for event in later)
    support = state.ship.systems["life_support"]
    support.health = 1.0
    support.state = SystemState.NOMINAL
    loop.advance_interval(10)
    assert state.ship.life_support_offline_s == 0
    assert not state.os.terminal_lock


def test_overvening_outage_expires_after_its_own_grace():
    state, loop = departed()
    support = state.ship.systems["life_support"]
    support.health = .001
    support.base_decay_per_s = .00001
    with pytest.raises(NavigationAdvanceBlocked) as stopped:
        loop.advance_interval(1000)
    assert stopped.value.terminal
    assert stopped.value.diagnostic == "terminal survival: life_support_offline"
    assert stopped.value.elapsed_s > Balance.LIFE_SUPPORT_CRITICAL_GRACE_S
    assert state.ship.life_support_offline_s == pytest.approx(
        Balance.LIFE_SUPPORT_CRITICAL_GRACE_S)
    assert state.ship.physical_transit.motion.beta > 0


def test_core_shutdown_at_grace_expiry_keeps_core_priority(monkeypatch):
    state, loop = departed()
    offline(state)
    state.ship.life_support_offline_s = Balance.LIFE_SUPPORT_CRITICAL_GRACE_S - 5
    job = restore_job(state, 5)
    original = loop.engine._apply_job_effect

    def shut_core(candidate, current):
        if current.internal_id == job.internal_id:
            core = candidate.ship.systems["core_os"]
            core.health = 0.0
            core.state = SystemState.OFFLINE
        return original(candidate, current)

    monkeypatch.setattr(loop.engine, "_apply_job_effect", shut_core)
    with pytest.raises(NavigationAdvanceBlocked) as stopped:
        loop.advance_interval(6)
    assert stopped.value.terminal
    assert stopped.value.elapsed_s == 5
    assert state.os.terminal_reason == "core_os_offline"


def test_automatic_opening_step_reports_terminal_life_support():
    state, _ = departed()
    offline(state)
    state.ship.life_support_offline_s = Balance.LIFE_SUPPORT_CRITICAL_GRACE_S - 1
    loop = GameLoop(Engine(), state, tick_s=2)
    assert not loop.step_initial()
    assert state.os.terminal_reason == "life_support_offline"
    assert state.clock.t == 1
    assert not loop._auto_tick_enabled
    assert any(event.data.get("reason") == "terminal_survival"
               for _, event in loop.drain_events())


def test_inertial_repair_at_expiry_precedes_terminal():
    state = nominal_cut()
    state.ship.systems["engines"].base_decay_per_s = 0
    offline(state)
    state.ship.life_support_offline_s = Balance.LIFE_SUPPORT_CRITICAL_GRACE_S - 5
    job = restore_job(state, 5)
    GameLoop(Engine(), state).advance_interval(5)
    assert state.jobs.jobs[job.internal_id].status == JobStatus.COMPLETED
    assert state.ship.life_support_offline_s == 0
    assert not state.os.terminal_lock
    assert state.ship.physical_transit.motion.beta > 0


@pytest.mark.parametrize("elapsed,eta", [
    (Balance.LIFE_SUPPORT_CRITICAL_GRACE_S - 5, 5),
    (Balance.LIFE_SUPPORT_CRITICAL_GRACE_S, 0),
])
def test_repair_at_expiry_precedes_terminal(elapsed, eta):
    state, loop = departed()
    offline(state)
    state.ship.life_support_offline_s = elapsed
    job = restore_job(state, eta)
    loop.advance_interval(max(eta, 1))
    assert state.jobs.jobs[job.internal_id].status == JobStatus.COMPLETED
    assert state.ship.systems["life_support"].state != SystemState.OFFLINE
    assert state.ship.life_support_offline_s == 0
    assert not state.os.terminal_lock


def test_hibernation_wakes_on_overvening_outage_without_previous_grace_debit():
    state, loop = departed()
    support = state.ship.systems["life_support"]
    support.health = .001
    support.base_decay_per_s = .00001
    result = repl._execute_hibernate(loop, 200 / Balance.YEAR_S)
    assert result.woke_early
    assert result.wake_reason == "critical_system:life_support:offline"
    assert 0 < result.actual_years * Balance.YEAR_S < 200
    assert state.ship.life_support_offline_s == 0
    assert not state.os.terminal_lock
    assert not state.ship.is_hibernating
    assert not loop._auto_tick_enabled
