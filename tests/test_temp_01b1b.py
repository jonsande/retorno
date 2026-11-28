"""TEMP-01B1B: persistent cumulative emergency-job hazard."""

from copy import deepcopy
import math
import pickle

import pytest

from retorno.bootstrap import create_initial_state_sandbox
from retorno.cli.repl import render_jobs
from retorno.core.actions import EngineSpeed, Travel
from retorno.core.engine import Engine
from retorno.io.save_load import load_single_slot, save_single_slot
from retorno.model.events import EventType
from retorno.model.jobs import Job, JobStatus, JobType, RiskProfile, TargetRef
from retorno.model.drones import DroneStatus
from retorno.runtime.loop import GameLoop
from retorno.ui_textual.presenter import build_jobs_lines
from tests.test_nav_public_physical import public_game


def game(*, p=.2, eta=10.0, status=JobStatus.RUNNING, kind=JobType.CARGO_AUDIT,
         owner=None, params=None):
    state = create_initial_state_sandbox(seed=731)
    state.jobs.jobs.clear()
    state.jobs.active_job_ids.clear()
    job = Job("J1", kind, status, eta, owner_id=owner,
              target=TargetRef("ship_system", "engines"),
              params={"emergency": True, **(params or {})},
              risk=RiskProfile(p_fail_per_s=p))
    state.jobs.jobs["J1"] = job
    state.jobs.active_job_ids.append("J1")
    return state, job


def run_chunks(state, chunks):
    engine = Engine()
    events = []
    for dt in chunks:
        state.clock.t += dt
        events.extend(engine._process_jobs(state, dt))
    return events


def test_rate_calibration_and_cumulative_survival():
    state, job = game(p=.03)
    engine = Engine()
    interval, _ = engine._begin_job_interval(state)
    rate = engine._emergency_hazard_rate(job)
    assert rate == pytest.approx(-math.log1p(-.03))
    assert -math.expm1(-rate * 7.25) == pytest.approx(1 - (1 - .03) ** 7.25)
    assert job.emergency_hazard_threshold is not None
    assert engine._next_job_completion_s(state, interval) is not None


def test_threshold_once_on_effective_start_not_on_forecast_resume_or_queue(monkeypatch):
    state, job = game(status=JobStatus.QUEUED, p=.1)
    engine = Engine()
    calls = []
    original = engine._emergency_threshold_for_job

    def counted(current, work):
        calls.append(work.job_id)
        return original(current, work)

    monkeypatch.setattr(engine, "_emergency_threshold_for_job", counted)
    assert job.emergency_hazard_threshold is None
    assert engine._next_emergency_failure_s(job) is None
    interval, _ = engine._begin_job_interval(state)
    threshold = job.emergency_hazard_threshold
    assert threshold is not None and len(calls) == 1
    for _ in range(3):
        assert engine._next_emergency_failure_s(job) == engine._next_emergency_failure_s(job)
        engine._begin_job_interval(state)
    assert job.emergency_hazard_threshold == threshold
    assert calls == ["J1"]
    assert state.meta.rng_counter == 0
    engine._advance_job_timers(state, interval, .25)
    engine._resolve_job_interval(state, interval)
    engine._begin_job_interval(state)
    assert calls == ["J1"]


def test_long_and_split_intervals_have_same_failure_hazard_and_outcome():
    sampled, _ = game(p=.8, eta=10)
    sampled_long, sampled_split = deepcopy(sampled), deepcopy(sampled)
    run_chunks(sampled_long, [8.0])
    run_chunks(sampled_split, [1.0] * 8)
    sampled_a, sampled_b = sampled_long.jobs.jobs["J1"], sampled_split.jobs.jobs["J1"]
    assert sampled_a.emergency_hazard_threshold == sampled_b.emergency_hazard_threshold
    assert sampled_a.status == sampled_b.status
    assert sampled_a.eta_s == pytest.approx(sampled_b.eta_s)
    assert sampled_a.emergency_hazard_accumulated == pytest.approx(
        sampled_b.emergency_hazard_accumulated)

    base, job = game(p=.2, eta=10)
    rate = Engine()._emergency_hazard_rate(job)
    job.emergency_hazard_threshold = rate * 2.5
    long, split = deepcopy(base), deepcopy(base)
    long_events = run_chunks(long, [8.0])
    split_events = run_chunks(split, [1.0] * 8)
    a, b = long.jobs.jobs["J1"], split.jobs.jobs["J1"]
    assert a.status == b.status == JobStatus.FAILED
    assert a.eta_s == pytest.approx(b.eta_s)
    assert a.eta_s == pytest.approx(7.5)
    assert a.emergency_hazard_accumulated == pytest.approx(b.emergency_hazard_accumulated)
    assert a.emergency_hazard_accumulated == pytest.approx(rate * 2.5)
    assert [event.type for event in long_events] == [EventType.JOB_FAILED]
    assert [event.type for event in split_events] == [EventType.JOB_FAILED]
    assert long.meta.rng_counter == split.meta.rng_counter


