"""TEMP-01B1A: passive bay repair uses persisted ship-proper opportunities."""

from copy import deepcopy
import math

import pytest

from retorno.bootstrap import create_initial_state_sandbox
from retorno.config.balance import Balance
from retorno.core.actions import EngineSpeed, Travel
from retorno.core.engine import Engine
from retorno.core.temporal import proper_time_interval
from retorno.io.save_load import load_single_slot, save_single_slot
from retorno.model.drones import DroneLocation, DroneStatus
from retorno.model.systems import SystemState
from tests.test_nav_public_physical import public_game
from retorno.runtime.loop import GameLoop


def ready_state():
    state = create_initial_state_sandbox(seed=812)
    state.world.lore_placements.next_non_forced_eval_t = 1e9
    state.jobs.jobs.clear()
    state.jobs.active_job_ids.clear()
    state.ship.drones = {"D1": state.ship.drones["D1"]}
    for system in state.ship.systems.values():
        system.health = 1.0
        system.state = SystemState.NOMINAL
        system.forced_offline = False
        system.base_decay_per_s = 0.0
        system.p_nom_kw = 0.0
    state.ship.power.p_gen_base_kw = state.ship.power.p_gen_kw = 10.0
    state.ship.power.e_batt_kwh = state.ship.power.e_batt_max_kwh
    state.ship.cargo_scrap = 100
    drone = state.ship.drones["D1"]
    drone.status = DroneStatus.DOCKED
    drone.location = DroneLocation("ship_sector", Engine()._drone_bay_sector_id(state))
    drone.integrity = 0.0
    drone.battery = 1.0
    drone.passive_repair_progress_s = 0.0
    return state


def repair_signature(state):
    drone = state.ship.drones["D1"]
    return (drone.integrity, drone.passive_repair_progress_s,
            state.ship.cargo_scrap, state.meta.rng_counter)


def test_rest_long_and_split_intervals_and_fractional_progress():
    baseline = ready_state()
    long, split = deepcopy(baseline), deepcopy(baseline)
    Engine().tick(long, 3.25)
    engine = Engine()
    for dt in (0.4, 0.6, 0.25, 1.0, 1.0):
        engine.tick(split, dt)
    assert repair_signature(long) == pytest.approx(repair_signature(split))
    assert long.ship.drones["D1"].integrity == pytest.approx(0.15)
    assert long.ship.drones["D1"].passive_repair_progress_s == pytest.approx(.25)
    assert long.ship.cargo_scrap == 97


@pytest.mark.parametrize("beta", [.5, .8])
def test_legacy_relativistic_transit_uses_proper_seconds(beta):
    initial = ready_state()
    initial.ship.in_transit = True
    initial.ship.docked_node_id = None
    initial.ship.transit_from = initial.ship.current_node_id
    initial.ship.transit_to = "FUTURE"
    initial.ship.arrival_t = 1000.0
    initial.ship.transit_speed_ly_per_year = beta
    state, split = deepcopy(initial), deepcopy(initial)
    proper = proper_time_interval(10.0, beta)
    Engine().tick(state, 10.0)
    for _ in range(10):
        Engine().tick(split, 1.0)
    opportunities = int(math.floor(proper + 16 * math.ulp(max(1.0, proper))))
    assert state.ship.cargo_scrap == 100 - opportunities
    assert state.ship.drones["D1"].integrity == pytest.approx(.05 * opportunities)
    assert state.ship.drones["D1"].passive_repair_progress_s == pytest.approx(proper - opportunities)
    assert repair_signature(state) == pytest.approx(repair_signature(split))


