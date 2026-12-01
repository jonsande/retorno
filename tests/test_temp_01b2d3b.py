"""Directed alert coordination on the internal ordinary path."""

from copy import deepcopy
import math
import pickle

import pytest

from retorno.config.balance import Balance
from retorno.core.engine import Engine
from retorno.io.save_load import load_single_slot, save_single_slot
from retorno.model.events import EventType
from retorno.model.systems import SystemState
from tests.temporal_ordinary_probe import base_state, job
from tests.test_temp_01b2d2c import local_arrival


def advance(state, seconds):
    result = Engine()._advance_ordinary_causal_interval(state, seconds)
    assert result.blocked_reason is None, result.blocked_reason
    return result


def damaged_distribution(state):
    distribution = state.ship.systems["energy_distribution"]
    distribution.health = .5
    distribution.state = SystemState.DAMAGED
    return distribution


def test_fractional_age_accumulates_across_requests_and_save(tmp_path):
    state = base_state()
    damaged_distribution(state)
    state.clock.t = Balance.BUS_INSTABILITY_AFTER_S
    for _ in range(5):
        advance(state, .2)
    alert = state.events.alerts[EventType.POWER_BUS_INSTABILITY.value]
    assert alert.unacked_s == pytest.approx(1.0)
    slot = tmp_path / "alert.save"
    save_single_slot(state, slot)
    loaded = load_single_slot(slot).state
    assert loaded.events.alerts[alert.alert_key].unacked_s == pytest.approx(1.0)
    advance(loaded, .25)
    assert loaded.events.alerts[alert.alert_key].unacked_s == pytest.approx(1.25)


def test_new_alert_at_bus_frontier_gets_only_following_time():
    state = base_state()
    damaged_distribution(state)
    advance(state, Balance.BUS_INSTABILITY_AFTER_S + .5)
    alert = state.events.alerts[EventType.POWER_BUS_INSTABILITY.value]
    assert alert.first_seen_t == Balance.BUS_INSTABILITY_AFTER_S
    assert alert.unacked_s == pytest.approx(.5)
    assert sum(e.type == EventType.POWER_BUS_INSTABILITY for e in state.events.recent) == 1


def test_disappearing_alert_keeps_pre_completion_age_and_no_duplicates():
    state = base_state()
    job(state, "J1", 2, draw=36)
    advance(state, 5)
    alert = state.events.alerts[EventType.POWER_NET_DEFICIT.value]
    assert not alert.is_active
    assert alert.unacked_s == pytest.approx(2)
    assert sum(e.type == EventType.POWER_NET_DEFICIT for e in state.events.recent) == 1


def test_acknowledgement_and_reactivation():
    state = base_state()
    distribution = damaged_distribution(state)
    state.clock.t = Balance.BUS_INSTABILITY_AFTER_S
    advance(state, .5)
    alert = state.events.alerts[EventType.POWER_BUS_INSTABILITY.value]
    alert.acknowledged = True
    advance(state, .5)
    assert state.events.alerts[alert.alert_key].unacked_s == pytest.approx(.5)
    distribution = state.ship.systems["energy_distribution"]
    distribution.state = SystemState.NOMINAL
    distribution.health = 1.0
    advance(state, .25)
    assert not state.events.alerts[alert.alert_key].is_active
    distribution = state.ship.systems["energy_distribution"]
    distribution.state = SystemState.DAMAGED
    distribution.health = .5
    advance(state, .25)
    current = state.events.alerts[alert.alert_key]
    assert current.is_active and not current.acknowledged
    assert current.unacked_s == pytest.approx(.25)
    assert sum(e.type == EventType.POWER_BUS_INSTABILITY for e in state.events.recent) == 2


def test_large_and_subdivided_alert_age_agree():
    large = base_state()
    damaged_distribution(large)
    split = deepcopy(large)
    advance(large, 122)
    for seconds in (70, 49.5, .25, .25, 2):
        advance(split, seconds)
    key = EventType.POWER_BUS_INSTABILITY.value
    assert large.events.alerts[key].unacked_s == pytest.approx(split.events.alerts[key].unacked_s)
    assert sum(e.type == EventType.POWER_BUS_INSTABILITY for e in large.events.recent) == 1
    assert sum(e.type == EventType.POWER_BUS_INSTABILITY for e in split.events.recent) == 1


def test_soc_alerts_cross_in_both_directions():
    falling = base_state()
    falling.ship.power.e_batt_kwh = 25.001
    job(falling, "J1", 10, draw=10)
    advance(falling, 2)
    notice = falling.events.alerts[EventType.LOW_SOC_NOTICE.value]
    assert notice.is_active
    assert notice.unacked_s == pytest.approx(1.64, abs=1e-8)

    rising = base_state()
    rising.ship.power.e_batt_kwh = 9.999
    rising.ship.power.p_gen_base_kw = 10
    advance(rising, 2)
    warning = rising.events.alerts[EventType.LOW_SOC_WARNING.value]
    assert not warning.is_active
    assert warning.unacked_s == pytest.approx(.36, abs=1e-8)


