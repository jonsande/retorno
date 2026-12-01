"""PT002-01V: offline wear must agree with causal health forecasts."""

from retorno.bootstrap import create_initial_state_sandbox
from retorno.core.actions import SystemOn
from retorno.core.engine import Engine
from retorno.model.systems import SystemState
from retorno.runtime.loop import GameLoop
from tests.test_nav_engine_wear_cut import nominal_game, prepare
from tests.test_temp_01b2v_a1 import advanced_state, advance


def test_offline_strict_health_does_not_make_an_instant_ordinary_cut():
    state = advanced_state()
    sensors = state.ship.systems["sensors"]
    sensors.state = SystemState.OFFLINE
    sensors.service.is_running = True

    result = advance(state, 2)

    sensors = state.ship.systems["sensors"]
    assert result.blocked_reason is None
    assert result.advanced_s == 2
    assert state.clock.t == 1e9 + 2
    assert sensors.state == SystemState.OFFLINE
    assert sensors.health < .85
    assert not sensors.service.is_running


def test_physical_forecast_omits_offline_sensor_cut_but_accounts_wear():
    state = nominal_game()
    prepare(state)
    sensors = state.ship.systems["sensors"]
    sensors.state = SystemState.OFFLINE
    sensors.health = .85
    sensors.base_decay_per_s = .01

    selected = Engine()._physical_limit_selection(state, 1)
    assert selected.advance_galactic_s == 1
    assert not any(cause.limit.system_id == "sensors" for cause in selected.causes)

    GameLoop(Engine(), state).step(1)
    sensors = state.ship.systems["sensors"]
    assert state.clock.t == 1
    assert sensors.state == SystemState.OFFLINE
    assert sensors.health < .85


def test_engine_radio_and_explicit_restore_keep_their_own_paths():
    state = create_initial_state_sandbox()
    engine = Engine()
    propulsion = state.ship.systems["engines"]
    propulsion.state = SystemState.OFFLINE
    propulsion.health = .8
    engine._apply_health_state(propulsion, state, [], cause="degradation")
    assert propulsion.state == SystemState.LIMITED

    comms = state.ship.systems["comms"]
    comms.state = SystemState.OFFLINE
    comms.forced_offline = True
    comms.health = .59
    comms.service.is_running = True
    engine._apply_health_state(comms, state, [], cause="degradation")
    assert comms.state == SystemState.DAMAGED
    assert not comms.service.is_running

    sensors = state.ship.systems["sensors"]
    sensors.state = SystemState.OFFLINE
    sensors.health = .85
    assert engine.apply_action(state, SystemOn("sensors"))
    assert state.ship.systems["sensors"].state == SystemState.NOMINAL
    sensors.state = SystemState.OFFLINE
    engine._apply_health_state(sensors, state, [], cause="repair")
    assert sensors.state == SystemState.NOMINAL


def test_forced_offline_radio_health_cut_is_retained_in_physical_forecast():
    state = nominal_game()
    prepare(state)
    comms = state.ship.systems["comms"]
    comms.state = SystemState.OFFLINE
    comms.forced_offline = True
    comms.health = .60
    comms.base_decay_per_s = .01

    selected = Engine()._physical_limit_selection(state, 1)
    assert any(cause.limit.kind == "system_health_threshold"
               and cause.limit.system_id == "comms" for cause in selected.causes)
