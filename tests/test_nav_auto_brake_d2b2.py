"""D2B2-B: productive recovery of a previously paid physical journey."""
from copy import deepcopy
import pickle
from unittest.mock import patch

import pytest

from retorno.cli.parser import parse_command
from retorno.cli.repl import _hibernate_interrupt_reason, physical_transit_lines, render_events
from retorno.config.balance import Balance
from retorno.core.engine import Engine
from retorno.core.nav_physics import braking_profile
from retorno.core.nav_recovery import plan_inertial_recovery
from retorno.io.save_load import load_single_slot, save_single_slot
from retorno.model.events import EventType
from retorno.model.drones import DroneLocation, DroneState, DroneStatus
from retorno.model.jobs import JobStatus
from retorno.model.systems import SystemState
from retorno.runtime.loop import GameLoop
from tests.test_nav_engine_repair_inertia import enqueue_repair, repairable_inertia
from tests.test_nav_engine_safety_brake import nominal_game
from tests.test_nav_recovery import _route_at, _synthetic_inertia


def powered_inertia():
    game = nominal_game(1e14)
    engine = Engine()
    engine.prepare_nominal_physical_travel(
        game, "NOMINAL_B", proper_acceleration_m_s2=1.0)
    loop = GameLoop(engine, game)
    while game.ship.physical_transit.intent != "brake":
        physical = game.ship.physical_transit
        loop.advance_interval(physical.active_segment.duration_galactic_s
                              - physical.elapsed_galactic_s)
    fuel = game.ship.antimatter_capsules
    loop.apply_action(parse_command("power off power_core"))
    loss = loop.advance_interval(1)
    assert sum(e.type == EventType.PROPULSION_LOST for e in loss) == 1
    assert game.ship.physical_transit.inertial_continuation is not None
    assert game.ship.antimatter_capsules == fuel
    return game


def test_public_power_restore_resumes_without_engine_repair_or_charge(tmp_path, capsys):
    game = powered_inertia()
    fuel = game.ship.antimatter_capsules
    before = game.ship.physical_transit.motion
    assert game.ship.systems["engines"].health > .15
    loop = GameLoop(Engine(), game)
    loop.apply_action(parse_command("power on power_core"))
    events = loop.advance_interval(1)
    active = game.ship.physical_transit
    assert active.recovery_execution is not None
    assert active.motion.beta < before.beta
    assert active.motion.distance_m > before.distance_m
    assert game.ship.antimatter_capsules == fuel
    assert [e.type for e in events].count(EventType.BRAKING_RECOVERED) == 1
    assert not any("ETA nominal" in line or "nominal ETA" in line
                   for line in physical_transit_lines(game))
    render_events(game, events)
    assert "Braking recovered automatically" in capsys.readouterr().out
    game.os.locale = game.os.locale.__class__("es")
    render_events(game, events)
    assert "Frenado recuperado automáticamente" in capsys.readouterr().out
    save_single_slot(game, tmp_path / "recovered.dat")
    loaded = load_single_slot(tmp_path / "recovered.dat").state
    assert loaded.ship.physical_transit == active
    assert loaded.ship.antimatter_capsules == fuel
    assert not any(e.type == EventType.BRAKING_RECOVERED
                   for e in GameLoop(Engine(), loaded).advance_interval(1))


def test_productive_repair_resumes_at_completion_with_no_extra_fuel():
    game = repairable_inertia()
    job = enqueue_repair(game)
    fuel = game.ship.antimatter_capsules
    events = GameLoop(Engine(), game).advance_interval(job.eta_s)
    assert game.jobs.jobs[job.internal_id].status == JobStatus.COMPLETED
    assert game.ship.physical_transit.recovery_execution is not None
    assert [e.type for e in events].count(EventType.BRAKING_RECOVERED) == 1
    assert game.ship.antimatter_capsules == fuel