def test_quality_alert_crosses_in_both_directions():
    falling = base_state()
    falling.ship.power.e_batt_kwh = 31.87
    falling.ship.power.quality_offset = 0
    job(falling, "J1", 10, draw=10)
    advance(falling, 3)
    alert = falling.events.alerts[EventType.LOW_POWER_QUALITY.value]
    assert alert.is_active
    assert alert.unacked_s == pytest.approx(1.8, abs=1e-8)

    rising = base_state()
    rising.ship.power.e_batt_kwh = 29.999
    rising.ship.power.quality_offset = 0
    rising.ship.power.p_gen_base_kw = 10
    advance(rising, 2)
    alert = rising.events.alerts[EventType.LOW_POWER_QUALITY.value]
    assert not alert.is_active
    assert alert.unacked_s == pytest.approx(.36, abs=1e-8)


def test_job_completion_revalidates_electricity_without_transient_notice():
    state = base_state()
    state.ship.power.e_batt_kwh = 31.87
    state.ship.power.quality_offset = 0
    job(state, "J1", 1.2, draw=10)
    result = advance(state, 2)
    assert not any(e.type == EventType.LOW_POWER_QUALITY for e in result.events)
    assert EventType.LOW_POWER_QUALITY.value not in state.events.alerts
    assert not state.events.alerts[EventType.POWER_NET_DEFICIT.value].is_active
    assert state.events.alerts[EventType.POWER_NET_DEFICIT.value].unacked_s == pytest.approx(1.2)


def test_bay_wear_revalidates_maintenance_availability_at_endpoint():
    state = base_state(keep_drone=True)
    state.ship.drones["D1"].battery = .5
    state.ship.drones["D1"].integrity = 1
    state.ship.power.p_gen_base_kw = 10
    bay = state.ship.systems["drone_bay"]
    bay.health = .01
    bay.state = SystemState.CRITICAL
    bay.base_decay_per_s = .01
    advance(state, 2)
    alert = state.events.alerts[EventType.DRONE_BAY_MAINTENANCE_BLOCKED.value]
    assert alert.is_active and 0 < alert.unacked_s < 2
    bay = state.ship.systems["drone_bay"]
    bay.health = 1
    bay.state = SystemState.NOMINAL
    bay.base_decay_per_s = 0
    advance(state, .5)
    assert not state.events.alerts[alert.alert_key].is_active
    assert state.events.alerts[alert.alert_key].unacked_s == alert.unacked_s


def test_drone_decontamination_changes_level_after_inclusive_equality():
    state = base_state(keep_drone=True)
    drone = state.ship.drones["D1"]
    drone.dose_rad = 1.01
    drone.radiation_level = "elevated"
    first = advance(state, 1)
    assert state.ship.drones["D1"].radiation_level == "elevated"
    assert not any(e.data.get("message_key") == "radiation_level_changed"
                   for e in first.events)
    second = advance(state, 1)
    assert state.ship.drones["D1"].radiation_level == "low"
    assert sum(e.data.get("message_key") == "radiation_level_changed"
               and e.data.get("target_id") == "D1"
               for e in second.events) == 1


def test_descending_ship_radiation_reports_effective_levels_once():
    state = base_state()
    local_arrival(state, 10)
    state.world.space.nodes[state.ship.transit_from].radiation_rad_per_s = .01
    state.world.space.nodes[state.ship.transit_to].radiation_rad_per_s = 0
    state.ship.radiation_env_level = "high"
    state.ship.radiation_internal_level = "high"
    result = advance(state, 10)
    changes = [(e.data["metric"], e.data["from_level"], e.data["to_level"])
               for e in result.events
               if e.data.get("message_key") == "radiation_level_changed"]
    assert changes.count(("env", "high", "elevated")) == 1
    assert changes.count(("env", "elevated", "low")) == 1
    assert changes.count(("internal", "elevated", "low")) == 1
    assert state.ship.radiation_env_level == "low"
    assert state.ship.radiation_internal_level == "low"


def test_rejected_candidate_rolls_back_alert_age_and_events(monkeypatch):
    state = base_state()
    state.clock.t = Balance.BUS_INSTABILITY_AFTER_S
    damaged_distribution(state)
    advance(state, .5)
    original = Engine._update_alerts
    def rejected(self, candidate, *args):
        events = original(self, candidate, *args)
        if candidate.clock.t > state.clock.t:
            raise RuntimeError("rejected alert candidate")
        return events
    before = pickle.dumps(state)
    monkeypatch.setattr(Engine, "_update_alerts", rejected)
    result = Engine()._advance_ordinary_causal_interval(state, 1)
    assert result.advanced_s == 0
    assert result.blocked_reason == "RuntimeError: rejected alert candidate"
    assert pickle.dumps(state) == before


def test_terminal_core_shutdown_retains_elapsed_alert_age():
    state = base_state()
    state.clock.t = Balance.BUS_INSTABILITY_AFTER_S
    damaged_distribution(state)
    core = state.ship.systems["core_os"]
    core.health = .00001
    core.state = SystemState.CRITICAL
    core.base_decay_per_s = .01
    result = Engine()._advance_ordinary_causal_interval(state, 1)
    assert state.os.terminal_lock
    assert result.advanced_s > 0
    assert state.events.alerts[EventType.POWER_BUS_INSTABILITY.value].unacked_s == pytest.approx(result.advanced_s)


