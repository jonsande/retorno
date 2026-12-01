"""Bounded instantaneous strict-health crossings on the productive ordinary path."""

from copy import deepcopy
import math
import pickle

import pytest

from retorno.core.actions import Travel
from retorno.core.engine import Engine
from retorno.core.nav_physics import LIGHT_YEAR_M
from retorno.io.save_load import load_single_slot, save_single_slot
from retorno.model.events import EventType
from retorno.model.systems import SystemState
from retorno.runtime.loop import GameLoop
from tests.temporal_ordinary_probe import base_state, job
from tests.test_nav_public_physical import public_game
from tests.test_temp_01b2b import local_arrival
from tests.test_temp_01b2d2c import set_health


def advanced_state(key="sensors", health=.85, decay=.01):
    state = base_state()
    state.clock.t = state.clock.ship_elapsed_s = 1e9
    state.world.lore_placements.next_non_forced_eval_t = 1e9 + 100
    set_health(state, key, health, decay)
    return state


def advance(state, seconds):
    return Engine()._advance_ordinary_causal_interval(state, seconds)


def health_events(events, key="sensors"):
    return [event for event in events
            if event.type == EventType.SYSTEM_STATE_CHANGED
            and event.source.id == key]


def test_productive_reference_confirms_one_instant_change_and_full_duration():
    state = advanced_state()
    events = GameLoop(Engine(), state).advance_interval(2)
    assert state.clock.t == state.clock.ship_elapsed_s == 1e9 + 2
    assert state.clock.last_dt == 2
    assert state.ship.systems["sensors"].state == SystemState.LIMITED
    assert len(health_events(events)) == 1
    assert len(health_events(state.events.recent)) == 1


@pytest.mark.parametrize("threshold,expected", [
    (.85, SystemState.LIMITED),
    (.60, SystemState.DAMAGED),
    (.35, SystemState.CRITICAL),
])
def test_each_positive_strict_band_can_settle_once(threshold, expected):
    state = advanced_state(health=threshold)
    result = advance(state, 2)
    assert result.blocked_reason is None
    assert state.ship.systems["sensors"].state == expected
    assert len(health_events(result.events)) == 1


def test_close_health_cuts_keep_local_order_and_publish_once():
    state = advanced_state()
    set_health(state, "comms", .85, .02)
    result = advance(state, 2)
    assert result.blocked_reason is None
    changes = [event.source.id for event in result.events
               if event.type == EventType.SYSTEM_STATE_CHANGED
               and event.source.id in {"comms", "sensors"}]
    assert changes == ["comms", "sensors"]
    assert state.clock.t == 1e9 + 2


def test_equal_health_cuts_reforecast_between_transitions():
    state = advanced_state()
    set_health(state, "comms", .85, .01)
    result = advance(state, 2)
    assert result.blocked_reason is None
    assert len(health_events(result.events, "sensors")) == 1
    assert len(health_events(result.events, "comms")) == 1
    assert state.clock.t == 1e9 + 2


@pytest.mark.parametrize("decay,horizon", [
    (0.0, 2.0),
    (.01, .5),
])
def test_no_unjustified_early_transition(decay, horizon):
    state = advanced_state(health=.85 if decay == 0 else .86, decay=decay)
    result = advance(state, horizon)
    assert result.blocked_reason is None
    assert result.advanced_s == horizon
    assert state.ship.systems["sensors"].state == SystemState.NOMINAL
    if decay == 0:
        assert state.ship.systems["sensors"].health == .85
    else:
        assert .85 < state.ship.systems["sensors"].health < .86
    assert not health_events(result.events)


def test_instant_change_does_not_repeat_wear_energy_or_job_time():
    state = advanced_state()
    job(state, "J1", 5, draw=36)
    control = deepcopy(state)
    set_health(control, "sensors", math.nextafter(.85, -math.inf), .01)
    first = advance(state, 2)
    second = advance(control, 2)
    assert first.blocked_reason is second.blocked_reason is None
    assert len(health_events(first.events)) == 1
    assert state.ship.systems["sensors"].health == control.ship.systems["sensors"].health
    assert state.ship.power.e_batt_kwh == control.ship.power.e_batt_kwh
    assert state.jobs.jobs["J1"].eta_s == control.jobs.jobs["J1"].eta_s == 3
    assert state.clock.t == control.clock.t
    assert state.clock.ship_elapsed_s == control.clock.ship_elapsed_s
    assert state.clock.bio_elapsed_s == control.clock.bio_elapsed_s