def test_other_interior_job_continues_when_repair_restores_braking():
    game = repairable_inertia()
    sector = game.ship.systems["engines"].sector_id
    game.ship.drones["D2"] = DroneState(
        "D2", "Operator D2", DroneStatus.DEPLOYED,
        DroneLocation("ship_sector", sector), battery=1.0, integrity=1.0)
    repair = enqueue_repair(game)
    loop = GameLoop(Engine(), game)
    loop.advance_interval(repair.eta_s - 15)
    loop.apply_action(parse_command("drone recall D2"))
    recall = next(game.jobs.jobs[key] for key in game.jobs.active_job_ids
                  if game.jobs.jobs[key].owner_id == "D2")
    assert recall.eta_s > 15
    fuel = game.ship.antimatter_capsules
    events = loop.advance_interval(15)
    assert game.jobs.jobs[repair.internal_id].status == JobStatus.COMPLETED
    assert game.jobs.jobs[recall.internal_id].status == JobStatus.RUNNING
    assert game.ship.physical_transit.recovery_execution is not None
    assert [e.type for e in events].count(EventType.BRAKING_RECOVERED) == 1
    before = game.ship.physical_transit.motion
    events = loop.advance_interval(game.jobs.jobs[recall.internal_id].eta_s)
    assert game.jobs.jobs[recall.internal_id].status == JobStatus.COMPLETED
    assert game.ship.physical_transit.motion.distance_m > before.distance_m
    assert game.ship.physical_transit.motion.beta <= before.beta
    assert [e.type for e in events].count(EventType.JOB_COMPLETED) == 1
    assert game.ship.antimatter_capsules == fuel


def test_successive_public_power_losses_replan_without_new_charge():
    game = powered_inertia()
    loop = GameLoop(Engine(), game)
    fuel = game.ship.antimatter_capsules
    for _ in range(2):
        loop.apply_action(parse_command("power on power_core"))
        assert [e.type for e in loop.advance_interval(1)].count(
            EventType.BRAKING_RECOVERED) == 1
        moving = game.ship.physical_transit.motion
        loop.apply_action(parse_command("power off power_core"))
        loss = loop.advance_interval(1)
        assert [e.type for e in loss].count(EventType.PROPULSION_LOST) == 1
        assert game.ship.physical_transit.inertial_continuation is not None
        assert game.ship.physical_transit.motion.beta == moving.beta
        assert game.ship.physical_transit.motion.distance_m > moving.distance_m
        assert game.ship.antimatter_capsules == fuel


def test_recovery_coast_loses_power_immediately_and_can_resume():
    game = repairable_inertia()
    repair = enqueue_repair(game)
    loop = GameLoop(Engine(), game)
    loop.advance_interval(repair.eta_s)
    assert game.ship.physical_transit.intent == "coast"
    fuel = game.ship.antimatter_capsules
    beta = game.ship.physical_transit.motion.beta
    loop.apply_action(parse_command("power off engines"))
    loss = loop.advance_interval(1)
    assert [e.type for e in loss].count(EventType.PROPULSION_LOST) == 1
    assert game.ship.physical_transit.inertial_continuation is not None
    assert game.ship.physical_transit.motion.beta == beta
    loop.apply_action(parse_command("power on engines"))
    restored = loop.advance_interval(1)
    assert [e.type for e in restored].count(EventType.BRAKING_RECOVERED) == 1
    assert game.ship.antimatter_capsules == fuel


def test_recovery_partition_preserves_motion_and_fuel():
    whole = powered_inertia()
    GameLoop(Engine(), whole).apply_action(parse_command("power on power_core"))
    split = deepcopy(whole)
    GameLoop(Engine(), whole).advance_interval(10)
    GameLoop(Engine(), split).advance_interval(5)
    GameLoop(Engine(), split).advance_interval(5)
    assert whole.ship.physical_transit.motion.distance_m == pytest.approx(
        split.ship.physical_transit.motion.distance_m)
    assert whole.ship.physical_transit.motion.beta == pytest.approx(
        split.ship.physical_transit.motion.beta)
    assert whole.ship.antimatter_capsules == split.ship.antimatter_capsules