def test_risk_stops_at_completion_and_failed_job_never_applies_effect(monkeypatch):
    from retorno.config.balance import Balance
    monkeypatch.setattr(Balance, "REPAIR_JOB_FAIL_P_BASE", 0.0)
    state, job = game(p=.2, eta=2, kind=JobType.SELFTEST_REPAIR,
                      params={"repair_amount": .3, "repair_scrap": 0})
    state.ship.systems["engines"].health = .2
    rate = Engine()._emergency_hazard_rate(job)
    job.emergency_hazard_threshold = rate
    run_chunks(state, [10.0])
    assert job.status == JobStatus.FAILED
    assert job.eta_s == pytest.approx(1.0)
    assert state.ship.systems["engines"].health == pytest.approx(.2)
    assert job.emergency_hazard_accumulated == pytest.approx(rate)

    completed, work = game(p=.2, eta=2)
    work.emergency_hazard_threshold = rate * 3
    run_chunks(completed, [10.0])
    assert work.status == JobStatus.COMPLETED
    assert work.emergency_hazard_accumulated == pytest.approx(rate * 2)


def test_zero_certain_and_exact_completion_tie():
    zero, no_risk = game(p=0, eta=2)
    run_chunks(zero, [3.0])
    assert no_risk.status == JobStatus.COMPLETED
    assert no_risk.emergency_hazard_threshold is None
    assert no_risk.emergency_hazard_accumulated == 0

    certain, doomed = game(p=1, eta=2)
    engine = Engine()
    interval, _ = engine._begin_job_interval(certain)
    assert engine._next_job_completion_s(certain, interval) == 0
    engine._advance_job_timers(certain, interval, 0)
    events, _ = engine._resolve_job_interval(certain, interval)
    assert doomed.status == JobStatus.FAILED
    assert doomed.eta_s == 2
    assert [event.type for event in events] == [EventType.JOB_FAILED]

    tied, work = game(p=.2, eta=2)
    work.emergency_hazard_threshold = Engine()._emergency_hazard_rate(work) * 2
    run_chunks(tied, [2])
    assert work.status == JobStatus.FAILED


def test_tiny_nonzero_rate_keeps_a_representable_failure_boundary():
    state, job = game(p=1e-12, eta=2)
    engine = Engine()
    rate = engine._emergency_hazard_rate(job)
    job.emergency_hazard_threshold = rate * .5
    assert engine._next_emergency_failure_s(job) == pytest.approx(.5)
    run_chunks(state, [.25, .25])
    assert job.status == JobStatus.FAILED
    assert job.eta_s == pytest.approx(1.5)