@pytest.mark.parametrize("job_eta", [1.0, math.nextafter(1.0, 0.0)])
def test_final_opportunities_run_once_for_exact_and_arithmetic_closure(monkeypatch, job_eta):
    import retorno.core.engine as engine_module
    import retorno.core.structural_recovery as structural
    state = base_state()
    state.clock.t = 1e9
    state.world.lore_placements.next_non_forced_eval_t = 1e12
    damaged_distribution(state)
    job(state, "J1", job_eta)
    calls = []
    original_lore = engine_module.run_lore_scheduler_tick
    original_radio = engine_module.retry_radio_opportunities
    original_recovery = structural.advance_recovery_plans

    def lore(candidate, **flags):
        calls.append(("lore", flags))
        return original_lore(candidate, **flags)

    def radio(candidate):
        calls.append(("radio", None))
        return original_radio(candidate)

    def recovery(candidate):
        calls.append(("recovery", None))
        return original_recovery(candidate)

    monkeypatch.setattr(engine_module, "run_lore_scheduler_tick", lore)
    monkeypatch.setattr(engine_module, "retry_radio_opportunities", radio)
    monkeypatch.setattr(structural, "advance_recovery_plans", recovery)
    result = advance(state, 1.0)
    assert (result.advanced_s, result.remaining_s) == (1.0, 0.0)
    assert state.clock.t == 1e9 + 1.0
    assert calls == [("lore", {"evaluate_non_forced": False}),
                     ("recovery", None), ("radio", None)]
    assert state.events.alerts[EventType.POWER_BUS_INSTABILITY.value].unacked_s == job_eta


def test_arithmetic_endpoint_coincides_with_scheduled_lore(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    state.clock.t = 1e9
    state.world.lore_placements.next_non_forced_eval_t = 1e9 + 1.0
    job(state, "J1", math.nextafter(1.0, 0.0))
    calls = []
    original = engine_module.run_lore_scheduler_tick

    def lore(candidate, **flags):
        calls.append(flags)
        return original(candidate, **flags)

    monkeypatch.setattr(engine_module, "run_lore_scheduler_tick", lore)
    result = advance(state, 1.0)
    assert result.remaining_s == 0.0
    assert state.world.lore_placements.eval_seq == 1
    assert calls == [{"evaluate_forced": False}, {"evaluate_non_forced": False}]


def test_real_job_frontier_in_arithmetic_residue_is_not_erased(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    state.clock.t = 1e9
    state.world.lore_placements.next_non_forced_eval_t = 1e12
    job(state, "J1", math.nextafter(1.0, 0.0))
    job(state, "J2", 1.0)
    calls = []
    monkeypatch.setattr(engine_module, "retry_radio_opportunities",
                        lambda candidate: calls.append("final") or [])
    result = Engine()._advance_ordinary_causal_interval(state, 1.0)
    assert result.advanced_s == math.nextafter(1.0, 0.0)
    assert result.remaining_s > 0.0 and "TemporalResolutionError" in result.blocked_reason
    assert state.jobs.jobs["J2"].eta_s == result.remaining_s
    assert calls == []


def test_terminal_endpoint_skips_final_opportunities(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    state.clock.t = 1e9
    state.world.lore_placements.next_non_forced_eval_t = 1e12
    job(state, "J1", math.nextafter(1.0, 0.0))
    original = Engine._apply_critical_system_consequences
    calls = []

    def terminal(self, candidate, seconds, **kwargs):
        result = original(self, candidate, seconds, **kwargs)
        if candidate.clock.t == 1e9 + 1.0:
            candidate.os.terminal_lock = True
            candidate.os.terminal_reason = "test terminal"
        return result

    monkeypatch.setattr(Engine, "_apply_critical_system_consequences", terminal)
    monkeypatch.setattr(engine_module, "retry_radio_opportunities",
                        lambda candidate: calls.append("final") or [])
    result = Engine()._advance_ordinary_causal_interval(state, 1.0)
    assert state.os.terminal_lock
    assert result.advanced_s == math.nextafter(1.0, 0.0)
    assert result.remaining_s > 0.0 and "terminal survival" in result.blocked_reason
    assert calls == []


def test_failed_arithmetic_final_opportunity_rolls_back_alert_age(monkeypatch):
    import retorno.core.engine as engine_module
    state = base_state()
    state.clock.t = 1e9
    state.world.lore_placements.next_non_forced_eval_t = 1e12
    damaged_distribution(state)
    job(state, "J1", math.nextafter(1.0, 0.0))
    before = pickle.dumps(state)

    def fail(candidate):
        candidate.meta.rng_counter += 1
        raise RuntimeError("final radio failed")

    monkeypatch.setattr(engine_module, "retry_radio_opportunities", fail)
    result = Engine()._advance_ordinary_causal_interval(state, 1.0)
    assert result.advanced_s == 0.0 and result.events == ()
    assert "final radio failed" in result.blocked_reason
    assert pickle.dumps(state) == before
