"""D2B2-D3: paid nominal departure cancelled before physical acceleration."""
from copy import deepcopy

import pytest

from retorno.cli.parser import parse_command
from retorno.cli.repl import _execute_hibernate, render_events
from retorno.config.balance import Balance
from retorno.core.actions import Repair, Travel
from retorno.core.engine import Engine
from retorno.io.save_load import load_single_slot, save_single_slot
from retorno.model.drones import DroneLocation, DroneState, DroneStatus
from retorno.model.events import EventType
from retorno.model.jobs import JobStatus
from retorno.model.systems import SystemState
from retorno.runtime.loop import GameLoop
from tests.test_nav_public_physical import public_game


@pytest.mark.parametrize("loss", ["operational", "electrical", "acceleration_only"])
def test_unstarted_public_departure_refunds_once_and_persists(tmp_path, capsys, loss):
    game = public_game()
    loop = GameLoop(Engine(), game)
    initial_fuel = game.ship.antimatter_capsules
    origin = game.world.current_node_id
    position = game.world.current_pos_ly
    previous_mode = (game.ship.op_mode, game.ship.op_mode_source)
    assert [event.type for event in loop.apply_action(Travel("NOMINAL_B"))] == [
        EventType.TRAVEL_PROFILE_SET, EventType.TRAVEL_STARTED]
    paid = game.ship.physical_transit.nominal_plan.capsules_paid
    assert game.ship.antimatter_capsules == initial_fuel - paid
    assert game.ship.op_mode == "CRUISE"
    if loss == "electrical":
        game.ship.power.p_gen_base_kw = 1.0
        game.ship.power.p_discharge_max_kw = 0.0
    elif loss == "acceleration_only":
        engines = game.ship.systems["engines"]
        engines.health = .34
        engines.state = SystemState.CRITICAL
    else:
        loop.apply_action(parse_command("power off engines"))
    save_single_slot(game, tmp_path / "prepared.dat")
    game = load_single_slot(tmp_path / "prepared.dat").state
    loop = GameLoop(Engine(), game)
    clock = deepcopy(game.clock)
    events = loop.advance_interval(1)
    losses = [event for event in events if event.type == EventType.PROPULSION_LOST]
    assert len(losses) == 1 and losses[0].data["phase"] == "departure_cancelled"
    assert losses[0].data["cause"] == ("electrical" if loss == "electrical" else "operational")
    assert losses[0].data["fuel_refunded"] == paid
    if loss == "electrical":
        assert any(event.type == EventType.SYSTEM_STATE_CHANGED
                   and event.data.get("cause") == "load_shed" for event in events)
        assert game.ship.systems["power_core"].auto_offline_reason == "load_shed"
    elif loss == "operational":
        assert game.ship.systems["engines"].forced_offline
    else:
        assert game.ship.systems["engines"].health == .34
    assert game.ship.antimatter_capsules == initial_fuel
    assert game.ship.physical_transit is None and not game.ship.in_transit
    assert game.ship.transit_from == game.ship.transit_to == ""
    assert game.ship.transit_prev_op_mode == game.ship.transit_prev_op_mode_source == ""
    assert (game.ship.op_mode, game.ship.op_mode_source) == previous_mode
    assert game.ship.systems["sensors"].forced_offline
    assert game.ship.arrival_t == game.ship.transit_start_t == 0
    assert game.ship.transit_speed_ly_per_year == 0
    assert game.clock.t == clock.t + 1
    assert game.clock.ship_elapsed_s > clock.ship_elapsed_s
    assert game.world.current_node_id == game.ship.current_node_id == origin
    assert game.world.current_pos_ly == position
    assert game.world.active_tmp_node_id is None
    assert not any(event.type in {EventType.ARRIVED, EventType.PHYSICAL_STOPPED}
                   for event in events)
    render_events(game, losses)
    assert "Departure cancelled" in capsys.readouterr().out
    game.os.locale = game.os.locale.__class__("es")
    render_events(game, losses)
    assert "Salida cancelada" in capsys.readouterr().out
    save_single_slot(game, tmp_path / "cancelled.dat")
    loaded = load_single_slot(tmp_path / "cancelled.dat").state
    assert loaded.ship.physical_transit is None
    assert loaded.ship.antimatter_capsules == initial_fuel
    again = GameLoop(Engine(), loaded).advance_interval(2)
    assert loaded.ship.antimatter_capsules == initial_fuel
    assert not any(event.type == EventType.PROPULSION_LOST for event in again)


def test_cancelled_departure_allows_ordinary_repair_and_new_paid_journey():
    game = public_game()
    engines = game.ship.systems["engines"]
    engines.health = .5
    engines.state = SystemState.DAMAGED
    engines.base_decay_per_s = 0
    game.ship.drones["D1"] = DroneState(
        "D1", "Operator D1", DroneStatus.DEPLOYED,
        DroneLocation("ship_sector", engines.sector_id),
        battery=1.0, integrity=1.0)
    game.ship.cargo_scrap = 200
    loop = GameLoop(Engine(), game)
    original_fuel = game.ship.antimatter_capsules
    loop.apply_action(Travel("NOMINAL_B"))
    paid = game.ship.physical_transit.nominal_plan.capsules_paid
    assert game.ship.antimatter_capsules == original_fuel - paid
    loop.apply_action(parse_command("power off engines"))
    loop.advance_interval(1)
    assert game.ship.antimatter_capsules == original_fuel
    assert any(event.type == EventType.JOB_QUEUED
               for event in loop.apply_action(Repair("D1", "engines")))
    assert any(event.type == EventType.JOB_COMPLETED
               for event in loop.advance_interval(45))
    assert next(iter(game.jobs.jobs.values())).status == JobStatus.COMPLETED
    loop.apply_action(parse_command("power on engines"))
    assert [event.type for event in loop.apply_action(Travel("NOMINAL_B"))] == [
        EventType.TRAVEL_PROFILE_SET, EventType.TRAVEL_STARTED]
    assert game.ship.physical_transit is not None
    new_paid = game.ship.physical_transit.nominal_plan.capsules_paid
    assert game.ship.antimatter_capsules == original_fuel - new_paid


def test_unstarted_departure_wakes_hibernation_without_pausing_automatic_time():
    game = public_game()
    loop = GameLoop(Engine(), game)
    fuel = game.ship.antimatter_capsules
    loop.apply_action(Travel("NOMINAL_B"))
    loop.apply_action(parse_command("power off engines"))
    loop._auto_tick_enabled = True
    result = _execute_hibernate(loop, Balance.HIBERNATE_CHUNK_S / Balance.YEAR_S)
    assert result.woke_early and result.wake_reason == "propulsion_lost"
    assert loop._auto_tick_enabled
    assert game.ship.physical_transit is None
    assert game.ship.antimatter_capsules == fuel
    loop.close()
