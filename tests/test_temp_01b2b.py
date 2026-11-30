"""Disposable-candidate characterization of ordinary B2B causal legs."""

from copy import deepcopy
import math

import pytest

from retorno.core.engine import Engine, OrdinaryCausalBlocked
from retorno.core.nav_coordinator import TemporalResolutionError
from retorno.model.events import EventType, Severity, SourceRef
from retorno.model.jobs import JobStatus, JobType, RiskProfile, TargetRef
from retorno.model.world import SpaceNode
from tests.temporal_ordinary_probe import base_state, job


def legs(state, horizon):
    engine = Engine()
    remaining = horizon
    events = []
    cuts = []
    while remaining > 0:
        leg = engine._advance_ordinary_causal_candidate(state, remaining)
        assert leg.selection.advance_galactic_s > 0
        remaining -= leg.selection.advance_galactic_s
        events.extend(leg.events)
        cuts.append(leg.selection.advance_galactic_s)
    return cuts, events


def local_arrival(state, at=5.0):
    origin = state.world.space.nodes[state.world.current_node_id]
    destination = "TEMP_B2B_LOCAL"
    state.world.space.nodes[destination] = SpaceNode(
        destination, destination, "station", x_ly=origin.x_ly + 1e-12,
        y_ly=origin.y_ly, z_ly=origin.z_ly)
    state.ship.in_transit = True
    state.ship.transit_from = origin.node_id
    state.ship.transit_to = destination
    state.ship.transit_start_t = state.clock.t
    state.ship.arrival_t = state.clock.t + at
    state.ship.last_travel_is_local = True


def timeline(events):
    return [(event.type, event.t, event.data.get("job_key")) for event in events
            if event.type in {EventType.JOB_COMPLETED, EventType.JOB_FAILED, EventType.ARRIVED}]


def test_two_second_job_finishes_at_its_cut_with_one_debit():
    state = base_state()
    job(state, "J1", 2.0)
    cuts, events = legs(state, 10.0)
    assert cuts == [2.0, 8.0]
    assert timeline(events) == [(EventType.JOB_COMPLETED, 2, "J1")]
    assert state.jobs.jobs["J1"].status == JobStatus.COMPLETED
    assert state.jobs.jobs["J1"].eta_s == 0.0
    assert state.clock.t == 10.0
    assert len({event.event_id for event in state.events.recent}) == len(state.events.recent)


@pytest.mark.parametrize("eta,expected", [
    (2.0, [(EventType.JOB_COMPLETED, 2), (EventType.ARRIVED, 5)]),
    (5.0, [(EventType.ARRIVED, 5), (EventType.JOB_COMPLETED, 5)]),
    (8.0, [(EventType.ARRIVED, 5), (EventType.JOB_COMPLETED, 8)]),
])
def test_job_arrival_order_is_causal_and_ties_arrive_first(eta, expected):
    state = base_state()
    local_arrival(state)
    job(state, "J1", eta)
    _, events = legs(state, 10.0)
    assert [(kind, at) for kind, at, _ in timeline(events)] == expected
    assert not state.ship.in_transit


def test_arrival_revalidates_simultaneous_work_before_its_effect(monkeypatch):
    state = base_state()
    local_arrival(state, 2.0)
    work = job(state, "J1", 2.0)
    engine = Engine()

    def interruption(candidate, current):
        if current is work and not candidate.ship.in_transit:
            return engine._make_event(
                candidate, EventType.JOB_FAILED, Severity.WARN,
                SourceRef("ship", candidate.ship.ship_id), "synthetic arrival interruption",
                data={"job_key": current.job_id})
        return None

    monkeypatch.setattr(engine, "_check_job_interruption", interruption)
    remaining = 2.0
    events = []
    while remaining > 0:
        leg = engine._advance_ordinary_causal_candidate(state, remaining)
        assert leg.selection.advance_galactic_s > 0
        remaining -= leg.selection.advance_galactic_s
        events.extend(leg.events)
    assert timeline(events) == [
        (EventType.ARRIVED, 2, None),
        (EventType.JOB_FAILED, 2, "J1"),
    ]
    assert work.status == JobStatus.FAILED


def test_job_load_is_paid_for_the_whole_execution_before_its_effect():
    state = base_state()
    job(state, "J1", 2.0, draw=36.0)
    before = state.ship.power.e_batt_kwh
    cuts, events = legs(state, 10.0)
    assert cuts == [2.0, 8.0]
    assert before - state.ship.power.e_batt_kwh == pytest.approx(.02)
    assert timeline(events) == [(EventType.JOB_COMPLETED, 2, "J1")]