@pytest.mark.parametrize(
    ("failure_ulps", "expected_cut", "expected_status"),
    [(2, 2, JobStatus.FAILED), (4, 4, JobStatus.FAILED),
     (8, None, JobStatus.COMPLETED)],
)
def test_advanced_clock_orders_emergency_failure_against_completion(
        failure_ulps, expected_cut, expected_status):
    state, job = game(p=.03, eta=4 * math.ulp(1e9))
    state.clock.t = 1e9
    engine = Engine()
    unit = math.ulp(state.clock.t)
    rate = engine._emergency_hazard_rate(job)
    job.emergency_hazard_accumulated = 0.0
    job.emergency_hazard_threshold = rate * failure_ulps * unit
    interval, _ = engine._begin_job_interval(state)

    cut = engine._next_emergency_failure_s(job)
    assert cut == (None if expected_cut is None else expected_cut * unit)
    assert engine._next_job_completion_s(state, interval) == min(
        expected_cut or 4, 4) * unit

    duration = min(expected_cut or 4, 4) * unit
    engine._advance_job_timers(state, interval, duration)
    state.clock.t += duration
    events, _ = engine._resolve_job_interval(state, interval)
    assert job.status == expected_status
    assert [event.type for event in events].count(EventType.JOB_FAILED) == (
        expected_status == JobStatus.FAILED)
    if expected_status == JobStatus.COMPLETED:
        assert job.emergency_hazard_accumulated == pytest.approx(rate * 4 * unit)
    else:
        assert job.eta_s == pytest.approx((4 - failure_ulps) * unit)


def test_concurrent_nearby_cuts_preserve_later_emergency_eta_and_effects():
    state, later = game(p=.03, eta=4 * math.ulp(1e9),
                        kind=JobType.SELFTEST_REPAIR,
                        params={"repair_amount": .3})
    state.clock.t = 1e9
    unit = math.ulp(state.clock.t)
    state.ship.systems["engines"].health = .2
    first = Job("J0", JobType.CARGO_AUDIT, JobStatus.RUNNING, unit)
    state.jobs.jobs["J0"] = first
    state.jobs.active_job_ids.insert(0, "J0")
    engine = Engine()
    rate = engine._emergency_hazard_rate(later)
    later.emergency_hazard_threshold = rate * 2 * unit
    scrap_before = state.ship.cargo_scrap
    health_before = state.ship.systems["engines"].health
    rng_before = state.meta.rng_counter

    interval, _ = engine._begin_job_interval(state)
    assert engine._next_job_completion_s(state, interval) == unit
    engine._advance_job_timers(state, interval, unit)
    state.clock.t += unit
    events, finished = engine._resolve_job_interval(state, interval)
    assert finished == ("J0",)
    assert first.status == JobStatus.COMPLETED
    assert later.status == JobStatus.RUNNING
    assert later.eta_s == 3 * unit
    assert later.emergency_hazard_accumulated == rate * unit
    assert engine._next_emergency_failure_s(later) == unit
    assert state.ship.systems["engines"].health == health_before
    assert state.ship.cargo_scrap == scrap_before
    assert state.meta.rng_counter == rng_before
    assert all(event.data.get("job_key") != "J1" for event in events)

    interval, _ = engine._begin_job_interval(state)
    assert engine._next_job_completion_s(state, interval) == unit
    engine._advance_job_timers(state, interval, unit)
    state.clock.t += unit
    events, finished = engine._resolve_job_interval(state, interval)
    assert finished == ("J1",)
    assert later.status == JobStatus.FAILED
    assert later.eta_s == 2 * unit
    assert [event.type for event in events] == [EventType.JOB_FAILED]
    assert state.ship.systems["engines"].health == health_before
    assert state.ship.cargo_scrap == scrap_before


def test_instant_unrelated_job_does_not_complete_or_expose_later_job():
    state, later = game(p=.03, eta=4 * math.ulp(1e9))
    state.clock.t = 1e9
    unit = math.ulp(state.clock.t)
    later.emergency_hazard_threshold = Engine()._emergency_hazard_rate(later) * 2 * unit
    first = Job("J0", JobType.CARGO_AUDIT, JobStatus.RUNNING, 0.0)
    state.jobs.jobs["J0"] = first
    state.jobs.active_job_ids.insert(0, "J0")
    engine = Engine()
    interval, _ = engine._begin_job_interval(state)
    assert engine._next_job_completion_s(state, interval) == 0.0
    engine._advance_job_timers(state, interval, 0.0)
    events, finished = engine._resolve_job_interval(state, interval)
    assert finished == ("J0",)
    assert first.status == JobStatus.COMPLETED
    assert later.status == JobStatus.RUNNING
    assert later.eta_s == 4 * unit
    assert later.emergency_hazard_accumulated == 0.0
    assert all(event.data.get("job_key") != "J1" for event in events)


