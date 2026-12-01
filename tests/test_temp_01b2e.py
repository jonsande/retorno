"""Productive ordinary causal routing and partial-outcome regressions."""

import pytest

from retorno.core.engine import Engine, OrdinaryAdvanceStopped
from retorno.cli import repl
from retorno.core.actions import Travel
from retorno.core.nav_physics import LIGHT_YEAR_M
from retorno.io.save_load import load_single_slot, save_single_slot
from retorno.model.events import EventType
from retorno.model.jobs import JobStatus
from retorno.runtime.loop import GameLoop, NavigationAdvanceBlocked
from retorno.ui_textual import presenter
from tests.temporal_ordinary_probe import base_state, job
from tests.test_temp_01b2b import local_arrival
from tests.test_nav_public_physical import public_game
from tests.test_temp_01b2d2c import set_health


def test_productive_probe_job_arrival_load_and_queue():
    state = base_state()
    job(state, "J1", 2, owner="same", draw=36)
    job(state, "J2", 4, status=JobStatus.QUEUED, owner="same")
    local_arrival(state, 5)
    events = GameLoop(Engine(), state).advance_interval(10)
    assert [(e.type, e.t) for e in events if e.type in {
        EventType.JOB_COMPLETED, EventType.ARRIVED
    }] == [(EventType.JOB_COMPLETED, 2), (EventType.ARRIVED, 5),
          (EventType.JOB_COMPLETED, 6)]
    assert state.ship.power.e_batt_kwh == pytest.approx(49.98)
    assert state.jobs.jobs["J2"].status == JobStatus.COMPLETED


def test_stop_predicate_and_single_step_observe_first_frontier():
    state = base_state()
    job(state, "J1", 2)
    loop = GameLoop(Engine(), state)
    seen = []
    events = loop.advance_interval(10, stop_when=lambda current, batch: (
        seen.append((current.clock.t, tuple(batch))) or
        any(e.type == EventType.JOB_COMPLETED for e in batch)))
    assert state.clock.t == 2
    assert state.clock.last_dt == 2
    assert len(events) == 1
    assert seen[-1][0] == 2
    second = base_state()
    job(second, "J1", 2)
    GameLoop(Engine(), second).advance_interval(10, single_causal_step=True)
    assert second.clock.t == 2


def test_legacy_local_arrival_stops_inside_request():
    state = base_state()
    local_arrival(state, 5)
    events = GameLoop(Engine(), state).advance_interval(10, stop_at_arrival=True)
    assert state.clock.t == 5
    assert sum(e.type == EventType.ARRIVED for e in events) == 1


def test_partial_block_keeps_confirmed_events_and_save(tmp_path, monkeypatch):
    state = base_state()
    job(state, "J1", 2)
    engine = Engine()
    original = engine._advance_ordinary_causal_candidate

    def fail_after_first(candidate, horizon, **kwargs):
        if candidate.clock.t == 2:
            raise RuntimeError("private internal detail")
        return original(candidate, horizon, **kwargs)

    monkeypatch.setattr(engine, "_advance_ordinary_causal_candidate", fail_after_first)
    loop = GameLoop(engine, state)
    with pytest.raises(NavigationAdvanceBlocked) as caught:
        loop.advance_interval(10)
    assert caught.value.elapsed_s == 2
    assert len(caught.value.events) == 1
    assert "private internal detail" not in str(caught.value)
    assert caught.value.diagnostic and "private internal detail" in caught.value.diagnostic
    assert state.clock.t == 2
    slot = tmp_path / "partial.save"
    save_single_slot(state, slot)
    loaded = load_single_slot(slot).state
    assert loaded.jobs.jobs["J1"].status == JobStatus.COMPLETED
    GameLoop(Engine(), loaded).advance_interval(8)
    assert loaded.clock.t == 10


def test_direct_tick_exposes_partial_result(monkeypatch):
    state = base_state()
    job(state, "J1", 2)
    engine = Engine()
    original = engine._advance_ordinary_causal_candidate

    def fail_after_first(candidate, horizon, **kwargs):
        if candidate.clock.t == 2:
            raise RuntimeError("blocked")
        return original(candidate, horizon, **kwargs)

    monkeypatch.setattr(engine, "_advance_ordinary_causal_candidate", fail_after_first)
    with pytest.raises(OrdinaryAdvanceStopped) as caught:
        engine.tick(state, 10)
    assert caught.value.result.advanced_s == 2
    assert len(caught.value.result.events) == 1
    assert state.clock.t == 2
    assert state.clock.last_dt == 2


