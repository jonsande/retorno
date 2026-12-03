"""PT002-03: an electrical cut during paid nominal braking."""
import math
import pickle
from unittest.mock import patch

import pytest

from retorno.config.balance import Balance
from retorno.cli.repl import (_execute_hibernate, _hibernate_interrupt_reason,
                              physical_transit_lines, render_events)
from retorno.core.engine import Engine
from retorno.core.nav_physics import LIGHT_SPEED_M_S, light_years_to_metres
from retorno.io.save_load import load_single_slot, save_single_slot
from retorno.model.events import EventType
from retorno.model.systems import SystemState
from retorno.runtime.loop import GameLoop
from tests.test_nav_engine_safety_brake import nominal_game
from tests.test_nav_engine_inertial import safety_cut
from retorno.model.world import distance_between_nodes_ly


def test_zero_time_power_shed_enters_inertia_and_retains_paid_history(tmp_path, capsys):
    state = nominal_game(1e14)
    engine = Engine()
    engine.prepare_nominal_physical_travel(
        state, "NOMINAL_B", proper_acceleration_m_s2=1.0)
    loop = GameLoop(engine, state)
    while state.ship.physical_transit.intent != "brake":
        physical = state.ship.physical_transit
        loop.advance_interval(physical.active_segment.duration_galactic_s
                              - physical.elapsed_galactic_s)

    with patch("retorno.core.engine.pickle.dumps", side_effect=AssertionError("full copy")):
        assert engine._braking_power_loss_at_entry(state) == []

    core = state.ship.systems["power_core"]
    core.health = .503
    core.state = SystemState.DAMAGED
    core.priority = 2
    state.ship.power.p_gen_base_kw = 2.075
    state.ship.power.e_batt_kwh = .1 * state.ship.power.e_batt_max_kwh - 1e-12
    before = state.ship.physical_transit
    motion = before.motion
    clocks = (state.clock.t, state.clock.ship_elapsed_s, state.clock.bio_elapsed_s)
    fuel = state.ship.antimatter_capsules

    before_defect = pickle.dumps(state)
    with patch.object(Engine, "_tick_inertial", side_effect=RuntimeError("injected defect")):
        with pytest.raises(RuntimeError, match="injected defect"):
            engine.tick(state, 1)
    assert pickle.dumps(state) == before_defect

    sleeping = pickle.loads(pickle.dumps(state))
    sleeping_loop = GameLoop(Engine(), sleeping)
    sleeping_loop._auto_tick_enabled = True
    sleep_start = sleeping.clock.t
    sleep_before = pickle.dumps(sleeping)
    assert 0 < sleeping_loop.engine.next_physical_step(
        sleeping, Balance.HIBERNATE_CHUNK_S) <= sleeping_loop.tick_s
    assert pickle.dumps(sleeping) == sleep_before
    result = _execute_hibernate(sleeping_loop, Balance.HIBERNATE_CHUNK_S / Balance.YEAR_S)
    assert result.woke_early and result.wake_reason == "propulsion_lost"
    assert 0 < sleeping.clock.t - sleep_start <= sleeping_loop.tick_s
    assert any(event.type == EventType.PROPULSION_LOST and event.t == int(sleep_start)
               for _, event in result.events_to_render)
    assert sleeping_loop._auto_tick_enabled
    assert sleeping.ship.physical_transit.intent == "coast"
    sleeping_loop.close()

    events = loop.step(1)
    current = state.ship.physical_transit
    assert current.intent == "coast" and current.inertial_continuation is not None
    assert current.inertial_continuation.interrupted_segment == before.active_segment
    assert current.inertial_continuation.interrupted_elapsed_galactic_s == before.elapsed_galactic_s
    assert current.nominal_plan.invalidated
    assert state.ship.systems["power_core"].forced_offline
    assert state.ship.systems["power_core"].auto_offline_reason == "load_shed"
    assert state.ship.antimatter_capsules == fuel
    assert current.motion.beta == motion.beta
    assert current.motion.distance_m > motion.distance_m
    assert current.motion.distance_m == motion.distance_m + LIGHT_SPEED_M_S * motion.beta
    assert state.clock.t > clocks[0] and state.clock.ship_elapsed_s > clocks[1]
    assert state.clock.bio_elapsed_s > clocks[2]
    assert [event.type for event in events].count(EventType.PROPULSION_LOST) == 1
    assert EventType.BRAKING_DISTANCE_INSUFFICIENT in [event.type for event in events]
    assert any(event.type == EventType.SYSTEM_STATE_CHANGED
               and event.source.id == "power_core"
               and event.data.get("cause") == "load_shed" for event in events)
    assert not any(event.type == EventType.ARRIVED for event in events)
    render_events(state, events)
    assert "Continuing by inertia" in capsys.readouterr().out
    state.os.locale = state.os.locale.__class__("es")
    render_events(state, events)
    assert "Continuación por inercia" in capsys.readouterr().out

    save_single_slot(state, tmp_path / "emergency.dat")
    loaded = load_single_slot(tmp_path / "emergency.dat").state
    assert loaded.ship.physical_transit == current
    later = GameLoop(Engine(), loaded).step(1)
    assert loaded.ship.physical_transit.motion.distance_m > current.motion.distance_m
    assert not any(event.type == EventType.PROPULSION_LOST for event in later)
    assert _hibernate_interrupt_reason(loaded, events, False) == "propulsion_lost"
    assert not any("ETA" in line for line in physical_transit_lines(loaded))


def test_inertial_destination_crossing_warns_once_without_arrival():
    state = safety_cut()
    state.ship.systems["engines"].base_decay_per_s = 0
    state.ship.systems["engines"].health = math.nextafter(
        Balance.ENGINE_EMERGENCY_BRAKE_MIN_HEALTH, 0.0)
    loop = GameLoop(Engine(), state)
    loop.step(1)
    physical = state.ship.physical_transit
    route = light_years_to_metres(distance_between_nodes_ly(
        state.world, state.ship.transit_from, physical.original_destination_id))
    seconds = (route - physical.motion.distance_m) / (LIGHT_SPEED_M_S * physical.motion.beta)
    assert math.isfinite(seconds) and seconds > 0
    events = loop.step(seconds + 1)
    assert state.ship.physical_transit.motion.distance_m > route
    assert state.ship.physical_transit.motion.beta > 0
    assert sum(event.type == EventType.DESTINATION_OVERSHOT for event in events) == 1
    assert not any(event.type == EventType.ARRIVED for event in events)
    assert not any(event.type == EventType.DESTINATION_OVERSHOT for event in loop.step(1))
