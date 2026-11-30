"""Transactions for the internal ordinary causal coordinator (TEMP-01B2C)."""

from copy import deepcopy
import math
import pickle

import pytest

from retorno.bootstrap import create_initial_state_sandbox
from retorno.core.engine import Engine, _OrdinaryCausalLeg
from retorno.core.gamestate import ClockState
from retorno.core.nav_coordinator import select_duration_boundary
from retorno.io.save_load import load_single_slot, save_single_slot
from retorno.model.events import EventType, Severity, SourceRef
from retorno.model.jobs import JobStatus, RiskProfile
from retorno.worldgen.manifest import _RULES_KEY_SCOPE
from tests.temporal_ordinary_probe import base_state, job
from tests.test_temp_01b2b import local_arrival, timeline


def snapshot(state):
    return pickle.dumps(state, protocol=pickle.HIGHEST_PROTOCOL)


def run(state, duration=10.0):
    return Engine()._advance_ordinary_causal_interval(state, duration)


def test_four_probe_scenarios_commit_all_causal_legs():
    rest = base_state()
    job(rest, "J1", 2.0)
    result = run(rest)
    assert (result.advanced_s, result.remaining_s, result.blocked_reason) == (10.0, 0.0, None)
    assert timeline(result.events) == [(EventType.JOB_COMPLETED, 2, "J1")]

    arrival = base_state()
    local_arrival(arrival)
    job(arrival, "J1", 2.0)
    result = run(arrival)
    assert timeline(result.events) == [
        (EventType.JOB_COMPLETED, 2, "J1"), (EventType.ARRIVED, 5, None)]

    electrical = base_state()
    job(electrical, "J1", 2.0, draw=36.0)
    result = run(electrical)
    assert result.blocked_reason is None
    assert electrical.ship.power.e_batt_kwh == pytest.approx(49.98)

    queue = base_state()
    job(queue, "J1", 2.0, owner="same")
    job(queue, "J2", 4.0, status=JobStatus.QUEUED, owner="same")
    result = run(queue)
    assert timeline(result.events) == [
        (EventType.JOB_COMPLETED, 2, "J1"),
        (EventType.JOB_COMPLETED, 6, "J2"),
    ]


@pytest.mark.parametrize("phase", ["_begin_job_interval", "_integrate_ordinary_causal_duration_stage",
                                   "_resolve_job_interval", "_commit_physical_state"])
def test_first_leg_failure_discards_every_state_and_rule_scope(monkeypatch, phase):
    state = base_state()
    job(state, "J1", 2.0)
    before = snapshot(state)
    owners = tuple(getattr(state, name) for name in ("clock", "ship", "jobs", "world", "events", "meta"))
    engine = Engine()

    def fail(candidate, *args, **kwargs):
        candidate.ship.cargo_scrap += 7
        candidate.meta.rng_counter += 1
        candidate.world.generated_sectors.add("S+999_+999_+999")
        candidate.world.known_nodes.add("UNCOMMITTED_NODE")
        event = engine._make_event(candidate, EventType.JOB_FAILED, Severity.WARN,
                                   SourceRef("ship", candidate.ship.ship_id), "uncommitted")
        engine._record_event(candidate.events, event)
        _RULES_KEY_SCOPE.get()["test"] = "uncommitted"
        raise RuntimeError("injected failure")

    if phase == "_commit_physical_state":
        def fail_commit(target, candidate):
            fail(candidate)
        monkeypatch.setattr(engine, phase, fail_commit)
    else:
        monkeypatch.setattr(engine, phase, fail)
    result = engine._advance_ordinary_causal_interval(state, 10.0)
    assert (result.advanced_s, result.remaining_s, result.events) == (0.0, 10.0, ())
    assert "injected failure" in result.blocked_reason
    assert snapshot(state) == before
    assert all(getattr(state, name) is owner for name, owner in zip(
        ("clock", "ship", "jobs", "world", "events", "meta"), owners))
    assert _RULES_KEY_SCOPE.get() is None


def test_later_failure_keeps_prior_leg_and_retry_does_not_repeat_effects(monkeypatch):
    state = base_state()
    job(state, "J1", 2.0, draw=36.0)
    expected = deepcopy(state)
    first_only = run(expected, 2.0)
    assert first_only.blocked_reason is None
    engine = Engine()
    original = engine._advance_ordinary_causal_candidate

    def fail_second(candidate, horizon, **kwargs):
        leg = original(candidate, horizon, **kwargs)
        if candidate.clock.t > 2.0:
            candidate.ship.cargo_scrap += 99
            candidate.meta.rng_counter += 1
            candidate.events.next_event_seq += 1
            raise RuntimeError("second leg failed")
        return leg

    monkeypatch.setattr(engine, "_advance_ordinary_causal_candidate", fail_second)
    result = engine._advance_ordinary_causal_interval(state, 10.0)
    assert (result.advanced_s, result.remaining_s) == (2.0, 8.0)
    assert "second leg failed" in result.blocked_reason
    assert state.clock.t == expected.clock.t == 2.0
    assert state.jobs.jobs["J1"].status == JobStatus.COMPLETED
    assert state.ship.power.e_batt_kwh == expected.ship.power.e_batt_kwh
    assert state.meta.rng_counter == expected.meta.rng_counter
    assert result.events == first_only.events
    monkeypatch.setattr(engine, "_advance_ordinary_causal_candidate", original)
    resumed = engine._advance_ordinary_causal_interval(state, result.remaining_s)
    assert resumed.blocked_reason is None
    assert resumed.events == ()
    assert state.ship.power.e_batt_kwh == pytest.approx(49.98)
    assert [e.type for e in state.events.recent].count(EventType.JOB_COMPLETED) == 1