def test_terminal_at_horizon_is_confirmed_and_early_terminal_stops(monkeypatch):
    original = Engine._apply_critical_system_consequences

    def terminal_at_two(self, candidate, seconds, **kwargs):
        events = original(self, candidate, seconds, **kwargs)
        if candidate.clock.t == 2:
            candidate.os.terminal_lock = True
            candidate.os.terminal_reason = "test terminal"
        return events

    monkeypatch.setattr(Engine, "_apply_critical_system_consequences", terminal_at_two)
    at_horizon = base_state()
    job(at_horizon, "J1", 2)
    GameLoop(Engine(), at_horizon).advance_interval(2)
    assert at_horizon.clock.t == 2 and at_horizon.os.terminal_lock

    before_horizon = base_state()
    job(before_horizon, "J1", 2)
    with pytest.raises(NavigationAdvanceBlocked) as caught:
        GameLoop(Engine(), before_horizon).advance_interval(10)
    assert caught.value.terminal
    assert caught.value.elapsed_s == 2
    assert before_horizon.clock.t == 2
    assert repl.physical_boundary_reason("es", str(caught.value)) == (
        "La supervivencia ha terminado")


def test_hibernation_classifies_ordinary_terminal_as_wake(monkeypatch):
    original = Engine._apply_critical_system_consequences

    def terminal_at_two(self, candidate, seconds, **kwargs):
        events = original(self, candidate, seconds, **kwargs)
        if candidate.clock.t == 2:
            candidate.os.terminal_lock = True
            candidate.os.terminal_reason = "test terminal"
        return events

    monkeypatch.setattr(Engine, "_apply_critical_system_consequences", terminal_at_two)
    state = base_state()
    job(state, "J1", 2)
    result = repl._execute_hibernate(GameLoop(Engine(), state), 10 / repl.Balance.YEAR_S)
    assert result.wake_reason == "terminal:survival"
    assert state.clock.t == 2
    assert not state.ship.is_hibernating
    assert not any(event.data.get("end_reason") == "causal_boundary"
                   for _, event in result.events_to_render)


def test_physical_arrival_continues_with_ordinary_causal_time():
    state = public_game(1e6 / LIGHT_YEAR_M)
    engine = Engine()
    quote = engine.estimate_travel_profile(state, "NOMINAL_B")
    assert quote is not None
    engine.apply_action(state, Travel("NOMINAL_B"))
    events = GameLoop(engine, state).advance_interval(quote.total_galactic_s + 3)
    assert sum(event.type == EventType.ARRIVED for event in events) == 1
    assert state.ship.physical_transit is None
    assert state.clock.t == pytest.approx(quote.total_galactic_s + 3)


def test_cli_and_textual_present_each_confirmed_job_once(capsys):
    state = base_state()
    job(state, "J1", 2)
    events = GameLoop(Engine(), state).advance_interval(10)
    pairs = [("step", event) for event in events]
    repl.render_events(state, pairs)
    cli = capsys.readouterr().out
    textual = "\n".join(presenter.format_event_lines(state, pairs))
    assert cli.count("Cargo manifest updated") == 1
    assert textual.count("Cargo manifest updated") == 1
    assert sum(event.type == EventType.JOB_COMPLETED for event in state.events.recent) == 1


def test_advanced_clock_unsupported_strict_health_cut_is_public_and_atomic():
    state = base_state()
    state.clock.t = state.clock.ship_elapsed_s = 1e16
    state.world.lore_placements.next_non_forced_eval_t = 1e16 + 100
    set_health(state, "sensors", .85, 1e-8)
    with pytest.raises(NavigationAdvanceBlocked) as caught:
        GameLoop(Engine(), state).advance_interval(2)
    assert caught.value.elapsed_s == 0
    assert caught.value.events == []
    assert not caught.value.terminal
    assert "TemporalResolutionError" in caught.value.diagnostic
    assert "TemporalResolutionError" not in str(caught.value)
    assert state.clock.t == 1e16
    assert state.ship.systems["sensors"].health == .85


