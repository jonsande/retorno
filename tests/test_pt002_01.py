"""PT002-01: productive PROLOGUE boot and private stop diagnosis."""

import asyncio

from textual.widgets import Input

from retorno.bootstrap import create_initial_state_prologue
from retorno.core.engine import Engine, OrdinaryCausalAdvanceResult
from retorno.model.systems import SystemState
from retorno.runtime.loop import GameLoop
from retorno.ui_textual.app import RetornoTextualApp


def test_productive_prologue_first_causal_second_keeps_sensors_offline():
    state = create_initial_state_prologue()
    loop = GameLoop(Engine(), state)
    assert state.ship.systems["sensors"].state == SystemState.OFFLINE
    assert loop.step_initial()
    assert (state.clock.t, state.clock.ship_elapsed_s, state.clock.bio_elapsed_s) == (1, 1, 1)
    assert state.ship.systems["sensors"].state == SystemState.OFFLINE
    loop.step(1)
    assert (state.clock.t, state.clock.ship_elapsed_s, state.clock.bio_elapsed_s) == (2, 2, 2)


def test_real_textual_prologue_boot_commands_and_automatic_time(tmp_path, monkeypatch):
    monkeypatch.setenv("RETORNO_SCENARIO", "PROLOGUE")
    app = RetornoTextualApp(force_new_game=True, save_path=str(tmp_path / "pt002-01.dat"),
                            user="pt002-01-disposable")
    app._audio_manager = None
    app._play_startup_sequence = False
    app._startup_panel_blackout = False
    async def run():
        async with app.run_test() as pilot:
            assert app.loop.state.clock.t == 1
            assert app.loop.last_auto_error is None
            await pilot.pause(.2)
            field = app.query_one("#input", Input)
            field.value = "status"
            field.focus()
            await pilot.press("enter")
            await pilot.pause(.1)
            assert app._log_buffer
            await asyncio.sleep(1.2)
            assert app.loop.state.clock.t >= 2
            assert app.loop.state.clock.ship_elapsed_s >= 2
            assert app.loop.state.clock.bio_elapsed_s >= 2
            assert app.loop.last_auto_error is None
            app.loop.last_auto_diagnostic = "private causal detail"
            field.value = "debug status"
            await pilot.press("enter")
            await pilot.pause(.1)
            assert not any("private causal detail" in line for line in app._log_buffer)
            field.value = "debug on"
            await pilot.press("enter")
            await pilot.pause(.1)
            field.value = "debug status"
            await pilot.press("enter")
            await pilot.pause(.1)
            assert any("private causal detail" in line for line in app._log_buffer)

    asyncio.run(run())


def test_automatic_stop_retains_private_coordinator_diagnostic(monkeypatch):
    state = create_initial_state_prologue()
    engine = Engine()

    def blocked(*args, **kwargs):
        return OrdinaryCausalAdvanceResult(1, 0, 1, (), "private causal detail")

    monkeypatch.setattr(engine, "_advance_ordinary_causal_interval", blocked)
    loop = GameLoop(engine, state)
    assert not loop.step_initial()
    assert loop.last_auto_diagnostic == "private causal detail"
    assert all("private causal detail" not in str(event.data)
               for event in state.events.recent)