@pytest.mark.parametrize("gap,expected", [
    (1e11, "coast_then_brake"), (-1e11, "emergency_brake")])
def test_active_plan_uses_current_position_and_never_reverses(gap, expected):
    game = repairable_inertia()
    engine = game.ship.systems["engines"]
    engine.health = .5
    engine.state = SystemState.DAMAGED
    engine.base_decay_per_s = 0
    _synthetic_inertia(game, .2, 1e12, 1e7)
    motion = game.ship.physical_transit.motion
    stop_m = braking_profile(motion.beta, 1e7).distance_m
    _route_at(game, motion.distance_m + stop_m + gap)
    plan = plan_inertial_recovery(game)
    assert plan.decision == expected
    fuel = game.ship.antimatter_capsules
    events = GameLoop(Engine(), game).advance_interval(1)
    assert [e.type for e in events].count(EventType.BRAKING_RECOVERED) == 1
    active = game.ship.physical_transit
    assert active.recovery_execution is not None
    assert active.motion.distance_m > motion.distance_m
    assert active.motion.beta <= motion.beta
    assert game.ship.antimatter_capsules == fuel


def test_recovery_cannot_exceed_interrupted_braking_capacity():
    game = repairable_inertia()
    engine = game.ship.systems["engines"]
    engine.health = .5
    engine.state = SystemState.DAMAGED
    _synthetic_inertia(game, .2, 1e12, 1e7)
    before = pickle.dumps(game)
    excessive = plan_inertial_recovery(game, proper_deceleration_m_s2=1e8)
    with pytest.raises(RuntimeError, match="capacity"):
        Engine().prepare_inertial_recovery(
            game, excessive, proper_deceleration_m_s2=1e8)
    assert pickle.dumps(game) == before


def test_material_failure_rolls_back_recovery_transition():
    game = powered_inertia()
    GameLoop(Engine(), game).apply_action(parse_command("power on power_core"))
    before = pickle.dumps(game)
    with patch.object(Engine, "_tick_recovery", side_effect=RuntimeError("injected defect")):
        with pytest.raises(RuntimeError, match="injected defect"):
            Engine().tick(game, 1)
    assert pickle.dumps(game) == before


def test_material_failure_after_job_resolution_rolls_back():
    game = repairable_inertia()
    job = enqueue_repair(game)
    GameLoop(Engine(), game).advance_interval(1)
    game.jobs.jobs[job.internal_id].eta_s = 0.0
    before = pickle.dumps(game)
    with patch.object(Engine, "_tick_recovery", side_effect=RuntimeError("after work")):
        with pytest.raises(RuntimeError, match="after work"):
            Engine().tick(game, 1)
    assert pickle.dumps(game) == before


