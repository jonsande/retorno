"""Semantic narrative, radio and recovery opportunities on internal B2D1 legs."""

from copy import deepcopy
from types import SimpleNamespace
import pickle

import pytest

from retorno.bootstrap import create_initial_state_sandbox
from retorno.core.engine import Engine
from retorno.model.events import EventType, Severity, SourceRef
from retorno.model.jobs import JobStatus
from tests.temporal_ordinary_probe import base_state, job
from tests.test_temp_01b2b import local_arrival, timeline


def run(state, duration=10.0):
    return Engine()._advance_ordinary_causal_interval(state, duration)


def snapshot(state):
    return pickle.dumps(state, protocol=pickle.HIGHEST_PROTOCOL)


def test_initial_due_narrative_is_one_periodic_opportunity(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    state.world.lore_placements.next_non_forced_eval_t = 0.0
    before = state.world.lore_placements.eval_seq
    calls = []
    original = engine_module.run_lore_scheduler_tick

    def observed(candidate, **flags):
        calls.append((candidate.clock.t, flags))
        return original(candidate, **flags)

    monkeypatch.setattr(engine_module, "run_lore_scheduler_tick", observed)
    job(state, "J1", 2.0)
    result = run(state)
    assert result.blocked_reason is None
    assert state.world.lore_placements.eval_seq == before + 1
    assert calls == [(0.0, {"evaluate_forced": False}),
                     (10.0, {"evaluate_non_forced": False})]


def test_scheduled_narrative_cut_is_exact_and_not_repeated_by_job_cut(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    state.world.lore_placements.next_non_forced_eval_t = 3.0
    job(state, "J1", 2.0)
    observed = []
    original = engine_module.run_lore_scheduler_tick

    def lore(candidate, **flags):
        observed.append((candidate.clock.t, flags))
        return original(candidate, **flags)

    monkeypatch.setattr(engine_module, "run_lore_scheduler_tick", lore)
    result = run(state)
    assert result.blocked_reason is None
    assert observed == [(3.0, {"evaluate_forced": False}),
                        (10.0, {"evaluate_non_forced": False})]
    assert timeline(result.events) == [(EventType.JOB_COMPLETED, 2, "J1")]


def test_arrival_work_and_narrative_tie_preserves_semantic_order(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    local_arrival(state, 2.0)
    job(state, "J1", 2.0)
    state.world.lore_placements.next_non_forced_eval_t = 2.0
    order = []
    original_lore = engine_module.run_lore_scheduler_tick
    original_arrival = engine_module.ensure_exploration_recovery

    def lore(candidate, **flags):
        order.append(("lore", candidate.clock.t))
        return original_lore(candidate, **flags)

    def arrival(candidate, trigger):
        order.append(("arrival_recovery", candidate.clock.t))
        return original_arrival(candidate, trigger)

    monkeypatch.setattr(engine_module, "run_lore_scheduler_tick", lore)
    monkeypatch.setattr(engine_module, "ensure_exploration_recovery", arrival)
    result = run(state)
    assert result.blocked_reason is None
    assert timeline(result.events)[:2] == [
        (EventType.ARRIVED, 2, None), (EventType.JOB_COMPLETED, 2, "J1")]
    assert order[:2] == [("lore", 2.0), ("arrival_recovery", 2.0)]
    assert len([item for item in order if item[0] == "arrival_recovery"]) == 1


def test_extra_job_cut_does_not_multiply_lore_radio_or_general_recovery(monkeypatch):
    import retorno.core.engine as engine_module
    import retorno.core.structural_recovery as structural
    calls = []
    original_lore = engine_module.run_lore_scheduler_tick
    original_radio = engine_module.retry_radio_opportunities
    original_recovery = structural.advance_recovery_plans

    def lore(candidate, **flags):
        calls.append(("lore", candidate.clock.t, flags))
        return original_lore(candidate, **flags)

    def radio(candidate):
        calls.append(("radio", candidate.clock.t))
        return original_radio(candidate)

    def recovery(candidate):
        calls.append(("recovery", candidate.clock.t))
        return original_recovery(candidate)

    monkeypatch.setattr(engine_module, "run_lore_scheduler_tick", lore)
    monkeypatch.setattr(engine_module, "retry_radio_opportunities", radio)
    monkeypatch.setattr(structural, "advance_recovery_plans", recovery)
    control = base_state()
    with_job = deepcopy(control)
    job(with_job, "J1", 2.0)
    assert run(control).blocked_reason is None
    without_calls = list(calls)
    calls.clear()
    assert run(with_job).blocked_reason is None
    assert calls == without_calls == [
        ("lore", 10.0, {"evaluate_non_forced": False}),
        ("recovery", 10.0), ("radio", 10.0)]


def test_real_pending_local_radio_retries_once_at_outer_endpoint():
    from retorno.core.communications import prepare_radio_opportunity
    state = base_state()
    state.ship.systems["comms"].service.is_running = True
    key = "b2d1:local"
    prepare_radio_opportunity(
        state, key, "station_broadcast", {"en": "hello", "es": "hola"},
        node_id=state.world.current_node_id, trigger="passive_listen")
    job(state, "J1", 2.0)
    result = run(state)
    assert result.blocked_reason is None
    received = [event for event in result.events if event.type == EventType.BROADCAST_RECEIVED]
    assert len(received) == 1 and received[0].t == 10
    assert state.world.radio_opportunities[key].status == "received"
    assert len([event for event in state.events.recent if event.type == EventType.BROADCAST_RECEIVED]) == 1


def test_general_recovery_plan_is_advanced_once_after_job_cuts(monkeypatch):
    import retorno.core.structural_recovery as structural
    state = base_state()
    state.world.recovery_plans["synthetic"] = SimpleNamespace(status="active", stage=0)
    job(state, "J1", 2.0)
    calls = []

    def advance(candidate):
        calls.append(candidate.clock.t)
        candidate.world.recovery_plans["synthetic"].stage += 1

    monkeypatch.setattr(structural, "advance_recovery_plans", advance)
    result = run(state)
    assert result.blocked_reason is None
    assert calls == [10.0]
    assert state.world.recovery_plans["synthetic"].stage == 1


def test_known_emission_window_start_is_a_causal_cut(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    opportunity = SimpleNamespace(status="pending", emitter=object(), emission=object())
    state.world.radio_opportunities["known"] = opportunity
    monkeypatch.setattr(engine_module, "radio_block_reason",
                        lambda state, opportunity=None: (
                            "signal_not_arrived" if state.clock.t < 2.0 else
                            ("signal_passed" if state.clock.t >= 4.0 else None))
                        if opportunity else None)
    monkeypatch.setattr(engine_module, "radio_link_metrics", lambda *args: {
        "arrival_start_t": 2.0, "arrival_end_t": 4.0})
    monkeypatch.setattr(engine_module, "retry_radio_opportunities", lambda state: [])
    captured = []

    def capture(candidate, current):
        captured.append(candidate.clock.t)
        current.status = "received"
        return Engine()._make_event(candidate, EventType.SIGNAL_CAPTURED, Severity.INFO,
                                    SourceRef("ship_system", "comms"), "captured")

    monkeypatch.setattr(engine_module, "capture_radio_opportunity", capture)
    result = run(state)
    assert result.blocked_reason is None
    assert captured == [2.0]
    assert [(event.type, event.t) for event in result.events] == [(EventType.SIGNAL_CAPTURED, 2)]


def test_unreceivable_known_emission_does_not_add_a_cut(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    state.world.radio_opportunities["known"] = SimpleNamespace(
        status="pending", emitter=object(), emission=object())
    monkeypatch.setattr(engine_module, "radio_block_reason",
                        lambda state, opportunity=None: "outside_radio_range" if opportunity else None)
    monkeypatch.setattr(engine_module, "radio_link_metrics", lambda *args: {
        "arrival_start_t": 2.0, "arrival_end_t": 4.0})
    interval, _ = Engine()._begin_job_interval(state)
    selection = Engine()._select_ordinary_boundary(
        state, 10.0, interval, coordinate_opportunities=True)
    assert selection.advance_galactic_s == 10.0
    assert all(not cause.limit.kind.startswith("radio_window_start:")
               for cause in selection.causes)


def test_unforecast_radio_receiver_change_blocks_the_candidate(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    state.world.radio_opportunities["known"] = SimpleNamespace(
        status="pending", emitter=object(), emission=object())
    before = snapshot(state)
    monkeypatch.setattr(engine_module, "radio_block_reason",
                        lambda candidate, opportunity=None: (
                            "signal_not_arrived" if opportunity else None)
                        if candidate.clock.t == 0.0 else "receiver_changed")
    monkeypatch.setattr(engine_module, "radio_link_metrics", lambda *args: {
        "arrival_start_t": 100.0, "arrival_end_t": 200.0})
    result = run(state, 1.0)
    assert result.advanced_s == 0.0
    assert "radio receiver regime changed" in result.blocked_reason
    assert snapshot(state) == before


@pytest.mark.parametrize("unblock_at,received", [(2.0, True), (5.0, False)])
def test_content_gate_change_retries_only_while_window_open(monkeypatch, unblock_at, received):
    import retorno.core.engine as engine_module
    state = base_state()
    job(state, "UNLOCK", unblock_at)
    opportunity = SimpleNamespace(status="pending", emitter=object(), emission=object())
    state.world.radio_opportunities["known"] = opportunity
    attempts = []
    searches = []

    def reason(candidate, current=None):
        if current is None:
            return None
        if candidate.clock.t >= 4.0:
            return "signal_passed"
        return (None if candidate.jobs.jobs["UNLOCK"].status == JobStatus.COMPLETED
                else "source_unavailable")

    def capture(candidate, current):
        attempts.append(candidate.clock.t)
        current.status = "received"
        return Engine()._make_event(candidate, EventType.SIGNAL_CAPTURED, Severity.INFO,
                                    SourceRef("ship_system", "comms"), "received")

    monkeypatch.setattr(engine_module, "radio_block_reason", reason)
    monkeypatch.setattr(engine_module, "capture_radio_opportunity", capture)
    monkeypatch.setattr(engine_module, "retry_radio_opportunities",
                        lambda candidate: searches.append(candidate.clock.t) or [])
    result = run(state, 6.0)
    assert result.blocked_reason is None
    assert attempts == ([2.0] if received else [])
    assert state.world.radio_opportunities["known"].status == ("received" if received else "pending")
    assert searches == [6.0]  # The job cut does not spend another search page.


def test_unchanged_effective_admission_does_not_retry_a_rejected_capture(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    state.world.radio_opportunities["known"] = SimpleNamespace(
        status="pending", emitter=object(), emission=object())
    attempts = []
    monkeypatch.setattr(engine_module, "radio_block_reason", lambda candidate, current=None: None)
    monkeypatch.setattr(engine_module, "capture_radio_opportunity",
                        lambda candidate, current: attempts.append(candidate.clock.t) or None)
    engine = Engine()
    signature, events, attempted = engine._capture_ordinary_known_radio(state, None)
    assert attempted and events == [] and attempts == [0.0]
    again, events, attempted = engine._capture_ordinary_known_radio(state, signature)
    assert again == signature and not attempted and events == [] and attempts == [0.0]


def test_one_reception_unblocks_earlier_sorted_emission_at_same_instant(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    state.world.radio_opportunities["a_locked"] = SimpleNamespace(
        status="pending", emitter=object(), emission=object(), name="a_locked")
    state.world.radio_opportunities["z_key"] = SimpleNamespace(
        status="pending", emitter=object(), emission=object(), name="z_key")
    calls = []

    def reason(candidate, current=None):
        if current is None:
            return None
        if current.name == "a_locked" and candidate.world.radio_opportunities["z_key"].status == "pending":
            return "source_unavailable"
        return None

    def capture(candidate, current):
        calls.append(current.name)
        current.status = "received"
        return Engine()._make_event(candidate, EventType.SIGNAL_CAPTURED, Severity.INFO,
                                    SourceRef("ship_system", "comms"), current.name)

    monkeypatch.setattr(engine_module, "radio_block_reason", reason)
    monkeypatch.setattr(engine_module, "capture_radio_opportunity", capture)
    monkeypatch.setattr(engine_module, "retry_radio_opportunities", lambda candidate: [])
    result = run(state, 1.0)
    assert result.blocked_reason is None
    assert calls == ["z_key", "a_locked"]
    assert [event.message for event in result.events] == calls
    assert all(op.status == "received" for op in state.world.radio_opportunities.values())


def test_no_event_radio_change_reselects_job_cut(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    job(state, "J1", 5.0)
    state.world.radio_opportunities["known"] = SimpleNamespace(
        status="pending", emitter=object(), emission=object())
    monkeypatch.setattr(engine_module, "radio_block_reason", lambda candidate, current=None: None)
    monkeypatch.setattr(engine_module, "retry_radio_opportunities", lambda candidate: [])

    def capture(candidate, current):
        current.status = "received"
        candidate.jobs.jobs["J1"].eta_s = 1.0
        return None

    monkeypatch.setattr(engine_module, "capture_radio_opportunity", capture)
    result = run(state, 5.0)
    assert result.blocked_reason is None
    assert timeline(result.events) == [(EventType.JOB_COMPLETED, 1, "J1")]
    assert state.clock.t == 5.0


def test_eventless_arrival_recovery_reselects_job_cut(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    local_arrival(state, 0.0)
    job(state, "J1", 5.0)

    def recovery(candidate, trigger):
        assert trigger == "arrival"
        candidate.jobs.jobs["J1"].eta_s = 1.0
        return []

    monkeypatch.setattr(engine_module, "ensure_exploration_recovery", recovery)
    result = run(state, 5.0)
    assert result.blocked_reason is None
    assert timeline(result.events) == [(EventType.ARRIVED, 0, None),
                                       (EventType.JOB_COMPLETED, 1, "J1")]


def test_known_reception_failure_rolls_back_leg_and_resume_captures_once(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    job(state, "EARLY", 1.0)
    job(state, "UNLOCK", 2.0)
    state.world.radio_opportunities["known"] = SimpleNamespace(
        status="pending", emitter=object(), emission=object())
    attempts = []

    def reason(candidate, current=None):
        if current is None:
            return None
        return (None if candidate.jobs.jobs["UNLOCK"].status == JobStatus.COMPLETED
                else "source_unavailable")

    def capture(candidate, current):
        attempts.append(candidate.clock.t)
        current.status = "received"
        if len(attempts) == 1:
            candidate.world.known_nodes.add("UNCOMMITTED_HIDDEN")
            raise RuntimeError("capture failed")
        return Engine()._make_event(candidate, EventType.SIGNAL_CAPTURED, Severity.INFO,
                                    SourceRef("ship_system", "comms"), "received")

    monkeypatch.setattr(engine_module, "radio_block_reason", reason)
    monkeypatch.setattr(engine_module, "capture_radio_opportunity", capture)
    monkeypatch.setattr(engine_module, "retry_radio_opportunities", lambda candidate: [])
    first = run(state, 4.0)
    assert first.advanced_s == 1.0 and first.remaining_s == 3.0
    assert "capture failed" in first.blocked_reason
    assert state.clock.t == 1.0
    assert state.world.radio_opportunities["known"].status == "pending"
    assert "UNCOMMITTED_HIDDEN" not in state.world.known_nodes
    assert state.jobs.jobs["EARLY"].status == JobStatus.COMPLETED
    assert state.jobs.jobs["UNLOCK"].status == JobStatus.RUNNING
    resumed = run(state, first.remaining_s)
    assert resumed.blocked_reason is None and state.clock.t == 4.0
    assert attempts == [2.0, 2.0]
    assert state.world.radio_opportunities["known"].status == "received"
    assert len([event for event in state.events.recent if event.type == EventType.SIGNAL_CAPTURED]) == 1
    assert len([event for event in state.events.recent if event.type == EventType.JOB_COMPLETED]) == 2


def test_more_than_recent_capacity_of_internal_events_are_returned(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    producer = Engine()

    def radio(candidate):
        for index in range(60):
            event = producer._make_event(
                candidate, EventType.SIGNAL_CAPTURED, Severity.INFO,
                SourceRef("ship_system", "comms"), f"signal {index}")
            producer._record_event(candidate.events, event)
        return []

    monkeypatch.setattr(engine_module, "retry_radio_opportunities", radio)
    result = run(state, 1.0)
    assert result.blocked_reason is None
    assert len(result.events) == 60
    assert [event.message for event in result.events] == [f"signal {index}" for index in range(60)]
    assert len(state.events.recent) == 50
    assert len({event.event_id for event in result.events}) == 60


def test_failed_narrative_opportunity_rolls_back_its_leg_and_retains_prior_cut(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    job(state, "J1", 1.0)
    state.world.lore_placements.next_non_forced_eval_t = 2.0
    original = engine_module.run_lore_scheduler_tick

    def fail(candidate, **flags):
        if candidate.clock.t == 2.0:
            candidate.world.known_nodes.add("HIDDEN_UNCOMMITTED")
            candidate.meta.rng_counter += 1
            raise RuntimeError("narrative failed")
        return original(candidate, **flags)

    monkeypatch.setattr(engine_module, "run_lore_scheduler_tick", fail)
    result = run(state)
    assert (result.advanced_s, result.remaining_s) == (1.0, 9.0)
    assert "narrative failed" in result.blocked_reason
    assert state.clock.t == 1.0 and "HIDDEN_UNCOMMITTED" not in state.world.known_nodes
    assert state.jobs.jobs["J1"].status == JobStatus.COMPLETED
    assert state.world.lore_placements.next_non_forced_eval_t == 2.0
    monkeypatch.setattr(engine_module, "run_lore_scheduler_tick", original)
    resumed = run(state, result.remaining_s)
    assert resumed.blocked_reason is None and state.clock.t == 10.0
    assert state.world.lore_placements.eval_seq == 1
    assert len([event for event in state.events.recent if event.type == EventType.JOB_COMPLETED]) == 1


def test_failed_radio_retry_does_not_publish_content_knowledge_or_rng(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    before = snapshot(state)
    producer = Engine()

    def fail(candidate):
        candidate.world.known_nodes.add("HIDDEN_UNCOMMITTED")
        candidate.meta.rng_counter += 1
        event = producer._make_event(candidate, EventType.SIGNAL_CAPTURED, Severity.INFO,
                                     SourceRef("ship_system", "comms"), "uncommitted")
        producer._record_event(candidate.events, event)
        raise RuntimeError("radio failed")

    monkeypatch.setattr(engine_module, "retry_radio_opportunities", fail)
    result = run(state, 1.0)
    assert result.advanced_s == 0.0 and result.remaining_s == 1.0
    assert "radio failed" in result.blocked_reason and result.events == ()
    assert snapshot(state) == before


def test_failed_general_recovery_discards_the_candidate(monkeypatch):
    import retorno.core.structural_recovery as structural
    state = base_state()
    state.world.recovery_plans["synthetic"] = SimpleNamespace(status="active", stage=0)
    before = snapshot(state)

    def fail(candidate):
        candidate.world.recovery_plans["synthetic"].stage = 1
        candidate.world.known_nodes.add("HIDDEN_UNCOMMITTED")
        raise RuntimeError("recovery failed")

    monkeypatch.setattr(structural, "advance_recovery_plans", fail)
    result = run(state, 1.0)
    assert result.advanced_s == 0.0 and result.events == ()
    assert "recovery failed" in result.blocked_reason
    assert snapshot(state) == before


def test_resume_after_confirmed_narrative_cut_does_not_repeat_it(monkeypatch):
    engine = Engine()
    state = base_state()
    state.world.lore_placements.next_non_forced_eval_t = 2.0
    job(state, "J1", 3.0)
    original = engine._advance_ordinary_causal_candidate

    def fail_after_narrative(candidate, horizon, **kwargs):
        if candidate.clock.t == 2.0:
            raise RuntimeError("later leg failed")
        return original(candidate, horizon, **kwargs)

    monkeypatch.setattr(engine, "_advance_ordinary_causal_candidate", fail_after_narrative)
    partial = engine._advance_ordinary_causal_interval(state, 10.0)
    assert partial.advanced_s == 2.0 and partial.remaining_s == 8.0
    assert state.world.lore_placements.eval_seq == 1
    monkeypatch.setattr(engine, "_advance_ordinary_causal_candidate", original)
    resumed = engine._advance_ordinary_causal_interval(state, partial.remaining_s)
    assert resumed.blocked_reason is None and state.clock.t == 10.0
    assert state.world.lore_placements.eval_seq == 1


def test_hidden_world_variation_does_not_change_public_result():
    from retorno.model.world import SpaceNode
    a = base_state()
    b = deepcopy(a)
    b.world.space.nodes["UNSEEN_B2D1"] = SpaceNode(
        "UNSEEN_B2D1", "Unseen", "station", x_ly=200.0, y_ly=200.0, z_ly=0.0)
    job(a, "J1", 2.0)
    job(b, "J1", 2.0)
    result_a = run(a)
    result_b = run(b)
    assert result_a.blocked_reason == result_b.blocked_reason is None
    assert [(event.type, event.message) for event in result_a.events] == [
        (event.type, event.message) for event in result_b.events]
    assert a.world.known_nodes == b.world.known_nodes
    assert "UNSEEN_B2D1" not in b.world.known_nodes


def test_unsimplified_new_game_advances_without_a_known_opportunity_block():
    state = create_initial_state_sandbox(seed=1810)
    result = run(state, 30.0)
    assert result.blocked_reason is None
    assert result.advanced_s == 30.0 and state.clock.t == 30.0