def test_initial_auto_frame_stops_on_terminal_at_horizon(monkeypatch):
    original = Engine._apply_critical_system_consequences

    def terminal_at_one(self, candidate, seconds, **kwargs):
        events = original(self, candidate, seconds, **kwargs)
        if candidate.clock.t == 1:
            candidate.os.terminal_lock = True
            candidate.os.terminal_reason = "test terminal"
        return events

    monkeypatch.setattr(Engine, "_apply_critical_system_consequences", terminal_at_one)
    state = base_state()
    loop = GameLoop(Engine(), state)
    assert not loop.step_initial()
    assert state.clock.t == 1
    assert not loop._auto_tick_enabled
    assert not any(event.type == EventType.BOOT_BLOCKED
                   for event in state.events.recent)


@pytest.mark.parametrize("tick_s", [1, 3])
def test_initial_terminal_events_reach_cli_and_textual_once(monkeypatch, capsys, tick_s):
    original = Engine._apply_critical_system_consequences

    def terminal_at_one(self, candidate, seconds, **kwargs):
        events = original(self, candidate, seconds, **kwargs)
        if candidate.clock.t == 1:
            candidate.os.terminal_lock = True
            candidate.os.terminal_reason = "test terminal"
        return events

    monkeypatch.setattr(Engine, "_apply_critical_system_consequences", terminal_at_one)
    for consumer in ("cli", "textual"):
        state = base_state()
        job(state, "J1", 1)
        loop = GameLoop(Engine(), state, tick_s=tick_s)
        assert not loop.step_initial()
        assert state.clock.t == 1
        pairs = loop.drain_events()
        assert sum(event.type == EventType.JOB_COMPLETED for _, event in pairs) == 1
        if consumer == "cli":
            repl.render_events(state, pairs)
            output = capsys.readouterr().out
        else:
            output = "\n".join(presenter.format_event_lines(state, pairs))
        assert output.count("Cargo manifest updated") == 1
        assert loop.drain_events() == []


def test_initial_nonterminal_events_are_queued_once():
    state = base_state()
    job(state, "J1", 1)
    loop = GameLoop(Engine(), state)
    assert loop.step_initial()
    assert sum(event.type == EventType.JOB_COMPLETED
               for _, event in loop.drain_events()) == 1
    assert loop.drain_events() == []


@pytest.mark.parametrize("outcome", ["terminal", "technical", "normal", "interrupted"])
def test_hibernate_end_recovery_only_on_viable_wake(monkeypatch, outcome):
    state = base_state()
    duration = 2
    if outcome == "terminal":
        original = Engine._apply_critical_system_consequences

        def terminal_at_one(self, candidate, seconds, **kwargs):
            events = original(self, candidate, seconds, **kwargs)
            if candidate.clock.t == 1:
                candidate.os.terminal_lock = True
                candidate.os.terminal_reason = "test terminal"
            return events

        monkeypatch.setattr(Engine, "_apply_critical_system_consequences", terminal_at_one)
        job(state, "J1", 1)
    elif outcome == "technical":
        state.clock.t = state.clock.ship_elapsed_s = 1e16
        state.world.lore_placements.next_non_forced_eval_t = 1e16 + 100
        set_health(state, "sensors", .85, 1e-8)
    elif outcome == "interrupted":
        job(state, "J1", 1)
        monkeypatch.setattr(
            repl, "_hibernate_interrupt_reason",
            lambda current, _batch, _low_battery: (
                "emergency:test" if current.clock.t >= 1 else None))

    calls = []
    original_recovery = repl.ensure_exploration_recovery

    def recovery(current, trigger):
        calls.append(trigger)
        return original_recovery(current, trigger)

    monkeypatch.setattr(repl, "ensure_exploration_recovery", recovery)
    loop = GameLoop(Engine(), state)
    result = repl._execute_hibernate(loop, duration / repl.Balance.YEAR_S)
    if outcome == "terminal":
        assert result.wake_reason == "terminal:survival"
    elif outcome == "technical":
        assert result.wake_reason.startswith("causal_boundary:")
        assert state.clock.t == 1e16
    elif outcome == "interrupted":
        assert result.wake_reason == "emergency:test"
    else:
        assert result.wake_reason is None
    assert calls == (["hibernate_end"] if outcome in {"normal", "interrupted"} else [])


def test_step_preserves_coordinator_confirmed_local_duration(monkeypatch):
    state = base_state()
    state.clock.t = 1e9
    loop = GameLoop(Engine(), state)

    def confirmed(_duration):
        state.clock.t += .1
        state.clock.last_dt = .1
        return []

    monkeypatch.setattr(loop, "advance_interval", confirmed)
    loop.step(.1)
    assert state.clock.t - 1e9 != .1
    assert state.clock.last_dt == .1
