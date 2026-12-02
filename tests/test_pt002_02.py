"""PT002-02: a physical timer cut may carry a sub-clock proper-time tail."""

from copy import deepcopy
from dataclasses import replace
import math
import pickle
import time

import pytest

from retorno.core.engine import Engine
from retorno.core.nav_electricity import capture_power_snapshot, energy_at
from retorno.core.nav_physics import MotionState, coast_for, metres_to_light_years, proper_time_between_segment
from retorno.config.balance import Balance
from retorno.cli import repl
from retorno.model.events import EventType
from retorno.model.systems import SystemState
from retorno.runtime.loop import GameLoop, NavigationAdvanceBlocked
from tests.test_nav_engine_wear_cut import nominal_game


def boundary_state():
    state = nominal_game()
    origin = state.world.space.nodes[state.world.current_node_id]
    state.world.space.nodes["NOMINAL_B"].x_ly = origin.x_ly + metres_to_light_years(5e17)
    state.clock.t = 1009476002.816598
    state.clock.ship_elapsed_s = 918577376.29771
    state.world.lore_placements.next_non_forced_eval_t = state.clock.t + 1e9
    for system in state.ship.systems.values():
        system.p_nom_kw = 0
    state.ship.systems["life_support"].p_nom_kw = 2.26
    comms = state.ship.systems["comms"]
    comms.state = SystemState.NOMINAL
    comms.health = 1.0
    comms.forced_offline = False
    comms.p_nom_kw = .15
    power = state.ship.power
    power.p_gen_base_kw = power.p_gen_kw = 2.4
    power.e_batt_max_kwh = 5
    power.e_batt_kwh = .5009068714459853
    power.low_q_shed_timer_s = 9.526279441628825
    state.ship.transit_from = state.ship.current_node_id
    segment = coast_for(MotionState(state.clock.t, 0, .5, state.clock.ship_elapsed_s), 1e9)
    Engine().prepare_physical_segment(state, segment, "NOMINAL_B", "coast")
    state.ship.physical_transit = replace(
        state.ship.physical_transit, elapsed_galactic_s=672703527.362568)
    motion = state.ship.physical_transit.motion
    state.clock.t = motion.galactic_s
    state.clock.ship_elapsed_s = motion.proper_s
    return state


def test_selected_timer_tail_prices_both_loads_without_rounding_stored_energy():
    state = boundary_state()
    engine = Engine()
    segment = state.ship.physical_transit.active_segment
    local_now = state.ship.physical_transit.elapsed_galactic_s
    before = capture_power_snapshot(state, engine._compute_p_gen(state), engine._compute_load_kw(state))
    selected = engine._physical_limit_selection(state, 1)
    assert any(c.limit.kind == "low_quality_shed_timer" for c in selected.causes)
    proper_s = proper_time_between_segment(segment, local_now, local_now + selected.advance_galactic_s)
    timer_s = 10 - before.low_q_shed_timer_s
    tail_s = proper_s - timer_s
    assert 0 < tail_s < math.ulp(state.clock.t)
    assert not math.isclose(energy_at(before, proper_s), before.energy_kwh,
                            rel_tol=0, abs_tol=0)

    start_g = state.clock.t
    events = GameLoop(engine, state).step(selected.advance_galactic_s)

    assert state.clock.t == start_g + selected.advance_galactic_s
    assert sum(e.type == EventType.SYSTEM_STATE_CHANGED
               and e.data.get("cause") == "load_shed" for e in events) == 1
    after = capture_power_snapshot(state, engine._compute_p_gen(state), engine._compute_load_kw(state))
    expected = before.energy_kwh - (before.load_kw - before.generation_kw) * timer_s / 3600
    expected += (after.generation_kw - after.load_kw) * tail_s / 3600
    assert after.energy_kwh == pytest.approx(expected, abs=1e-11)


def test_material_energy_error_still_blocks_and_rolls_back(monkeypatch):
    state = boundary_state()
    before = pickle.dumps(state)
    engine = Engine()
    original = engine._update_battery

    def corrupt_battery(candidate, dt_ship, p_gen, p_load):
        original(candidate, dt_ship, p_gen, p_load)
        if dt_ship > 0:
            candidate.ship.power.e_batt_kwh += 1e-4

    monkeypatch.setattr(engine, "_update_battery", corrupt_battery)
    with pytest.raises(NavigationAdvanceBlocked, match="electrical forecast changed"):
        GameLoop(engine, state).step(1)
    assert pickle.dumps(state) == before


def test_timer_cut_is_stable_across_half_second_partition():
    whole = boundary_state()
    split = deepcopy(whole)
    whole_events = GameLoop(Engine(), whole).step(1)
    split_loop = GameLoop(Engine(), split)
    split_events = split_loop.step(.5) + split_loop.step(.5)
    for state in (whole, split):
        assert state.ship.systems["comms"].forced_offline
        assert state.clock.t == 1682179531.179166
    assert whole.ship.power.e_batt_kwh == pytest.approx(
        split.ship.power.e_batt_kwh, abs=1e-11)
    assert sum(e.data.get("cause") == "load_shed" for e in whole_events) == 1
    assert sum(e.data.get("cause") == "load_shed" for e in split_events) == 1


def test_automatic_worker_continues_after_timer_cut():
    state = boundary_state()
    loop = GameLoop(Engine(), state)
    start = state.clock.t
    loop.start()
    try:
        deadline = time.monotonic() + 4
        while state.clock.t <= start and time.monotonic() < deadline:
            time.sleep(.05)
    finally:
        loop.stop()
    assert state.clock.t > start
    assert loop.last_auto_error is None


def test_hibernation_continues_across_timer_cut():
    state = boundary_state()
    loop = GameLoop(Engine(), state)
    start = state.clock.t

    result = repl._execute_hibernate(loop, 2 / Balance.YEAR_S)

    assert result.wake_reason is None
    assert state.clock.t == start + 2
    assert state.ship.systems["comms"].forced_offline
    assert loop._auto_tick_enabled