def test_nearby_job_completes_once_at_its_own_cut():
    state, later = game(p=0.0, eta=4 * math.ulp(1e9),
                        kind=JobType.SELFTEST_REPAIR,
                        params={"repair_amount": .3})
    state.clock.t = 1e9
    unit = math.ulp(state.clock.t)
    state.ship.systems["engines"].health = .2
    first = Job("J0", JobType.CARGO_AUDIT, JobStatus.RUNNING, unit)
    state.jobs.jobs["J0"] = first
    state.jobs.active_job_ids.insert(0, "J0")
    engine = Engine()
    interval, _ = engine._begin_job_interval(state)
    engine._advance_job_timers(state, interval, unit)
    state.clock.t += unit
    engine._resolve_job_interval(state, interval)
    assert later.status == JobStatus.RUNNING
    assert later.eta_s == 3 * unit
    assert state.ship.systems["engines"].health == .2

    interval, _ = engine._begin_job_interval(state)
    assert engine._next_job_completion_s(state, interval) == 3 * unit
    engine._advance_job_timers(state, interval, 3 * unit)
    state.clock.t += 3 * unit
    events, finished = engine._resolve_job_interval(state, interval)
    assert finished == ("J1",)
    assert later.status == JobStatus.COMPLETED
    assert later.eta_s == 0.0
    assert state.ship.systems["engines"].health == pytest.approx(.5)
    assert [event.type for event in events].count(EventType.JOB_COMPLETED) == 1


def test_queued_waiting_cancelled_and_awaiting_confirmation_have_no_exposure():
    state, queued = game(status=JobStatus.QUEUED, owner="worker")
    blocker = Job("J0", JobType.SELFTEST_REPAIR, JobStatus.RUNNING, 20,
                  owner_id="worker", target=TargetRef("ship_system", "engines"))
    state.jobs.jobs["J0"] = blocker
    state.jobs.active_job_ids.insert(0, "J0")
    run_chunks(state, [1])
    assert queued.status == JobStatus.QUEUED
    assert queued.emergency_hazard_threshold is None
    assert queued.emergency_hazard_accumulated == 0

    waiting, work = game(status=JobStatus.QUEUED,
                         params={"awaiting_auto_move_confirmation": True})
    run_chunks(waiting, [1])
    assert work.emergency_hazard_threshold is None
    assert work.emergency_hazard_accumulated == 0
    assert work.eta_s == 10

    cancelled, work = game(status=JobStatus.CANCELLED)
    run_chunks(cancelled, [1])
    assert work.emergency_hazard_threshold is None
    assert work.emergency_hazard_accumulated == 0


def test_save_load_mid_exposure_and_public_jobs_do_not_reveal_hazard(tmp_path, capsys):
    state, job = game(p=.2)
    run_chunks(state, [1.5])
    before = (job.emergency_hazard_threshold, job.emergency_hazard_accumulated)
    assert before[0] is not None and before[1] > 0
    slot = tmp_path / "current.sav"
    save_single_slot(state, slot)
    uninterrupted = deepcopy(state)
    loaded = load_single_slot(slot).state
    restored = loaded.jobs.jobs["J1"]
    assert (restored.emergency_hazard_threshold, restored.emergency_hazard_accumulated) == before
    render_jobs(loaded)
    public = capsys.readouterr().out
    assert str(before[0]) not in public
    assert "hazard" not in public.lower()
    assert "threshold" not in public.lower()
    textual = "\n".join(build_jobs_lines(loaded)).lower()
    assert str(before[0]) not in textual
    assert "hazard" not in textual and "threshold" not in textual
    run_chunks(uninterrupted, [2.0])
    run_chunks(loaded, [2.0])
    resumed = loaded.jobs.jobs["J1"]
    control = uninterrupted.jobs.jobs["J1"]
    assert (resumed.status, resumed.eta_s, resumed.emergency_hazard_accumulated) == (
        control.status, control.eta_s, control.emergency_hazard_accumulated)


