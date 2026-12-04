"""D2B2-D2: nominal cruise and preventive braking loss at positive speed."""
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
from tests.test_nav_acceleration_loss_d2b2 import moving_acceleration
from tests.test_nav_engine_safety_brake import (nominal_game, pending_acceleration,
                                                pending_coast)
from tests.test_nav_engine_inertial import safety_cut


def nominal_coast():
    game = nominal_game(LIGHT_SPEED_M_S * .5 * 500)
    first = Engine().prepare_nominal_physical_travel(
        game, "NOMINAL_B", proper_acceleration_m_s2=1e7)
    assert len(first.nominal_plan.segments) == 3
    GameLoop(Engine(), game).advance_interval(first.active_segment.duration_galactic_s)
    assert game.ship.physical_transit.intent == "coast"
    return game


def test_transient_cruise_outage_keeps_viable_paid_plan():
    game = nominal_coast()
    loop = GameLoop(Engine(), game)
    fuel = game.ship.antimatter_capsules
    beta = game.ship.physical_transit.motion.beta
    loop.apply_action(parse_command("power off power_core"))
    events = loop.advance_interval(2)
    active = game.ship.physical_transit
    assert active.intent == "coast" and active.nominal_plan.phase_index == 1
    assert not active.nominal_plan.invalidated
    assert active.motion.beta == beta
    assert not any(event.type == EventType.PROPULSION_LOST for event in events)
    assert _hibernate_interrupt_reason(game, events, False) is None
    loop.apply_action(parse_command("power on power_core"))
    remaining = active.active_segment.duration_galactic_s - active.elapsed_galactic_s
    loop.advance_interval(remaining)
    assert game.ship.physical_transit.intent == "brake"
    assert not game.ship.physical_transit.nominal_plan.invalidated
    assert game.ship.antimatter_capsules == fuel


def test_transient_cruise_outage_does_not_wake_hibernation():
    game = nominal_coast()
    loop = GameLoop(Engine(), game)
    loop.apply_action(parse_command("power off power_core"))
    result = _execute_hibernate(loop, 2 / Balance.YEAR_S)
    assert not result.woke_early
    assert game.ship.physical_transit.intent == "coast"
    assert not game.ship.physical_transit.nominal_plan.invalidated
    loop.close()


@pytest.mark.parametrize("loss", ["command", "electrical"])
def test_cruise_endpoint_without_braking_enters_paid_inertia_and_recovers(tmp_path, loss, capsys):
    game = nominal_coast()
    loop = GameLoop(Engine(), game)
    fuel = game.ship.antimatter_capsules
    if loss == "command":
        loop.apply_action(parse_command("power off power_core"))
    else:
        game.ship.power.p_gen_base_kw = 1.0
        game.ship.power.p_discharge_max_kw = 0.0
    before = game.ship.physical_transit
    remaining = before.active_segment.duration_galactic_s - before.elapsed_galactic_s
    events = loop.advance_interval(remaining)
    losses = [event for event in events if event.type == EventType.PROPULSION_LOST]
    assert len(losses) == 1 and losses[0].data["phase"] == "nominal_brake_start"
    assert losses[0].data["cause"] == ("operational" if loss == "command" else "electrical")
    render_events(game, events)
    assert "Required braking is unavailable" in capsys.readouterr().out
    game.os.locale = game.os.locale.__class__("es")
    render_events(game, events)
    assert "El frenado necesario no está disponible" in capsys.readouterr().out
    cut = game.ship.physical_transit
    assert cut.pending_transition == "inertia" and cut.intent == "coast"
    assert cut.active_segment == before.active_segment
    assert cut.motion == before.nominal_plan.segments[-1].start
    assert cut.nominal_plan.invalidated and cut.nominal_plan.phase_index == 1
    assert not cut.braking_started
    assert game.ship.antimatter_capsules == fuel
    clock = deepcopy(game.clock)
    loop.advance_interval(1)
    inertia = game.ship.physical_transit
    assert inertia.inertial_continuation.interrupted_segment == before.active_segment
    assert inertia.inertial_continuation.braking_ceiling_m_s2 == before.nominal_plan.profile.proper_acceleration_m_s2
    assert inertia.motion.beta == cut.motion.beta
    assert inertia.motion.distance_m == pytest.approx(cut.motion.distance_m + LIGHT_SPEED_M_S * cut.motion.beta)
    assert game.clock.t == pytest.approx(clock.t + 1)
    assert game.clock.ship_elapsed_s == pytest.approx(
        clock.ship_elapsed_s + math.sqrt(1 - cut.motion.beta * cut.motion.beta))
    save_single_slot(game, tmp_path / "coast-inertia.dat")
    loaded = load_single_slot(tmp_path / "coast-inertia.dat").state
    assert loaded.ship.physical_transit == inertia
    loaded.ship.power.p_gen_base_kw = 12.0
    loaded.ship.power.p_discharge_max_kw = 10.0
    for system_id in ("power_core", "energy_distribution", "engines"):
        GameLoop(Engine(), loaded).apply_action(parse_command(f"power on {system_id}"))
    restored = GameLoop(Engine(), loaded).advance_interval(1)
    assert [event.type for event in restored].count(EventType.BRAKING_RECOVERED) == 1
    render_events(loaded, restored)
    assert "Frenado automático iniciado" in capsys.readouterr().out
    assert loaded.ship.physical_transit.recovery_execution is not None
    assert loaded.ship.antimatter_capsules == fuel


def test_cruise_brake_failure_wakes_hibernation_and_keeps_automatic_time():
    game = nominal_coast()
    loop = GameLoop(Engine(), game)
    loop.apply_action(parse_command("power off power_core"))
    loop._auto_tick_enabled = True
    result = _execute_hibernate(loop, Balance.HIBERNATE_CHUNK_S / Balance.YEAR_S)
    assert result.woke_early and result.wake_reason == "propulsion_lost"
    assert loop._auto_tick_enabled
    assert game.ship.physical_transit.pending_transition == "inertia"
    loop.close()


