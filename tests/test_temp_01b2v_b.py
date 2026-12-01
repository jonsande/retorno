"""TEMP-01B2V-B: confirmed durations and hibernation recovery."""

import math
from types import SimpleNamespace

import pytest

from retorno.cli import repl
from retorno.core.actions import Travel
from retorno.core.engine import Engine
from retorno.model.systems import SystemState
from retorno.runtime.loop import GameLoop, NavigationAdvanceBlocked
from retorno.runtime import loop as loop_module
from tests.temporal_ordinary_probe import base_state
from tests.test_nav_public_physical import public_game
from tests.test_pt001_01_09_scheduler import VirtualTime


def test_offline_life_support_grace_keeps_recovery_but_pauses_auto(monkeypatch):
    state = base_state()
    support = state.ship.systems["life_support"]
    support.health = 0.0
    support.state = SystemState.OFFLINE
    calls = []
    monkeypatch.setattr(repl, "ensure_exploration_recovery",
                        lambda _state, trigger: calls.append(trigger) or [])
    loop = GameLoop(Engine(), state)
    policy = []
    monkeypatch.setattr(loop, "set_auto_tick", policy.append)

    result = repl._execute_hibernate(loop, 1 / repl.Balance.YEAR_S)

    assert not state.os.terminal_lock
    assert state.ship.life_support_offline_s == 1
    assert result.wake_reason is None
    assert calls == ["hibernate_end"]
    assert policy == [False, False]


def test_physical_advance_reports_selected_local_duration():
    state = public_game()
    state.clock.t = state.clock.ship_elapsed_s = 1e9
    state.world.lore_placements.next_non_forced_eval_t = 1e9 + 1000
    engine = Engine()
    engine.apply_action(state, Travel("NOMINAL_B"))

    GameLoop(engine, state).advance_interval(.3)

    assert state.ship.physical_transit is not None
    assert state.clock.last_dt == .3
    assert state.clock.t - 1e9 != .3


def test_hibernation_budget_and_report_use_confirmed_duration():
    state = base_state()
    state.clock.t = state.clock.ship_elapsed_s = 1e9
    state.world.lore_placements.next_non_forced_eval_t = 1e9 + 100
    loop = GameLoop(Engine(), state)
    loop._auto_tick_enabled = False

    result = repl._execute_hibernate(loop, .3 / repl.Balance.YEAR_S)

    assert result.actual_years * repl.Balance.YEAR_S == pytest.approx(.3)
    assert state.clock.t - 1e9 != .3
    assert state.clock.last_dt == .3
    assert not result.woke_early


def test_auto_debt_debits_confirmed_duration_at_advanced_clock(monkeypatch):
    state = base_state()
    state.clock.t = state.clock.ship_elapsed_s = 1e9
    loop = GameLoop(Engine(), state, tick_s=.3)
    clock = VirtualTime()
    loop._stop = clock
    monkeypatch.setattr(loop_module, "time", SimpleNamespace(monotonic=clock.monotonic))
    debts = []
    original_set = loop._set_auto_debt

    def record(seconds):
        debts.append(seconds)
        original_set(seconds)

    def advance(duration):
        state.clock.t += duration
        state.clock.last_dt = duration
        loop._confirmed_advance_s = duration
        clock.set()
        return []

    monkeypatch.setattr(loop, "_set_auto_debt", record)
    monkeypatch.setattr(loop, "advance_interval", advance)
    loop._run()

    assert math.isclose(debts[0], .3)
    assert debts[1] == 0.0
    assert loop.auto_debt_s() == 0.0


def test_partial_hibernation_reports_exception_confirmed_duration(monkeypatch):
    state = base_state()
    state.clock.t = state.clock.ship_elapsed_s = 1e9
    loop = GameLoop(Engine(), state)
    loop._auto_tick_enabled = False

    def partial(_duration, **_kwargs):
        state.clock.t += .3
        state.clock.ship_elapsed_s += .3
        raise NavigationAdvanceBlocked("unresolved cut", .3, [])

    monkeypatch.setattr(loop, "advance_interval", partial)
    result = repl._execute_hibernate(loop, 1 / repl.Balance.YEAR_S)

    assert result.wake_reason == "causal_boundary:unresolved cut"
    assert result.actual_years * repl.Balance.YEAR_S == pytest.approx(.3)
    assert not state.ship.is_hibernating
