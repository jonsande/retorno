"""Terminal core shutdown at a selected physical frontier."""

import pytest

from retorno.cli import repl
from retorno.core.engine import Engine
from retorno.io.save_load import load_single_slot, save_single_slot
from retorno.model.events import EventType
from retorno.model.jobs import Job, JobStatus, JobType, TargetRef
from retorno.model.systems import SystemState
from retorno.runtime.loop import GameLoop, NavigationAdvanceBlocked
from tests.test_nav_engine_inertial import nominal_cut
from tests.test_nav_public_causal import departed


def _core_failure_during_motion():
    state, loop = departed()
    core = state.ship.systems["core_os"]
    core.health = .001
    core.base_decay_per_s = .00001
    return state, loop


def test_core_wear_terminal_preserves_elapsed_motion_and_work_debit(tmp_path):
    state, loop = _core_failure_during_motion()
    job = Job("J99", JobType.SELFTEST_REPAIR, JobStatus.RUNNING, 200.0,
              target=TargetRef("ship_system", "sensors"),
              params={"repair_amount": .05, "repair_scrap": 0})
    state.jobs.jobs[job.internal_id] = job
    state.jobs.active_job_ids.append(job.internal_id)
    fuel = state.ship.antimatter_capsules
    start_bio = state.clock.bio_elapsed_s
    with pytest.raises(NavigationAdvanceBlocked, match="Survival has ended") as stopped:
        loop.advance_interval(1000)
    cut = stopped.value.elapsed_s
    assert 0 < cut < 200
    assert stopped.value.terminal
    assert stopped.value.diagnostic == "terminal survival: core_os_offline"
    assert state.clock.t == pytest.approx(cut)
    assert state.clock.ship_elapsed_s > 0
    assert state.clock.bio_elapsed_s > start_bio
    assert state.ship.physical_transit.motion.beta > 0
    assert state.ship.physical_transit.motion.distance_m > 0
    assert state.world.current_pos_ly != (state.world.space.nodes["PUBLIC_A"].x_ly,
                                           state.world.space.nodes["PUBLIC_A"].y_ly,
                                           state.world.space.nodes["PUBLIC_A"].z_ly)
    assert state.ship.antimatter_capsules == fuel
    assert state.ship.systems["core_os"].state == SystemState.OFFLINE
    assert state.os.terminal_lock and state.os.terminal_reason == "core_os_offline"
    assert state.jobs.jobs[job.internal_id].eta_s == pytest.approx(200 - cut)
    assert state.jobs.jobs[job.internal_id].status == JobStatus.RUNNING
    assert not any(event.type in {EventType.ARRIVED, EventType.JOB_COMPLETED}
                   for event in stopped.value.events)

    path = tmp_path / "terminal.dat"
    save_single_slot(state, path)
    restored = load_single_slot(path).state
    assert restored.os.terminal_lock and restored.os.terminal_reason == "core_os_offline"
    assert restored.ship.physical_transit.motion == state.ship.physical_transit.motion
    assert restored.world.current_pos_ly == state.world.current_pos_ly
    with pytest.raises(NavigationAdvanceBlocked) as repeated:
        GameLoop(Engine(), restored).advance_interval(1)
    assert repeated.value.terminal and repeated.value.elapsed_s == 0
    assert restored.clock.t == state.clock.t


def test_terminal_exactly_at_requested_physical_horizon():
    state, loop = _core_failure_during_motion()
    cut = loop.engine.next_physical_step(state, 1000)
    events = loop.advance_interval(cut)
    assert state.os.terminal_lock and state.os.terminal_reason == "core_os_offline"
    assert state.clock.t == pytest.approx(cut)
    assert state.ship.physical_transit is not None
    assert not any(event.type == EventType.ARRIVED for event in events)
    with pytest.raises(NavigationAdvanceBlocked) as repeated:
        loop.advance_interval(1)
    assert repeated.value.terminal and repeated.value.elapsed_s == 0


def test_same_instant_job_after_core_shutdown_is_not_resolved(monkeypatch):
    state, loop = departed()
    for job_id in ("J99", "J100"):
        job = Job(job_id, JobType.SELFTEST_REPAIR, JobStatus.RUNNING, 5.0,
                  target=TargetRef("ship_system", "sensors"),
                  params={"repair_amount": .05, "repair_scrap": 0})
        state.jobs.jobs[job.internal_id] = job
        state.jobs.active_job_ids.append(job.internal_id)
    original = Engine._apply_job_effect

    def shut_down_core(self, candidate, job):
        events = original(self, candidate, job)
        if job.internal_id == "J99":
            candidate.ship.systems["core_os"].state = SystemState.OFFLINE
        return events

    monkeypatch.setattr(Engine, "_apply_job_effect", shut_down_core)
    with pytest.raises(NavigationAdvanceBlocked) as stopped:
        loop.advance_interval(10)
    assert stopped.value.terminal and stopped.value.elapsed_s == pytest.approx(5)
    assert state.jobs.jobs["J99"].status == JobStatus.COMPLETED
    assert state.jobs.jobs["J100"].status == JobStatus.RUNNING
    assert state.jobs.jobs["J100"].eta_s == 0
    assert state.ship.physical_transit.motion.beta > 0


def test_hibernation_stops_at_terminal_physical_frontier():
    state, loop = _core_failure_during_motion()
    result = repl._execute_hibernate(loop, 1000 / repl.Balance.YEAR_S)
    assert result.woke_early
    assert result.wake_reason == "terminal:core_os_offline"
    assert 0 < state.clock.t < 1000
    assert result.actual_years == pytest.approx(state.clock.t / repl.Balance.YEAR_S)
    assert state.os.terminal_lock
    assert state.ship.physical_transit.motion.beta > 0
    assert not state.ship.is_hibernating
    assert not loop._auto_tick_enabled


def test_core_shutdown_in_inertial_continuation_keeps_positive_velocity():
    state = nominal_cut()
    state.ship.systems["engines"].base_decay_per_s = 0
    core = state.ship.systems["core_os"]
    core.health = .00001
    core.base_decay_per_s = .00001
    loop = GameLoop(Engine(), state)
    start_t = state.clock.t
    with pytest.raises(NavigationAdvanceBlocked) as stopped:
        loop.advance_interval(1000)
    assert stopped.value.terminal
    assert start_t < state.clock.t < start_t + 1000
    assert state.os.terminal_reason == "core_os_offline"
    assert state.ship.physical_transit.motion.beta > 0
