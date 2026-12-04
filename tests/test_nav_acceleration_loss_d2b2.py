"""D2B2-D1: effective propulsion loss after nominal acceleration has begun."""
from copy import deepcopy
import math

import pytest

from retorno.cli.parser import parse_command
from retorno.cli.repl import (_execute_hibernate, _hibernate_interrupt_reason,
                              render_events)
from retorno.config.balance import Balance
from retorno.core.engine import Engine
from retorno.core.nav_physics import LIGHT_SPEED_M_S
from retorno.io.save_load import load_single_slot, save_single_slot
from retorno.model.events import EventType
from retorno.model.systems import SystemState
from retorno.runtime.loop import GameLoop
from tests.test_nav_engine_safety_brake import nominal_game


def moving_acceleration():
    game = nominal_game(1e9)
    Engine().prepare_nominal_physical_travel(
        game, "NOMINAL_B", proper_acceleration_m_s2=1e7)
    GameLoop(Engine(), game).advance_interval(1)
    assert game.ship.physical_transit.intent == "accelerate"
    assert game.ship.physical_transit.motion.beta > 0
    return game


@pytest.mark.parametrize("loss", ["command", "electrical"])
def test_acceleration_loss_coasts_wakes_and_recovers_paid_brake(
    loss, tmp_path, capsys,
):
    game = moving_acceleration()
    loop = GameLoop(Engine(), game)
    if loss == "command":
        loop.apply_action(parse_command("power off power_core"))
    else:
        game.ship.power.p_gen_base_kw = 1.0
        game.ship.power.p_discharge_max_kw = 0.0
    game.ship.is_hibernating = True
    before = game.ship.physical_transit
    motion = before.motion
    clock = deepcopy(game.clock)
    fuel = game.ship.antimatter_capsules
    assert Engine().next_physical_step(game, 2) == 1.0
    events = loop.advance_interval(1)
    losses = [event for event in events if event.type == EventType.PROPULSION_LOST]
    assert len(losses) == 1
    assert losses[0].data["phase"] == "accelerate"
    assert losses[0].data["cause"] == ("operational" if loss == "command" else "electrical")
    assert _hibernate_interrupt_reason(game, events, False) == "propulsion_lost"
    active = game.ship.physical_transit
    assert active.intent == "coast" and not active.braking_started
    assert active.inertial_continuation.interrupted_segment == before.active_segment
    assert active.inertial_continuation.interrupted_elapsed_galactic_s == before.elapsed_galactic_s
    assert active.nominal_plan.invalidated and active.nominal_plan.phase_index == 0
    assert active.motion.beta == motion.beta
    assert active.motion.distance_m == pytest.approx(
        motion.distance_m + LIGHT_SPEED_M_S * motion.beta)
    assert game.clock.t == pytest.approx(clock.t + 1)
    assert game.clock.ship_elapsed_s == pytest.approx(
        clock.ship_elapsed_s + math.sqrt(1 - motion.beta * motion.beta))
    assert game.ship.antimatter_capsules == fuel
    render_events(game, events)
    assert "Propulsion lost during acceleration" in capsys.readouterr().out
    game.os.locale = game.os.locale.__class__("es")
    render_events(game, events)
    assert "Propulsión perdida durante la aceleración" in capsys.readouterr().out

    save_single_slot(game, tmp_path / "inertia.dat")
    loaded = load_single_slot(tmp_path / "inertia.dat").state
    assert loaded.ship.physical_transit == active
    loaded.ship.power.p_gen_base_kw = 12.0
    loaded.ship.power.p_discharge_max_kw = game.ship.power.p_discharge_max_kw
    for system_id in ("power_core", "energy_distribution", "engines"):
        GameLoop(Engine(), loaded).apply_action(parse_command(f"power on {system_id}"))
    restored = GameLoop(Engine(), loaded).advance_interval(1)
    assert [event.type for event in restored].count(EventType.BRAKING_RECOVERED) == 1
    assert loaded.ship.physical_transit.recovery_execution is not None
    assert loaded.ship.physical_transit.motion.beta <= motion.beta
    assert loaded.ship.antimatter_capsules == fuel


def test_acceleration_loss_wakes_hibernation_and_keeps_automatic_time():
    game = moving_acceleration()
    loop = GameLoop(Engine(), game)
    loop.apply_action(parse_command("power off power_core"))
    loop._auto_tick_enabled = True
    result = _execute_hibernate(loop, Balance.HIBERNATE_CHUNK_S / Balance.YEAR_S)
    assert result.woke_early and result.wake_reason == "propulsion_lost"
    assert loop._auto_tick_enabled
    assert game.ship.physical_transit.inertial_continuation is not None
    assert game.ship.physical_transit.motion.beta > 0
    loop.close()


def test_acceleration_only_loss_keeps_preventive_braking():
    game = moving_acceleration()
    engines = game.ship.systems["engines"]
    engines.health = .34
    engines.state = SystemState.CRITICAL
    engines.base_decay_per_s = 0
    before = game.ship.physical_transit.motion
    events = GameLoop(Engine(), game).advance_interval(.1)
    active = game.ship.physical_transit
    assert active.safety_braking and active.intent == "brake"
    assert active.nominal_braking_substitution.interrupted_segment.proper_acceleration_m_s2 > 0
    assert active.motion.beta < before.beta
    assert not any(event.type == EventType.PROPULSION_LOST for event in events)


def test_beta_zero_loss_cancels_unstarted_journey_without_inertial_speed():
    game = nominal_game(1e9)
    fuel = game.ship.antimatter_capsules
    Engine().prepare_nominal_physical_travel(
        game, "NOMINAL_B", proper_acceleration_m_s2=1e7)
    paid = game.ship.physical_transit.nominal_plan.capsules_paid
    GameLoop(Engine(), game).apply_action(parse_command("power off power_core"))
    assert game.ship.antimatter_capsules == fuel - paid
    events = GameLoop(Engine(), game).advance_interval(1)
    assert game.ship.physical_transit is None
    assert game.ship.antimatter_capsules == fuel
    assert game.clock.t == 1
    assert game.world.current_node_id == game.ship.current_node_id
    assert not any(event.type in {EventType.ARRIVED, EventType.PHYSICAL_STOPPED}
                   for event in events)
    assert [event.type for event in events].count(EventType.PROPULSION_LOST) == 1