def test_save_load_recovered_brake_and_renewed_inertia_preserves_continuation(tmp_path):
    game = _b1_recovered_phase("brake")
    sector = game.ship.systems["engines"].sector_id
    game.ship.drones["D2"] = DroneState(
        "D2", "Operator D2", DroneStatus.DEPLOYED,
        DroneLocation("ship_sector", sector), battery=1.0, integrity=1.0)
    loop = GameLoop(Engine(), game)
    loop.apply_action(parse_command("drone recall D2"))
    loop.advance_interval(1)
    recall = next(job for job in game.jobs.jobs.values() if job.owner_id == "D2")
    assert recall.status == JobStatus.RUNNING
    fuel = game.ship.antimatter_capsules

    def assert_continuation(reference, loaded):
        origin = reference.ship.physical_transit.motion.distance_m
        a = GameLoop(Engine(), reference).advance_interval(5)
        b = GameLoop(Engine(), loaded).advance_interval(5)
        assert [(e.type, e.source.id, e.data) for e in a] == [
            (e.type, e.source.id, e.data) for e in b]
        left = reference.ship.physical_transit
        right = loaded.ship.physical_transit
        assert left.motion.distance_m - origin == pytest.approx(
            right.motion.distance_m - origin, rel=0, abs=1.0)
        assert left.motion.beta == pytest.approx(right.motion.beta, rel=0, abs=1e-12)
        assert reference.clock == loaded.clock
        assert reference.jobs == loaded.jobs
        assert reference.ship.power == loaded.ship.power
        assert reference.ship.drones == loaded.ship.drones
        assert reference.ship.antimatter_capsules == loaded.ship.antimatter_capsules == fuel
        assert reference.ship.cargo_scrap == loaded.ship.cargo_scrap

    save_single_slot(game, tmp_path / "brake.dat")
    loaded = load_single_slot(tmp_path / "brake.dat").state
    reference = deepcopy(game)
    assert_continuation(reference, loaded)
    for state in (reference, loaded):
        GameLoop(Engine(), state).apply_action(parse_command("power off power_core"))
    loss_a = GameLoop(Engine(), reference).advance_interval(1)
    loss_b = GameLoop(Engine(), loaded).advance_interval(1)
    assert [e.type for e in loss_a] == [e.type for e in loss_b]
    assert [e.type for e in loss_a].count(EventType.PROPULSION_LOST) == 1
    assert loaded.ship.physical_transit.inertial_continuation is not None

    save_single_slot(loaded, tmp_path / "interrupted.dat")
    resumed = load_single_slot(tmp_path / "interrupted.dat").state
    assert_continuation(reference, resumed)
    for state in (reference, resumed):
        GameLoop(Engine(), state).apply_action(parse_command("power on power_core"))
    restored_a = GameLoop(Engine(), reference).advance_interval(20)
    restored_b = GameLoop(Engine(), resumed).advance_interval(20)
    assert [(e.type, e.data) for e in restored_a] == [
        (e.type, e.data) for e in restored_b]
    assert [e.type for e in restored_a].count(EventType.BRAKING_RECOVERED) == 1
    assert [e.type for e in restored_a].count(EventType.JOB_COMPLETED) == 1
    assert reference.ship.antimatter_capsules == resumed.ship.antimatter_capsules == fuel
    assert reference.ship.cargo_scrap == resumed.ship.cargo_scrap
    assert reference.jobs == resumed.jobs
    assert reference.clock == resumed.clock


def test_recovered_brake_emits_overshoot_once_without_false_arrival(capsys):
    game = repairable_inertia()
    engine = game.ship.systems["engines"]
    engine.health = .5
    engine.state = SystemState.DAMAGED
    engine.base_decay_per_s = 0
    _synthetic_inertia(game, .2, 1e12, 1e7)
    start = game.ship.physical_transit.motion
    stop_m = braking_profile(start.beta, 1e7).distance_m
    _route_at(game, start.distance_m + stop_m / 2)
    loop = GameLoop(Engine(), game)
    loop.advance_interval(1)
    stop = game.ship.physical_transit.recovery_execution.segments[-1]
    events = loop.advance_interval(
        stop.start.galactic_s + stop.duration_galactic_s - game.clock.t,
        stop_at_arrival=True)
    assert [e.type for e in events].count(EventType.DESTINATION_OVERSHOT) == 1
    assert EventType.ARRIVED not in [e.type for e in events]
    assert EventType.PHYSICAL_STOPPED in [e.type for e in events]
    overshot = next(e for e in events if e.type == EventType.DESTINATION_OVERSHOT)
    assert overshot.data["phase"] == "recovered_brake"
    render_events(game, [overshot])
    assert "Recovered braking continues" in capsys.readouterr().out
    game.os.locale = game.os.locale.__class__("es")
    render_events(game, [overshot])
    assert "Continúa el frenado recuperado" in capsys.readouterr().out