def test_partial_publication_failure_restores_stable_owners(monkeypatch):
    state = base_state()
    before = snapshot(state)
    owners = (state.clock, state.ship, state.events, state.world)
    original_setattr = ClockState.__setattr__
    raised = False

    def fail_once(owner, name, value):
        nonlocal raised
        if owner is state.clock and name == "ship_elapsed_s" and not raised:
            raised = True
            raise RuntimeError("publication failed after first field")
        original_setattr(owner, name, value)

    monkeypatch.setattr(ClockState, "__setattr__", fail_once)
    result = run(state, 1.0)
    assert raised and "publication failed" in result.blocked_reason
    assert result.advanced_s == 0.0 and result.events == ()
    assert snapshot(state) == before
    assert (state.clock, state.ship, state.events, state.world) == owners


def test_zero_eta_is_committed_without_clock_advance_and_queue_can_continue():
    state = base_state()
    job(state, "J1", 0.0, owner="same")
    job(state, "J2", 2.0, status=JobStatus.QUEUED, owner="same")
    result = run(state, 0.0)
    assert (result.advanced_s, result.remaining_s, result.blocked_reason) == (0.0, 0.0, None)
    assert state.jobs.jobs["J1"].status == JobStatus.COMPLETED
    assert state.jobs.jobs["J2"].status == JobStatus.RUNNING
    assert state.clock.t == 0.0
    resumed = run(state, 2.0)
    assert resumed.blocked_reason is None
    assert state.jobs.jobs["J2"].status == JobStatus.COMPLETED


def test_internal_and_returned_events_publish_once_in_generation_order(monkeypatch):
    state = base_state()
    engine = Engine()

    def synthetic(candidate, horizon, **kwargs):
        first = engine._make_event(candidate, EventType.JOB_COMPLETED, Severity.INFO,
                                   SourceRef("ship", candidate.ship.ship_id), "first")
        second = engine._make_event(candidate, EventType.JOB_FAILED, Severity.WARN,
                                    SourceRef("ship", candidate.ship.ship_id), "second")
        engine._record_event(candidate.events, second)
        candidate.clock.t += horizon
        selection = select_duration_boundary(0.0, 0.0, horizon, ())
        return _OrdinaryCausalLeg(selection, (first, second))

    monkeypatch.setattr(engine, "_advance_ordinary_causal_candidate", synthetic)
    result = engine._advance_ordinary_causal_interval(state, 1.0)
    assert [e.message for e in result.events] == ["first", "second"]
    assert [e.message for e in state.events.recent[-2:]] == ["first", "second"]
    assert len({e.event_id for e in state.events.recent}) == len(state.events.recent)


def test_partial_save_load_resumes_at_committed_boundary(tmp_path, monkeypatch):
    state = base_state()
    job(state, "J1", 2.0)
    engine = Engine()
    original = engine._advance_ordinary_causal_candidate

    def fail_second(candidate, horizon, **kwargs):
        if candidate.clock.t == 2.0:
            raise RuntimeError("stop")
        return original(candidate, horizon, **kwargs)

    monkeypatch.setattr(engine, "_advance_ordinary_causal_candidate", fail_second)
    partial = engine._advance_ordinary_causal_interval(state, 10.0)
    assert (partial.advanced_s, partial.remaining_s) == (2.0, 8.0)
    slot = tmp_path / "b2c.sav"
    save_single_slot(state, slot)
    restored = load_single_slot(slot).state
    assert restored.clock.t == 2.0
    assert restored.jobs.jobs["J1"].status == JobStatus.COMPLETED
    resumed = run(restored, partial.remaining_s)
    assert resumed.blocked_reason is None
    assert restored.clock.t == 10.0


def test_subresolution_request_blocks_without_progress():
    state = base_state()
    state.clock.t = 1e9
    requested = math.ulp(state.clock.t) / 4
    before = snapshot(state)
    result = run(state, requested)
    assert result.advanced_s == 0.0 and result.remaining_s == requested
    assert "resolution" in result.blocked_reason
    assert snapshot(state) == before


def test_new_game_initial_narrative_opportunity_can_commit():
    state = create_initial_state_sandbox(seed=1810)
    before_seq = state.world.lore_placements.eval_seq
    result = run(state, 1.0)
    assert result.advanced_s == 1.0 and result.remaining_s == 0.0
    assert result.blocked_reason is None
    assert state.world.lore_placements.eval_seq == before_seq + 1