@pytest.mark.parametrize("pending", [pending_acceleration, pending_coast])
def test_electrical_loss_at_35_percent_prevents_safety_brake_start(pending):
    game = pending()
    cut = game.ship.physical_transit
    assert cut.pending_transition == "safety_brake"
    game.ship.power.p_gen_base_kw = 1.0
    game.ship.power.p_discharge_max_kw = 0.0
    fuel = game.ship.antimatter_capsules
    events = GameLoop(Engine(), game).advance_interval(1)
    losses = [event for event in events if event.type == EventType.PROPULSION_LOST]
    assert len(losses) == 1
    assert losses[0].data["cause"] == "electrical"
    assert losses[0].data["phase"] == "safety_brake_start"
    active = game.ship.physical_transit
    assert active.inertial_continuation.interrupted_segment == cut.active_segment
    assert active.nominal_braking_substitution is None
    assert active.motion.beta == cut.motion.beta
    assert active.nominal_plan.invalidated
    assert game.ship.antimatter_capsules == fuel


@pytest.mark.parametrize("loss", ["command", "electrical"])
def test_loss_during_active_preventive_braking_retains_real_brake(loss):
    game = pending_acceleration()
    loop = GameLoop(Engine(), game)
    loop.advance_interval(.1)
    before = game.ship.physical_transit
    assert before.safety_braking and before.intent == "brake"
    fuel = game.ship.antimatter_capsules
    if loss == "command":
        loop.apply_action(parse_command("power off power_core"))
    else:
        game.ship.power.p_gen_base_kw = 1.0
        game.ship.power.p_discharge_max_kw = 0.0
    events = loop.advance_interval(1)
    losses = [event for event in events if event.type == EventType.PROPULSION_LOST]
    assert len(losses) == 1 and losses[0].data["phase"] == "safety_brake"
    assert losses[0].data["cause"] == ("operational" if loss == "command" else "electrical")
    active = game.ship.physical_transit
    assert active.inertial_continuation.interrupted_segment == before.active_segment
    assert active.inertial_continuation.braking_substitution == before.nominal_braking_substitution
    assert active.motion.beta == before.motion.beta
    game.ship.power.p_gen_base_kw = 12.0
    game.ship.power.p_discharge_max_kw = 10.0
    for system_id in ("power_core", "energy_distribution", "engines"):
        loop.apply_action(parse_command(f"power on {system_id}"))
    restored = loop.advance_interval(1)
    assert [event.type for event in restored].count(EventType.BRAKING_RECOVERED) == 1
    assert game.ship.antimatter_capsules == fuel


def test_positive_acceleration_interval_loses_electrical_propulsion():
    game = moving_acceleration()
    distribution = game.ship.systems["energy_distribution"]
    distribution.health = .01
    distribution.state = SystemState.CRITICAL
    distribution.base_decay_per_s = .05
    distribution.k_power = distribution.k_rad = 0
    before = game.ship.physical_transit
    clock = deepcopy(game.clock)
    fuel = game.ship.antimatter_capsules
    events = GameLoop(Engine(), game).advance_interval(1)
    losses = [event for event in events if event.type == EventType.PROPULSION_LOST]
    assert len(losses) == 1 and losses[0].data["cause"] == "electrical"
    assert any(event.type == EventType.SYSTEM_STATE_CHANGED
               and event.source.id == "energy_distribution" for event in events)
    active = game.ship.physical_transit
    assert active.inertial_continuation.interrupted_segment == before.active_segment
    assert active.inertial_continuation.interrupted_elapsed_galactic_s > before.elapsed_galactic_s
    assert active.motion.beta > before.motion.beta
    assert game.clock.t == pytest.approx(clock.t + 1)
    assert game.clock.ship_elapsed_s > clock.ship_elapsed_s
    assert game.ship.antimatter_capsules == fuel


def test_positive_acceleration_then_effective_electrical_load_shed():
    game = moving_acceleration()
    game.ship.power.p_gen_base_kw = 1.0
    game.ship.power.e_batt_kwh = .5001
    game.ship.power.p_discharge_max_kw = 10.0
    loop = GameLoop(Engine(), game)
    fuel = game.ship.antimatter_capsules
    before = game.ship.physical_transit.motion
    first = loop.advance_interval(2)
    moved = game.ship.physical_transit.motion
    assert moved.beta > before.beta
    assert not any(event.type == EventType.PROPULSION_LOST for event in first)
    second = loop.advance_interval(1)
    assert any(event.type == EventType.SYSTEM_STATE_CHANGED
               and event.data.get("cause") == "load_shed"
               and event.source.id in {"power_core", "energy_distribution"}
               for event in second)
    losses = [event for event in second if event.type == EventType.PROPULSION_LOST]
    assert len(losses) == 1 and losses[0].data["cause"] == "electrical"
    assert game.ship.physical_transit.inertial_continuation is not None
    assert game.ship.physical_transit.motion.beta == moved.beta
    assert game.ship.antimatter_capsules == fuel


def test_preventive_brake_wear_loss_emits_emergency():
    game = safety_cut()
    losses = [event for event in game.events.recent if event.type == EventType.PROPULSION_LOST]
    assert len(losses) == 1
    assert losses[0].data["cause"] == "engine_integrity_15"
    assert losses[0].data["phase"] == "safety_brake"
    before = game.ship.physical_transit.motion
    GameLoop(Engine(), game).advance_interval(1)
    assert game.ship.physical_transit.inertial_continuation is not None
    assert game.ship.physical_transit.motion.beta == before.beta