def test_physical_failure_forecast_is_read_only_and_direct_overshoot_rolls_back():
    state = public_game()
    engine = Engine()
    engine.apply_action(state, EngineSpeed(.1))
    engine.apply_action(state, Travel("NOMINAL_B"))
    state.jobs.jobs.clear()
    state.jobs.active_job_ids.clear()
    work = Job("J1", JobType.CARGO_AUDIT, JobStatus.RUNNING, 10,
               target=TargetRef("ship_system", "engines"),
               params={"emergency": True}, risk=RiskProfile(p_fail_per_s=.2))
    work.emergency_hazard_threshold = -math.log1p(-.2) * 1.5
    state.jobs.jobs["J1"] = work
    state.jobs.active_job_ids.append("J1")
    before = pickle.dumps(state)
    cut = engine.next_physical_step(state, 3.0)
    assert cut == pytest.approx(1.5)
    assert pickle.dumps(state) == before
    with pytest.raises(RuntimeError, match="unresolved causal boundary"):
        engine.tick(state, 3.0)
    assert pickle.dumps(state) == before
    GameLoop(engine, state).advance_interval(cut)
    assert state.jobs.jobs["J1"].status == JobStatus.FAILED
    assert state.clock.t == pytest.approx(cut)


def test_physical_forecast_of_queued_activation_does_not_persist_threshold():
    state = public_game()
    engine = Engine()
    engine.apply_action(state, EngineSpeed(.1))
    engine.apply_action(state, Travel("NOMINAL_B"))
    work = Job("J1", JobType.CARGO_AUDIT, JobStatus.QUEUED, 10,
               target=TargetRef("ship_system", "engines"),
               params={"emergency": True}, risk=RiskProfile(p_fail_per_s=.01))
    state.jobs.jobs["J1"] = work
    state.jobs.active_job_ids.append("J1")
    before = pickle.dumps(state)
    assert engine.next_physical_step(state, .25) == pytest.approx(.25)
    assert pickle.dumps(state) == before
    assert work.emergency_hazard_threshold is None
    GameLoop(engine, state).advance_interval(.25)
    advanced = state.jobs.jobs["J1"]
    assert advanced.emergency_hazard_threshold is not None
    assert advanced.emergency_hazard_accumulated == pytest.approx(
        -math.log1p(-.01) * .25)


def test_certain_failure_at_physical_activation_does_not_stall_progress():
    state = public_game()
    engine = Engine()
    engine.apply_action(state, EngineSpeed(.1))
    engine.apply_action(state, Travel("NOMINAL_B"))
    work = Job("J1", JobType.CARGO_AUDIT, JobStatus.QUEUED, 10,
               target=TargetRef("ship_system", "engines"),
               params={"emergency": True}, risk=RiskProfile(p_fail_per_s=1.0))
    state.jobs.jobs["J1"] = work
    state.jobs.active_job_ids.append("J1")
    events = GameLoop(engine, state).advance_interval(.25)
    assert state.clock.t == pytest.approx(.25)
    assert state.jobs.jobs["J1"].status == JobStatus.FAILED
    assert [event.type for event in events].count(EventType.JOB_FAILED) == 1


def test_emergency_failure_consequences_preserve_drone_damage_and_god_mode():
    base, job = game(p=1, eta=3, owner="D1")
    base.ship.drones["D1"].status = DroneStatus.DEPLOYED
    base.ship.drones["D1"].integrity = .8
    normal, god = deepcopy(base), deepcopy(base)
    god.os.set_debug(True)
    god.os.debug_god_enabled = True
    for state in (normal, god):
        work = state.jobs.jobs["J1"]
        work.emergency_hazard_threshold = .1
        work.emergency_hazard_accumulated = .1
        result = Engine()._maybe_fail_emergency_job(state, work)
        assert result is not None and result.type == EventType.JOB_FAILED
        assert work.status == JobStatus.FAILED
        assert Engine()._maybe_fail_emergency_job(state, work) is None
    assert normal.ship.drones["D1"].status == DroneStatus.DISABLED
    assert normal.ship.drones["D1"].integrity == pytest.approx(.55)
    assert god.ship.drones["D1"].status == DroneStatus.DEPLOYED
    assert god.ship.drones["D1"].integrity == pytest.approx(.8)