def test_nominal_physical_motion_uses_integrated_proper_seconds():
    state = public_game(.11)
    source = ready_state()
    state.ship.drones["D1"] = deepcopy(source.ship.drones["D1"])
    state.ship.cargo_scrap = 100
    engine = Engine()
    engine.apply_action(state, EngineSpeed(.1))
    engine.apply_action(state, Travel("NOMINAL_B"))
    # The synthetic fixture keeps the bay powered during physical travel;
    # the public departure policy normally switches it off in cruise mode.
    state.ship.systems["drone_bay"].state = SystemState.NOMINAL
    state.ship.systems["drone_bay"].forced_offline = False
    start_proper = state.clock.ship_elapsed_s
    GameLoop(engine, state).advance_interval(10.0)
    proper = state.clock.ship_elapsed_s - start_proper
    count = int(math.floor(proper + 16 * math.ulp(max(1.0, proper))))
    assert state.ship.cargo_scrap == 100 - count
    assert state.ship.drones["D1"].integrity == pytest.approx(.05 * count)
    assert state.ship.drones["D1"].passive_repair_progress_s == pytest.approx(proper - count)


@pytest.mark.parametrize("bay_state,rate,cost", [
    (SystemState.NOMINAL, 1.0, 1),
    (SystemState.LIMITED, Balance.DRONE_BAY_LIMITED_REPAIR_RATE_MULT, 1),
    (SystemState.DAMAGED, Balance.DRONE_BAY_DAMAGED_REPAIR_RATE_MULT, 2),
])
def test_bay_degradation_keeps_gain_and_scrap_calibration(bay_state, rate, cost):
    state = ready_state()
    state.ship.systems["drone_bay"].state = bay_state
    state.ship.systems["drone_bay"].health = {
        SystemState.NOMINAL: 1.0,
        SystemState.LIMITED: .7,
        SystemState.DAMAGED: .5,
    }[bay_state]
    Engine().tick(state, 2.0)
    assert state.ship.cargo_scrap == 100 - 2 * cost
    assert state.ship.drones["D1"].integrity == pytest.approx(
        2 * Balance.DRONE_REPAIR_INTEGRITY_PER_SCRAP * rate)


def test_unavailable_bay_resources_max_integrity_and_wrong_location_do_not_accrue():
    state = ready_state()
    drone = state.ship.drones["D1"]
    engine = Engine()
    drone.passive_repair_progress_s = .4
    for mode in ("bay", "distribution", "scrap", "max", "location"):
        state.ship.systems["drone_bay"].state = SystemState.NOMINAL
        state.ship.systems["energy_distribution"].state = SystemState.NOMINAL
        state.ship.cargo_scrap = 100
        drone.integrity = 0.0
        drone.location = DroneLocation("ship_sector", engine._drone_bay_sector_id(state))
        if mode == "bay":
            state.ship.systems["drone_bay"].state = SystemState.OFFLINE
        elif mode == "distribution":
            state.ship.systems["energy_distribution"].state = SystemState.OFFLINE
        elif mode == "scrap":
            state.ship.cargo_scrap = 0
        elif mode == "max":
            drone.integrity = 1.0
        else:
            drone.location = DroneLocation("ship_sector", "CORE")
        engine._update_drone_maintenance(state, 10.0)
        assert drone.passive_repair_progress_s == pytest.approx(.4)
        assert state.ship.cargo_scrap == (0 if mode == "scrap" else 100)


def test_competing_drones_follow_opportunity_time_then_stable_id():
    initial = ready_state()
    second = deepcopy(initial.ship.drones["D1"])
    second.drone_id = "D2"
    initial.ship.drones["D2"] = second
    initial.ship.cargo_scrap = 1
    long, split = deepcopy(initial), deepcopy(initial)
    Engine().tick(long, 1.0)
    Engine().tick(split, .4)
    Engine().tick(split, .6)
    assert long.ship.drones["D1"].integrity == split.ship.drones["D1"].integrity == .05
    assert long.ship.drones["D2"].integrity == split.ship.drones["D2"].integrity == 0.0
    assert long.ship.cargo_scrap == split.ship.cargo_scrap == 0

    earlier = deepcopy(initial)
    earlier.ship.drones["D2"].passive_repair_progress_s = .5
    earlier_split = deepcopy(earlier)
    Engine().tick(earlier, 1.0)
    Engine().tick(earlier_split, .4)
    Engine().tick(earlier_split, .6)
    assert earlier.ship.drones["D2"].integrity == .05
    assert earlier.ship.drones["D1"].integrity == 0.0
    for drone_id in ("D1", "D2"):
        assert earlier.ship.drones[drone_id].integrity == pytest.approx(
            earlier_split.ship.drones[drone_id].integrity)
        assert earlier.ship.drones[drone_id].passive_repair_progress_s == pytest.approx(
            earlier_split.ship.drones[drone_id].passive_repair_progress_s)