@pytest.mark.parametrize("frontier", ["battery", "dose", "integrity"])
def test_public_interval_resolves_shared_drone_frontier_during_inertia(frontier):
    game = repairable_inertia()
    drone = game.ship.drones["D1"]
    drone.autorecall_enabled = False
    if frontier == "battery":
        drone.battery = Balance.DRONE_LOW_BATTERY_THRESHOLD + .00001
    elif frontier == "dose":
        drone.dose_rad = Balance.DRONE_RAD_DOSE_WARN - .000000001
    else:
        drone.integrity = Balance.DRONE_RECALL_MIN_INTEGRITY + .00000005
    start = game.ship.physical_transit.motion
    assert 0 < Engine().next_physical_step(game, 1) < 1
    events = GameLoop(Engine(), game).advance_interval(1)
    assert game.ship.physical_transit.motion.distance_m > start.distance_m
    assert game.clock.t > start.galactic_s
    if frontier == "battery":
        assert any(e.type == EventType.DRONE_LOW_BATTERY for e in events)
    elif frontier == "dose":
        assert drone.dose_rad < game.ship.drones["D1"].dose_rad
        assert game.ship.drones["D1"].dose_rad >= Balance.DRONE_RAD_DOSE_WARN
    else:
        assert game.ship.drones["D1"].integrity < Balance.DRONE_RECALL_MIN_INTEGRITY


def test_public_interval_resolves_drone_return_reserve_during_inertia():
    game = repairable_inertia()
    drone = game.ship.drones["D1"]
    drone.battery = Engine()._drone_return_reserve(game, drone) + .00001
    start = game.ship.physical_transit.motion
    assert 0 < Engine().next_physical_step(game, 1) < 1
    events = GameLoop(Engine(), game).advance_interval(1)
    assert game.ship.physical_transit.motion.distance_m > start.distance_m
    assert game.ship.drones["D1"].battery < drone.battery
    assert events or any(j.owner_id == "D1" for j in game.jobs.jobs.values())


@pytest.mark.parametrize("gap,arrival", [(1e10, True), (-1e10, False)])
def test_recovered_stop_uses_actual_destination_or_waypoint(gap, arrival):
    game = repairable_inertia()
    engine = game.ship.systems["engines"]
    engine.health = .5
    engine.state = SystemState.DAMAGED
    engine.base_decay_per_s = 0
    _synthetic_inertia(game, .2, 1e12, 1e7)
    start = game.ship.physical_transit.motion
    stop_m = braking_profile(start.beta, 1e7).distance_m
    _route_at(game, start.distance_m + stop_m + gap)
    fuel = game.ship.antimatter_capsules
    loop = GameLoop(Engine(), game)
    loop.advance_interval(1)
    active = game.ship.physical_transit
    stop = active.recovery_execution.segments[-1]
    events = loop.advance_interval(
        stop.start.galactic_s + stop.duration_galactic_s - game.clock.t,
        stop_at_arrival=True)
    assert game.ship.physical_transit is None
    assert game.ship.antimatter_capsules == fuel
    assert (EventType.ARRIVED in [e.type for e in events]) == arrival
    assert (EventType.PHYSICAL_STOPPED in [e.type for e in events]) != arrival
    if arrival:
        assert EventType.DESTINATION_OVERSHOT not in [e.type for e in events]
        assert game.ship.current_node_id == "NOMINAL_B"
    else:
        assert game.ship.current_node_id.startswith("NAV_PT_")
        assert game.world.current_pos_ly == tuple(
            (game.world.space.nodes[game.ship.current_node_id].x_ly,
             game.world.space.nodes[game.ship.current_node_id].y_ly,
             game.world.space.nodes[game.ship.current_node_id].z_ly))