def test_power_core_instant_change_reprices_generation_and_energy():
    state = advanced_state("power_core")
    state.ship.power.p_gen_base_kw = 10
    state.ship.systems["comms"].p_nom_kw = 5
    control = deepcopy(state)
    set_health(control, "power_core", math.nextafter(.85, -math.inf), .01)
    result = advance(state, 2)
    assert result.blocked_reason is None
    assert state.ship.systems["power_core"].state == SystemState.LIMITED
    assert len(health_events(result.events, "power_core")) == 1
    assert advance(control, 2).blocked_reason is None
    assert state.ship.power.p_gen_kw == control.ship.power.p_gen_kw
    assert state.ship.power.e_batt_kwh == pytest.approx(control.ship.power.e_batt_kwh)


def test_earlier_unrepresentable_job_cut_blocks_before_health_and_rolls_back():
    state = advanced_state()
    job(state, "J1", 1e-15)
    before = pickle.dumps(state)
    result = advance(state, 2)
    assert result.advanced_s == 0
    assert result.blocked_reason is not None
    assert pickle.dumps(state) == before


def test_later_unrepresentable_job_cut_rolls_back_instant_health_candidate():
    state = advanced_state()
    job(state, "J1", 1e-14)
    before = pickle.dumps(state)
    result = advance(state, 2)
    assert result.advanced_s == 0
    assert result.blocked_reason is not None
    assert not result.events
    assert pickle.dumps(state) == before


def test_inclusive_zero_health_is_not_projected_to_instant():
    state = advanced_state(health=math.nextafter(0.0, math.inf), decay=.01)
    before = pickle.dumps(state)
    result = advance(state, 2)
    assert result.blocked_reason is not None
    assert result.advanced_s == 0
    assert pickle.dumps(state) == before


def test_whole_request_below_absolute_resolution_still_rolls_back():
    state = advanced_state()
    before = pickle.dumps(state)
    result = advance(state, 1e-9)
    assert result.advanced_s == 0
    assert "positive horizon is below galactic clock resolution" in result.blocked_reason
    assert pickle.dumps(state) == before


def test_save_load_and_subdivided_request_keep_one_transition(tmp_path):
    initial = advanced_state()
    large = deepcopy(initial)
    split = deepcopy(initial)
    assert advance(large, 2).blocked_reason is None
    first = advance(split, 1)
    assert first.blocked_reason is None
    path = tmp_path / "instant-health.save"
    save_single_slot(split, path)
    resumed = load_single_slot(path).state
    second = advance(resumed, 1)
    assert second.blocked_reason is None
    assert len(health_events(first.events)) == 1
    assert not health_events(second.events)
    assert resumed.clock.t == large.clock.t
    assert resumed.clock.ship_elapsed_s == large.clock.ship_elapsed_s
    assert resumed.ship.systems["sensors"].health == pytest.approx(
        large.ship.systems["sensors"].health)
    assert resumed.ship.power.e_batt_kwh == pytest.approx(large.ship.power.e_batt_kwh)


def test_repeated_repair_and_wear_cycles_do_not_stick_or_duplicate():
    state = advanced_state()
    for _ in range(3):
        set_health(state, "sensors", .85, .01)
        result = advance(state, 1)
        assert result.blocked_reason is None
        assert len(health_events(result.events)) == 1
    assert state.clock.t == state.clock.ship_elapsed_s == 1e9 + 3


def test_distinct_advanced_clocks_and_local_transit_keep_time():
    state = advanced_state()
    state.clock.ship_elapsed_s += 1000
    local_arrival(state, 5)
    result = advance(state, 2)
    assert result.blocked_reason is None
    assert result.advanced_s == 2
    assert state.clock.t == 1e9 + 2
    assert state.clock.ship_elapsed_s > 1e9 + 1000
    assert len(health_events(result.events)) == 1


def test_proper_clock_only_subresolution_cut_settles_without_g_loss():
    state = advanced_state()
    state.clock.t = 0
    state.world.lore_placements.next_non_forced_eval_t = 100
    result = advance(state, 2)
    assert result.blocked_reason is None
    assert result.advanced_s == 2
    assert state.clock.t == 2
    assert state.clock.ship_elapsed_s == 1e9 + 2
    assert len(health_events(result.events)) == 1


def test_ordinary_to_physical_handoff_preserves_confirmed_time():
    state = public_game(1e6 / LIGHT_YEAR_M)
    state.clock.t = state.clock.ship_elapsed_s = 1e5
    state.world.lore_placements.next_non_forced_eval_t = 1e5 + 1000
    set_health(state, "sensors", .85, .01)
    engine = Engine()
    first = GameLoop(engine, state).advance_interval(2)
    assert len(health_events(first)) == 1
    before = state.clock.t
    quote = engine.estimate_travel_profile(state, "NOMINAL_B")
    assert quote is not None
    engine.apply_action(state, Travel("NOMINAL_B"))
    GameLoop(engine, state).advance_interval(1)
    assert state.ship.physical_transit is not None
    assert state.clock.t == before + 1
    assert state.clock.ship_elapsed_s >= 1e5 + 2