def test_job_effect_changing_load_is_reforecast_on_the_next_leg(monkeypatch):
    state = base_state()
    job(state, "J1", 2.0)
    engine = Engine()
    original = engine._apply_job_effect

    def changed_load(candidate, work):
        is_target = work.internal_id == "J1"
        events = original(candidate, work)
        if is_target:
            candidate.ship.systems["life_support"].p_nom_kw = 36.0
        return events

    monkeypatch.setattr(engine, "_apply_job_effect", changed_load)
    first = engine._advance_ordinary_causal_candidate(state, 4.0)
    assert first.selection.advance_galactic_s == 2.0
    assert state.ship.power.e_batt_kwh == 50.0
    second = engine._advance_ordinary_causal_candidate(state, 2.0)
    assert second.selection.advance_galactic_s == 2.0
    assert state.ship.power.e_batt_kwh == pytest.approx(49.98)


def test_continuous_operations_receive_each_positive_duration_once(monkeypatch):
    import retorno.core.engine as engine_module

    state = base_state()
    job(state, "J1", 2.0)
    engine = Engine()
    durations = {name: [] for name in ("power", "wear", "radiation", "maintenance")}
    for method, name in (
        ("_integrate_power_interval", "power"),
        ("_apply_radiation", "radiation"),
        ("_update_drone_maintenance", "maintenance"),
    ):
        original = getattr(engine, method)

        def wrapper(*args, _original=original, _name=name, **kwargs):
            duration = args[1]
            if duration > 0:
                durations[_name].append(duration)
            return _original(*args, **kwargs)

        monkeypatch.setattr(engine, method, wrapper)
    original_wear = engine_module.integrated_system_wear

    def observe_wear(*args, **kwargs):
        durations["wear"].append(args[1].proper_s)
        return original_wear(*args, **kwargs)

    monkeypatch.setattr(engine_module, "integrated_system_wear", observe_wear)
    first = engine._advance_ordinary_causal_candidate(state, 10.0)
    second = engine._advance_ordinary_causal_candidate(state, 8.0)
    assert (first.selection.advance_galactic_s, second.selection.advance_galactic_s) == (2.0, 8.0)
    for name, values in durations.items():
        if name == "wear":
            assert values == [2.0] * len(state.ship.systems) + [8.0] * len(state.ship.systems)
            continue
        assert values == [2.0, 8.0]


def test_drone_fill_cut_reforecasts_before_job_finishes():
    state = base_state(keep_drone=True)
    state.ship.drones["D1"].battery = .999
    job(state, "J1", 2.0)
    cuts, events = legs(state, 3.0)
    assert cuts[0] == pytest.approx(.8)
    assert sum(cuts) == pytest.approx(3.0)
    assert state.ship.drones["D1"].battery == 1.0
    assert timeline(events) == [(EventType.JOB_COMPLETED, 2, "J1")]


def test_same_owner_queue_activates_at_first_completion_and_ends_at_six():
    state = base_state()
    job(state, "J1", 2.0, owner="same")
    job(state, "J2", 4.0, status=JobStatus.QUEUED, owner="same")
    first = Engine()._advance_ordinary_causal_candidate(state, 10.0)
    assert first.selection.advance_galactic_s == 2.0
    assert state.jobs.jobs["J2"].status == JobStatus.RUNNING
    assert state.jobs.jobs["J2"].eta_s == 4.0
    cuts, events = legs(state, 8.0)
    assert cuts == [4.0, 4.0]
    assert timeline(first.events + tuple(events)) == [
        (EventType.JOB_COMPLETED, 2, "J1"),
        (EventType.JOB_COMPLETED, 6, "J2"),
    ]


@pytest.mark.parametrize("failure_s,failed", [(1.0, True), (2.0, True), (3.0, False)])
def test_emergency_failure_and_exact_completion_tie(failure_s, failed):
    state = base_state()
    work = job(state, "J1", 2.0)
    work.params["emergency"] = True
    work.risk = RiskProfile(p_fail_per_s=.03)
    engine = Engine()
    work.emergency_hazard_threshold = engine._emergency_hazard_rate(work) * failure_s
    cuts, events = legs(state, 4.0)
    assert cuts[0] == min(failure_s, 2.0)
    assert work.status == (JobStatus.FAILED if failed else JobStatus.COMPLETED)
    assert timeline(events)[0][0] == (EventType.JOB_FAILED if failed else EventType.JOB_COMPLETED)
    assert len([event for event in events if event.type in {EventType.JOB_FAILED, EventType.JOB_COMPLETED}]) == 1


def test_concurrent_jobs_and_zero_eta_close_once_without_clock_advance():
    state = base_state()
    job(state, "J0", 0.0)
    job(state, "J1", 2.0)
    job(state, "J2", 2.0)
    leg = Engine()._advance_ordinary_causal_candidate(state, 2.0)
    assert leg.selection.advance_galactic_s == 2.0
    assert timeline(leg.events) == [
        (EventType.JOB_COMPLETED, 0, "J0"),
        (EventType.JOB_COMPLETED, 2, "J1"),
        (EventType.JOB_COMPLETED, 2, "J2"),
    ]
    assert state.clock.t == 2.0