def _b1_recovered_phase(phase):
    if phase == "brake":
        game = powered_inertia()
        loop = GameLoop(Engine(), game)
        loop.apply_action(parse_command("power on power_core"))
        loop.advance_interval(1)
    else:
        game = repairable_inertia()
        job = enqueue_repair(game)
        GameLoop(Engine(), game).advance_interval(job.eta_s)
    assert game.ship.physical_transit.intent == phase
    assert game.ship.physical_transit.recovery_execution is not None
    return game


def _b1_assert_partition(start, whole, split, whole_events, split_events):
    before = start.ship.physical_transit.motion
    a = whole.ship.physical_transit.motion
    b = split.ship.physical_transit.motion
    # Compare travelled metres, not huge absolute galactic coordinates.
    assert a.distance_m - before.distance_m == pytest.approx(
        b.distance_m - before.distance_m, rel=0, abs=1.0)
    assert a.beta == pytest.approx(b.beta, rel=0, abs=1e-12)
    for clock in ("t", "ship_elapsed_s", "bio_elapsed_s"):
        assert getattr(whole.clock, clock) == pytest.approx(
            getattr(split.clock, clock), rel=0, abs=1e-6)
    for resource in ("e_batt_kwh", "power_quality"):
        assert getattr(whole.ship.power, resource) == pytest.approx(
            getattr(split.ship.power, resource), rel=0, abs=1e-9)
    assert whole.ship.antimatter_capsules == split.ship.antimatter_capsules
    assert whole.ship.cargo_scrap == split.ship.cargo_scrap
    assert whole.ship.systems["engines"].health == pytest.approx(
        split.ship.systems["engines"].health, rel=0, abs=1e-12)
    for key in whole.ship.drones:
        for resource in ("battery", "dose_rad", "integrity"):
            assert getattr(whole.ship.drones[key], resource) == pytest.approx(
                getattr(split.ship.drones[key], resource), rel=0, abs=1e-9)
    signature = lambda events: [(e.type, e.source.id, e.data.get("cause")) for e in events]
    assert signature(whole_events) == signature(split_events)


@pytest.mark.parametrize("generation,recovers", [(1.0, False), (3.0, True)])
def test_b1_due_repair_settles_zero_time_regulation_before_recovery(generation, recovers):
    game = repairable_inertia()
    job = enqueue_repair(game)
    GameLoop(Engine(), game).advance_interval(1)
    game.jobs.jobs[job.internal_id].eta_s = 0.0
    game.ship.power.p_gen_base_kw = generation
    game.ship.power.p_discharge_max_kw = 0.0
    assert Engine().next_physical_step(game, 2) > 0
    whole, split = deepcopy(game), deepcopy(game)
    whole_events = GameLoop(Engine(), whole).advance_interval(2)
    split_events = GameLoop(Engine(), split).advance_interval(1)
    split_events += GameLoop(Engine(), split).advance_interval(1)
    kinds = [event.type for event in whole_events]
    assert kinds[0] == EventType.JOB_COMPLETED
    assert EventType.SYSTEM_STATE_CHANGED in kinds
    assert (EventType.BRAKING_RECOVERED in kinds) == recovers
    assert EventType.PROPULSION_LOST not in kinds
    if recovers:
        assert kinds.index(EventType.SYSTEM_STATE_CHANGED) < kinds.index(
            EventType.BRAKING_RECOVERED)
        assert whole.ship.physical_transit.recovery_execution is not None
    else:
        assert whole.ship.physical_transit.inertial_continuation is not None
        assert whole.ship.systems["power_core"].forced_offline
    assert whole.jobs.jobs[job.internal_id].status == JobStatus.COMPLETED
    _b1_assert_partition(game, whole, split, whole_events, split_events)