def test_full_integrity_stops_opportunities_even_for_huge_interval():
    state = ready_state()
    state.ship.drones["D1"].integrity = .95
    Engine()._update_drone_maintenance(state, 1_000_000.0,
                                       repair_proper_dt=1_000_000.0)
    assert state.ship.drones["D1"].integrity == 1.0
    assert state.ship.drones["D1"].passive_repair_progress_s == 0.0
    assert state.ship.cargo_scrap == 99


def test_critical_failure_cost_hit_and_one_rng_draw_per_opportunity(monkeypatch):
    state = ready_state()
    state.ship.systems["drone_bay"].state = SystemState.CRITICAL
    state.ship.drones["D1"].integrity = .5
    draws = iter((0.0, .5))
    calls = []

    class Rng:
        def random(self):
            value = next(draws)
            calls.append(value)
            return value

    engine = Engine()
    monkeypatch.setattr(engine, "_rng", lambda _state: Rng())
    engine._update_drone_maintenance(state, 2.0, repair_proper_dt=2.0)
    assert calls == [0.0, .5]
    assert state.ship.cargo_scrap == 96
    assert state.ship.drones["D1"].integrity == pytest.approx(
        .5 - Balance.DRONE_BAY_CRITICAL_REPAIR_FAIL_HIT
        + Balance.DRONE_REPAIR_INTEGRITY_PER_SCRAP * Balance.DRONE_BAY_CRITICAL_REPAIR_RATE_MULT)


def test_critical_rng_and_economy_match_long_and_split_intervals():
    initial = ready_state()
    initial.ship.systems["drone_bay"].state = SystemState.CRITICAL
    initial.ship.drones["D1"].integrity = .5
    long, split = deepcopy(initial), deepcopy(initial)
    Engine()._update_drone_maintenance(long, 3.0, repair_proper_dt=3.0)
    for _ in range(3):
        Engine()._update_drone_maintenance(split, 1.0, repair_proper_dt=1.0)
    assert repair_signature(long) == pytest.approx(repair_signature(split))
    assert long.meta.rng_counter == 3
    assert long.ship.cargo_scrap == 94


def test_save_load_mid_opportunity_preserves_fraction(tmp_path):
    state = ready_state()
    Engine().tick(state, .4)
    assert state.ship.drones["D1"].passive_repair_progress_s == pytest.approx(.4)
    slot = tmp_path / "current.sav"
    save_single_slot(state, slot)
    loaded = load_single_slot(slot).state
    assert loaded.ship.drones["D1"].passive_repair_progress_s == pytest.approx(.4)
    Engine().tick(loaded, .6)
    assert loaded.ship.cargo_scrap == 99
    assert loaded.ship.drones["D1"].integrity == pytest.approx(.05)
    assert loaded.ship.drones["D1"].passive_repair_progress_s == pytest.approx(0.0)


def test_newly_available_bay_is_not_credited_retroactively(monkeypatch):
    state = ready_state()
    engine = Engine()
    state.ship.systems["drone_bay"].state = SystemState.OFFLINE

    def changes_at_ordinary_job_stage(current, _dt):
        current.ship.systems["drone_bay"].state = SystemState.NOMINAL
        return []

    monkeypatch.setattr(engine, "_process_jobs", changes_at_ordinary_job_stage)
    engine._tick_interval(state, 10.0)
    assert state.ship.cargo_scrap == 100
    assert state.ship.drones["D1"].integrity == 0.0
    assert state.ship.drones["D1"].passive_repair_progress_s == 0.0