def test_preparation_interrupts_unavailable_job_without_debit():
    state = base_state()
    work = job(state, "BOOT", 2.0, draw=36.0)
    work.job_type = JobType.BOOT_SERVICE
    work.target = TargetRef("service", "missing")
    work.params["system_id"] = "missing"
    leg = Engine()._advance_ordinary_causal_candidate(state, 3.0)
    assert leg.selection.advance_galactic_s == 3.0
    assert work.status == JobStatus.FAILED
    assert work.eta_s == 2.0
    assert state.ship.power.e_batt_kwh == 50.0


def test_nearby_ulps_do_not_complete_later_job_early():
    state = base_state()
    state.clock.t = 1e9
    state.clock.ship_elapsed_s = 1e9
    state.world.lore_placements.next_non_forced_eval_t = 1e9 + 100.0
    u = math.ulp(state.clock.t)
    earlier = job(state, "A", u)
    later = job(state, "B", 4 * u)
    first = Engine()._advance_ordinary_causal_candidate(state, 5 * u)
    assert first.selection.advance_galactic_s == u
    assert earlier.status == JobStatus.COMPLETED
    assert later.status == JobStatus.RUNNING
    assert later.eta_s == 3 * u
    second = Engine()._advance_ordinary_causal_candidate(state, 3 * u)
    assert second.selection.advance_galactic_s == 3 * u
    assert later.status == JobStatus.COMPLETED


def test_unrepresentable_positive_job_cut_blocks_without_early_completion():
    state = base_state()
    state.clock.t = 1e9
    state.clock.ship_elapsed_s = 1e9
    state.world.lore_placements.next_non_forced_eval_t = 1e9 + 100.0
    work = job(state, "J1", math.ulp(state.clock.t) / 4)
    with pytest.raises(TemporalResolutionError, match="positive ordinary cut"):
        Engine()._advance_ordinary_causal_candidate(state, 4 * math.ulp(state.clock.t))
    assert work.status == JobStatus.RUNNING
    assert work.eta_s > 0
    assert state.clock.t == 1e9


def test_rounded_absolute_arrival_does_not_override_shorter_local_duration():
    source = base_state()
    source.clock.t = 1e9
    source.clock.ship_elapsed_s = 1e9
    source.world.lore_placements.next_non_forced_eval_t = 1e9 + 100.0
    u = math.ulp(source.clock.t)
    local_arrival(source, 2 * u)
    candidate = deepcopy(source)
    leg = Engine()._advance_ordinary_causal_candidate(candidate, 1.5 * u)
    assert leg.selection.advance_galactic_s < 2 * u
    assert not any(event.type == EventType.ARRIVED for event in leg.events)
    assert candidate.ship.in_transit
    assert source.ship.in_transit
    assert source.clock.t == 1e9


def test_nonfinite_eta_uses_shared_scheduler_validation():
    state = base_state()
    job(state, "J1", math.inf)
    with pytest.raises(ValueError, match="job ETA must be finite"):
        Engine()._advance_ordinary_causal_candidate(state, 2.0)


def test_passive_repair_progress_and_rng_match_equivalent_candidate_cuts():
    original = base_state(keep_drone=True)
    original.ship.drones["D1"].integrity = 0.0
    original.ship.drones["D1"].battery = 1.0
    original.ship.cargo_scrap = 100
    long = deepcopy(original)
    short = deepcopy(original)
    legs(long, 10.0)
    for _ in range(10):
        legs(short, 1.0)
    assert long.ship.drones["D1"].integrity == short.ship.drones["D1"].integrity
    assert long.ship.drones["D1"].passive_repair_progress_s == short.ship.drones["D1"].passive_repair_progress_s
    assert long.ship.cargo_scrap == short.ship.cargo_scrap == 90
    assert long.meta.rng_counter == short.meta.rng_counter


def test_outer_narrative_radio_and_recovery_opportunities_are_not_called(monkeypatch):
    state = base_state()
    job(state, "J1", 2.0)
    def forbidden(*args, **kwargs):
        raise AssertionError("outer opportunity called by B2B leg")
    monkeypatch.setattr("retorno.core.engine.run_lore_scheduler_tick", forbidden)
    monkeypatch.setattr("retorno.core.engine.retry_radio_opportunities", forbidden)
    _, events = legs(state, 10.0)
    assert len(timeline(events)) == 1


def test_known_uncoordinated_narrative_cut_blocks_candidate():
    state = base_state()
    state.world.lore_placements.next_non_forced_eval_t = 1.0
    with pytest.raises(OrdinaryCausalBlocked, match="narrative"):
        Engine()._advance_ordinary_causal_candidate(state, 2.0)


def test_wear_transition_is_selected_on_disposable_candidate():
    source = base_state()
    source.ship.systems["sensors"].health = .9
    source.ship.systems["sensors"].base_decay_per_s = .2
    candidate = deepcopy(source)
    leg = Engine()._advance_ordinary_causal_candidate(candidate, 2.0)
    assert 0 < leg.selection.advance_galactic_s < 2
    assert any(cause.limit.kind == "system_health_threshold"
               for cause in leg.selection.causes)
    assert source.clock.t == 0.0
    assert source.ship.systems["sensors"].health == .9