@pytest.mark.parametrize("phase", ["brake", "coast"])
def test_b1_zero_time_electrical_loss_interrupts_recovered_phase(phase):
    game = _b1_recovered_phase(phase)
    game.ship.power.p_gen_base_kw = 1.0
    game.ship.power.p_discharge_max_kw = 0.0
    game.ship.is_hibernating = True
    fuel = game.ship.antimatter_capsules
    assert Engine().next_physical_step(game, 2) == 1.0
    whole, split = deepcopy(game), deepcopy(game)
    whole_events = GameLoop(Engine(), whole).advance_interval(2)
    split_events = GameLoop(Engine(), split).advance_interval(1)
    split_events += GameLoop(Engine(), split).advance_interval(1)
    losses = [event for event in whole_events if event.type == EventType.PROPULSION_LOST]
    assert len(losses) == 1 and losses[0].data["cause"] == "electrical"
    assert not any(event.type == EventType.BRAKING_RECOVERED for event in whole_events)
    assert _hibernate_interrupt_reason(whole, whole_events, False) == "propulsion_lost"
    assert whole.ship.physical_transit.inertial_continuation is not None
    assert whole.ship.physical_transit.motion.beta == game.ship.physical_transit.motion.beta
    assert whole.ship.antimatter_capsules == fuel
    _b1_assert_partition(game, whole, split, whole_events, split_events)


@pytest.mark.parametrize("phase", ["brake", "coast"])
def test_b1_engine_crossing_15_interrupts_with_partition_equivalence(phase):
    game = _b1_recovered_phase(phase)
    engine = game.ship.systems["engines"]
    engine.health = .15001
    engine.state = SystemState.CRITICAL
    engine.base_decay_per_s = 1e-5
    assert 0 < Engine().next_physical_step(game, 2) < 1
    whole, split = deepcopy(game), deepcopy(game)
    whole_events = GameLoop(Engine(), whole).advance_interval(2)
    split_events = GameLoop(Engine(), split).advance_interval(.2)
    split_events += GameLoop(Engine(), split).advance_interval(1.8)
    losses = [event for event in whole_events if event.type == EventType.PROPULSION_LOST]
    assert len(losses) == 1 and losses[0].data["cause"] == "engine_integrity_15"
    assert whole.ship.physical_transit.inertial_continuation is not None
    assert whole.ship.systems["engines"].health < .15
    _b1_assert_partition(game, whole, split, whole_events, split_events)


@pytest.mark.parametrize("wear,loses", [(1e-5, True), (0.0, False)])
def test_b1_exact_15_respects_inclusive_braking_capacity(wear, loses):
    game = _b1_recovered_phase("brake")
    engine = game.ship.systems["engines"]
    engine.health = .15
    engine.state = SystemState.CRITICAL
    engine.base_decay_per_s = wear
    start = game.ship.physical_transit.motion
    fuel = game.ship.antimatter_capsules
    assert Engine().next_physical_step(game, 1) == 1.0
    events = GameLoop(Engine(), game).advance_interval(1)
    losses = [event for event in events if event.type == EventType.PROPULSION_LOST]
    assert len(losses) == int(loses)
    if loses:
        assert losses[0].data["cause"] == "engine_integrity_15"
        assert game.ship.physical_transit.inertial_continuation is not None
        assert game.ship.physical_transit.motion.beta == start.beta
    else:
        assert game.ship.physical_transit.recovery_execution is not None
        assert game.ship.physical_transit.motion.beta < start.beta
    assert game.ship.physical_transit.motion.distance_m > start.distance_m
    assert game.ship.antimatter_capsules == fuel


def test_b1_recovery_uses_effective_supply_instead_of_stale_brownout_flag():
    game = powered_inertia()
    GameLoop(Engine(), game).apply_action(parse_command("power on power_core"))
    game.ship.power.brownout = True
    assert Engine()._compute_p_gen(game) > Engine()._compute_load_kw(game)
    fuel = game.ship.antimatter_capsules
    events = Engine()._resume_inertial_braking(game)
    assert [event.type for event in events] == [EventType.BRAKING_RECOVERED]
    assert game.ship.physical_transit.recovery_execution is not None
    assert game.ship.antimatter_capsules == fuel