@pytest.mark.parametrize("eta,expected", [
    (2.0, [EventType.JOB_COMPLETED, EventType.ARRIVED]),
    (5.0, [EventType.ARRIVED, EventType.JOB_COMPLETED]),
    (8.0, [EventType.ARRIVED, EventType.JOB_COMPLETED]),
])
def test_arrival_and_job_order_across_transaction_boundaries(eta, expected):
    state = base_state()
    local_arrival(state)
    job(state, "J1", eta)
    result = run(state)
    assert result.blocked_reason is None
    assert [kind for kind, _, _ in timeline(result.events)] == expected


@pytest.mark.parametrize("failure_s,expected", [
    (1.0, JobStatus.FAILED), (2.0, JobStatus.FAILED),
    (3.0, JobStatus.COMPLETED),
])
def test_emergency_failure_forecast_matches_committed_outcome(failure_s, expected):
    state = base_state()
    work = job(state, "J1", 2.0)
    work.params["emergency"] = True
    work.risk = RiskProfile(p_fail_per_s=.03)
    work.emergency_hazard_threshold = Engine()._emergency_hazard_rate(work) * failure_s
    result = run(state, 4.0)
    assert result.blocked_reason is None
    assert state.jobs.jobs["J1"].status == expected
    assert len([e for e in result.events if e.type in {EventType.JOB_FAILED, EventType.JOB_COMPLETED}]) == 1


def test_passive_repair_and_rng_match_long_and_split_requests():
    source = base_state(keep_drone=True)
    source.ship.drones["D1"].integrity = 0.0
    source.ship.drones["D1"].battery = 1.0
    source.ship.cargo_scrap = 100
    job(source, "J1", 2.0)
    long = deepcopy(source)
    short = deepcopy(source)
    assert run(long).blocked_reason is None
    for _ in range(10):
        assert run(short, 1.0).blocked_reason is None
    assert long.ship.drones["D1"].integrity == short.ship.drones["D1"].integrity
    assert long.ship.drones["D1"].passive_repair_progress_s == short.ship.drones["D1"].passive_repair_progress_s
    assert long.ship.cargo_scrap == short.ship.cargo_scrap
    assert long.meta.rng_counter == short.meta.rng_counter


def test_near_ulps_preserve_positive_eta_and_committed_partial_progress():
    state = base_state()
    state.clock.t = state.clock.ship_elapsed_s = 1e9
    state.world.lore_placements.next_non_forced_eval_t = 1e9 + 100.0
    u = math.ulp(state.clock.t)
    job(state, "A", u)
    job(state, "B", 4 * u)
    first = run(state, u)
    assert first.blocked_reason is None and first.advanced_s == u
    assert state.jobs.jobs["B"].status == JobStatus.RUNNING
    assert state.jobs.jobs["B"].eta_s == 3 * u
    second = run(state, 3 * u)
    assert second.blocked_reason is None
    assert state.jobs.jobs["B"].status == JobStatus.COMPLETED


def test_unreachable_positive_job_cut_is_not_completed_early():
    state = base_state()
    state.clock.t = state.clock.ship_elapsed_s = 1e9
    state.world.lore_placements.next_non_forced_eval_t = 1e9 + 100.0
    work = job(state, "J1", math.ulp(state.clock.t) / 4)
    before = snapshot(state)
    result = run(state, 4 * math.ulp(state.clock.t))
    assert result.advanced_s == 0.0 and result.blocked_reason is not None
    assert work.status == JobStatus.RUNNING and work.eta_s > 0.0
    assert snapshot(state) == before


def test_zero_time_candidate_without_transition_blocks_without_loop(monkeypatch):
    state = base_state()
    before = snapshot(state)
    engine = Engine()

    def empty_zero(candidate, horizon, **kwargs):
        selection = select_duration_boundary(
            candidate.clock.t, candidate.clock.ship_elapsed_s, 0.0, ())
        return _OrdinaryCausalLeg(selection, ())

    monkeypatch.setattr(engine, "_advance_ordinary_causal_candidate", empty_zero)
    result = engine._advance_ordinary_causal_interval(state, 10.0)
    assert (result.advanced_s, result.remaining_s, result.events) == (0.0, 10.0, ())
    assert "no progress" in result.blocked_reason
    assert snapshot(state) == before


def test_outer_opportunities_are_not_multiplied_by_legs(monkeypatch):
    state = base_state()
    job(state, "J1", 2.0)

    import retorno.core.engine as engine_module
    original_lore = engine_module.run_lore_scheduler_tick
    original_radio = engine_module.retry_radio_opportunities
    calls = {"lore": 0, "radio": 0}

    def lore(*args, **kwargs):
        calls["lore"] += 1
        return original_lore(*args, **kwargs)

    def radio(*args, **kwargs):
        calls["radio"] += 1
        return original_radio(*args, **kwargs)

    monkeypatch.setattr(engine_module, "run_lore_scheduler_tick", lore)
    monkeypatch.setattr(engine_module, "retry_radio_opportunities", radio)
    result = run(state)
    assert result.blocked_reason is None
    assert len(timeline(result.events)) == 1
    assert calls == {"lore": 1, "radio": 1}
