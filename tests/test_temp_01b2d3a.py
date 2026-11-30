"""Drone maintenance and endpoint transitions on the internal ordinary path."""

from copy import deepcopy
import math
import pickle

import pytest

from retorno.core.engine import Engine
from retorno.cli.repl import render_events
from retorno.model.drones import DroneLocation, DroneStatus
from retorno.model.events import EventType
from retorno.model.jobs import Job, JobStatus, JobType, RiskProfile, TargetRef
from retorno.io.save_load import load_single_slot, save_single_slot
from retorno.model.os import Locale
from retorno.model.systems import SystemState
from tests.temporal_ordinary_probe import base_state, job


def advance(state, seconds):
    return Engine()._advance_ordinary_causal_interval(state, seconds)


def repair_state():
    state = base_state(keep_drone=True)
    state.ship.drones["D1"].integrity = 0.0
    state.ship.cargo_scrap = 40
    return state


def deployed_state(*, battery, autorecall=False):
    state = base_state(keep_drone=True)
    drone = state.ship.drones["D1"]
    drone.status = DroneStatus.DEPLOYED
    drone.battery = battery
    drone.autorecall_enabled = autorecall
    return state


def test_repair_earned_before_bay_shed_and_subdivision():
    large = repair_state()
    power = large.ship.power
    power.e_batt_kwh = 20
    power.p_discharge_max_kw = 10
    power.quality_offset = -0.010000000000000009
    bay = large.ship.systems["drone_bay"]
    bay.priority = 100
    bay.p_nom_kw = 5
    split = deepcopy(large)
    result = advance(large, 12)
    assert result.blocked_reason is None
    assert large.ship.systems["drone_bay"].forced_offline
    assert large.ship.drones["D1"].integrity == pytest.approx(0.5)
    assert large.ship.cargo_scrap == 30
    for seconds in (4, 6, 2):
        assert advance(split, seconds).blocked_reason is None
    assert split.ship.drones["D1"].integrity == large.ship.drones["D1"].integrity
    assert split.ship.cargo_scrap == large.ship.cargo_scrap


def test_bay_restoration_only_credits_following_interval():
    state = repair_state()
    bay = state.ship.systems["drone_bay"]
    bay.health = 0.0
    bay.state = SystemState.OFFLINE
    assert advance(state, 3).blocked_reason is None
    assert state.ship.drones["D1"].integrity == 0
    state.ship.systems["drone_bay"].health = 1.0
    state.ship.systems["drone_bay"].state = SystemState.NOMINAL
    assert advance(state, 2).blocked_reason is None
    assert state.ship.drones["D1"].integrity == pytest.approx(0.1)
    assert state.ship.cargo_scrap == 38


def test_bay_health_cut_preserves_prior_repair():
    state = repair_state()
    bay = state.ship.systems["drone_bay"]
    bay.health = 0.86
    bay.base_decay_per_s = 0.01
    result = advance(state, 2)
    assert result.blocked_reason is None
    assert state.ship.systems["drone_bay"].state == SystemState.LIMITED
    assert state.ship.drones["D1"].integrity > 0
    assert state.ship.cargo_scrap == 38


def test_multiple_repair_drones_use_scrap_once_and_persist_progress():
    state = repair_state()
    second = deepcopy(state.ship.drones["D1"])
    second.drone_id = "D2"
    state.ship.drones["D2"] = second
    state.ship.cargo_scrap = 3
    assert advance(state, 1.5).blocked_reason is None
    assert state.ship.cargo_scrap == 1
    saved = pickle.loads(pickle.dumps(state))
    assert advance(saved, 2).blocked_reason is None
    assert saved.ship.cargo_scrap == 0
    assert saved.ship.drones["D1"].integrity > saved.ship.drones["D2"].integrity


def test_low_battery_and_empty_are_separate_selected_events():
    state = deployed_state(battery=0.1501)
    first = advance(state, 10)
    assert first.blocked_reason is None
    assert state.ship.drones["D1"].low_battery_warned
    assert state.ship.drones["D1"].status == DroneStatus.DEPLOYED
    assert any(event.type == EventType.DRONE_LOW_BATTERY for event in first.events)
    state.ship.drones["D1"].battery = 0.0001
    second = advance(state, 10)
    assert second.blocked_reason is None
    assert state.ship.drones["D1"].status == DroneStatus.DISABLED
    assert any(event.type == EventType.DRONE_DISABLED for event in second.events)


def test_low_battery_notice_does_not_precede_its_frontier():
    state = deployed_state(battery=0.1501)
    first = advance(state, 4.999)
    assert first.blocked_reason is None
    assert not state.ship.drones["D1"].low_battery_warned
    assert not any(event.type == EventType.DRONE_LOW_BATTERY for event in first.events)
    second = advance(state, 0.002)
    assert second.blocked_reason is None
    assert state.ship.drones["D1"].low_battery_warned


def test_autorecall_cut_precedes_late_job_and_debits_prior_eta():
    state = deployed_state(battery=0.1001, autorecall=True)
    work = job(state, "J1", 10, owner="D1")
    result = advance(state, 6)
    assert result.blocked_reason is None
    assert state.jobs.jobs["J1"].eta_s == pytest.approx(4)
    assert any(state.jobs.jobs[key].job_type == JobType.RECALL_DRONE
               for key in state.jobs.active_job_ids)


@pytest.mark.parametrize("eta,expected", [(4, JobStatus.COMPLETED),
                                           (5, JobStatus.COMPLETED),
                                           (6, JobStatus.RUNNING)])
def test_autorecall_order_against_job_completion(eta, expected):
    state = deployed_state(battery=0.1001, autorecall=True)
    job(state, "J1", eta, owner="D1")
    result = advance(state, 5)
    assert result.blocked_reason is None
    assert state.jobs.jobs["J1"].status == expected
    assert any(state.jobs.jobs[key].job_type == JobType.RECALL_DRONE
               for key in state.jobs.active_job_ids)
    assert sum(event.type == EventType.JOB_COMPLETED and event.data.get("job_key") == "J1"
               for event in result.events) == (expected == JobStatus.COMPLETED)


@pytest.mark.parametrize("generation,energy,expected_gain", [
    (10.0, 50.0, 0.05), (0.0, 50.0, 0.0125), (0.0, 25.0, 0.0),
])
def test_causal_drone_charging_respects_normal_slow_and_reserve(
    generation, energy, expected_gain,
):
    state = base_state(keep_drone=True)
    state.ship.drones["D1"].battery = 0.0
    state.ship.power.p_gen_base_kw = generation
    state.ship.power.e_batt_kwh = energy
    result = advance(state, 10)
    assert result.blocked_reason is None
    assert state.ship.drones["D1"].battery == pytest.approx(expected_gain)


def test_mixed_drone_probe_crosses_bay_and_reserve():
    state = repair_state()
    second = deepcopy(state.ship.drones["D1"])
    second.drone_id = "D2"
    second.status = DroneStatus.DEPLOYED
    second.integrity = 1.0
    second.battery = 0.1001
    second.autorecall_enabled = True
    state.ship.drones["D2"] = second
    bay = state.ship.systems["drone_bay"]
    bay.health = 0.86
    bay.base_decay_per_s = 0.01
    job(state, "J1", 20, owner="D2")
    result = advance(state, 12)
    assert result.blocked_reason is None
    assert state.ship.systems["drone_bay"].state == SystemState.LIMITED
    assert state.ship.drones["D1"].integrity > 0
    assert state.jobs.jobs["J1"].eta_s == pytest.approx(8)
    assert any(state.jobs.jobs[key].job_type == JobType.RECALL_DRONE
               for key in state.jobs.active_job_ids)


def test_bay_wear_revalidates_running_reserve_and_refunds_once():
    state = deployed_state(battery=0.13082, autorecall=True)
    drone = state.ship.drones["D1"]
    drone.autorecall_threshold = 0.05
    target = state.ship.systems["sensors"]
    target.health = 0.5
    Engine()._apply_health_state(target, state, [], cause="degradation")
    drone.location = DroneLocation("ship_sector", target.sector_id)
    bay = state.ship.systems["drone_bay"]
    bay.health = 0.86
    bay.base_decay_per_s = 0.01
    work = Job("J1", JobType.REPAIR_SYSTEM, JobStatus.RUNNING, 10,
               owner_id="D1", target=TargetRef("ship_system", "sensors"),
               params={"drone_id": "D1", "repair_scrap": 3,
                       "required_operator_location_kind": "ship_sector",
                       "required_operator_location_id": target.sector_id})
    state.jobs.jobs["J1"] = work
    state.jobs.active_job_ids.append("J1")
    scrap_before = state.ship.cargo_scrap
    result = advance(state, 2)
    assert result.blocked_reason is None
    assert state.jobs.jobs["J1"].status == JobStatus.CANCELLED
    assert state.ship.cargo_scrap == scrap_before + 3
    assert state.jobs.jobs["J1"].eta_s > 0
    assert any(event.data.get("reason") == "drone_return_reserve"
               for event in result.events)
    assert advance(state, 0).blocked_reason is None
    assert state.ship.cargo_scrap == scrap_before + 3


def test_battery_empty_tie_interrupts_drone_job_after_eta_debit(capsys):
    state = deployed_state(battery=0.0001, autorecall=False)
    drone = state.ship.drones["D1"]
    target = state.ship.systems["sensors"]
    target.health = 0.5
    Engine()._apply_health_state(target, state, [], cause="degradation")
    drone.location = DroneLocation("ship_sector", target.sector_id)
    work = Job("J1", JobType.REPAIR_SYSTEM, JobStatus.RUNNING, 5,
               owner_id="D1", target=TargetRef("ship_system", "sensors"),
               params={"drone_id": "D1", "repair_scrap": 3,
                       "required_operator_location_kind": "ship_sector",
                       "required_operator_location_id": target.sector_id})
    state.jobs.jobs["J1"] = work
    state.jobs.active_job_ids.append("J1")
    scrap_before = state.ship.cargo_scrap
    result = advance(state, 5)
    assert result.blocked_reason is None
    assert state.ship.drones["D1"].status == DroneStatus.DISABLED
    assert state.jobs.jobs["J1"].status == JobStatus.FAILED
    assert state.jobs.jobs["J1"].eta_s == 0
    assert state.ship.cargo_scrap == scrap_before + 3
    assert any(event.data.get("message_key") == "job_failed_drone_disabled"
               for event in result.events)
    assert not any(event.type == EventType.JOB_COMPLETED for event in result.events)
    failure = next(event for event in result.events
                   if event.data.get("message_key") == "job_failed_drone_disabled")
    state.os.locale = Locale.ES
    render_events(state, [failure])
    assert "Trabajo de dron interrumpido" in capsys.readouterr().out


def test_critical_bay_repair_rng_and_scrap_match_subdivision():
    large = repair_state()
    large.ship.systems["drone_bay"].health = 0.1
    Engine()._apply_health_state(large.ship.systems["drone_bay"], large, [], cause="degradation")
    second = deepcopy(large.ship.drones["D1"])
    second.drone_id = "D2"
    large.ship.drones["D2"] = second
    split = deepcopy(large)
    assert advance(large, 5).blocked_reason is None
    for _ in range(5):
        assert advance(split, 1).blocked_reason is None
    assert large.ship.cargo_scrap == split.ship.cargo_scrap
    assert large.meta.rng_counter == split.meta.rng_counter
    assert {key: (drone.integrity, drone.passive_repair_progress_s)
            for key, drone in large.ship.drones.items()} == {
                key: (drone.integrity, drone.passive_repair_progress_s)
                for key, drone in split.ship.drones.items()}


def test_terminal_core_shutdown_keeps_prior_repair_and_stops_new_return():
    state = repair_state()
    second = deepcopy(state.ship.drones["D1"])
    second.drone_id = "D2"
    second.status = DroneStatus.DEPLOYED
    second.integrity = 1.0
    second.battery = 0.1001
    state.ship.drones["D2"] = second
    core = state.ship.systems["core_os"]
    core.health = 0.02
    core.base_decay_per_s = 0.01
    result = advance(state, 10)
    assert result.blocked_reason == "terminal survival: core_os_offline"
    assert state.ship.drones["D1"].integrity > 0
    assert not any(state.jobs.jobs[key].job_type == JobType.RECALL_DRONE
                   for key in state.jobs.active_job_ids)


def test_dose_threshold_splits_decay_and_decontamination():
    large = deployed_state(battery=1)
    large.world.space.nodes[large.world.current_node_id].radiation_rad_per_s = 0.2
    large.ship.drones["D1"].dose_rad = 0.8
    split = deepcopy(large)
    assert advance(large, 4).blocked_reason is None
    for _ in range(4):
        assert advance(split, 1).blocked_reason is None
    assert large.ship.drones["D1"].dose_rad == pytest.approx(split.ship.drones["D1"].dose_rad)
    assert large.ship.drones["D1"].integrity == pytest.approx(split.ship.drones["D1"].integrity)


def test_docked_decontamination_band_matches_subdivision():
    large = base_state(keep_drone=True)
    large.ship.drones["D1"].dose_rad = 1.05
    split = deepcopy(large)
    assert advance(large, 10).blocked_reason is None
    for seconds in (4, 1, 5):
        assert advance(split, seconds).blocked_reason is None
    assert large.ship.drones["D1"].dose_rad == pytest.approx(
        split.ship.drones["D1"].dose_rad)
    assert large.ship.drones["D1"].radiation_level == split.ship.drones["D1"].radiation_level


def test_drone_candidate_rollback_includes_resources_and_rng(monkeypatch):
    state = repair_state()
    state.ship.systems["drone_bay"].health = 0.1
    Engine()._apply_health_state(
        state.ship.systems["drone_bay"], state, [], cause="degradation")
    before = pickle.dumps(state)
    engine = Engine()
    original = engine._update_drone_maintenance

    def rejected(*args, **kwargs):
        original(*args, **kwargs)
        assert args[0].meta.rng_counter > state.meta.rng_counter
        raise RuntimeError("rejected maintenance candidate")

    monkeypatch.setattr(engine, "_update_drone_maintenance", rejected)
    result = engine._advance_ordinary_causal_interval(state, 2)
    assert result.advanced_s == 0
    assert result.blocked_reason == "RuntimeError: rejected maintenance candidate"
    assert pickle.dumps(state) == before


def disabled_work_state(*, queued_eta=8):
    state = deployed_state(battery=0.5)
    drone = state.ship.drones["D1"]
    drone.status = DroneStatus.DISABLED
    drone.location = DroneLocation("ship_sector", "ENG-R1")
    active = Job("J1", JobType.MOVE_DRONE, JobStatus.RUNNING, 9,
                 owner_id="D1", target=TargetRef("ship_sector", "MED-L1"),
                 params={"emergency": True}, risk=RiskProfile(p_fail_per_s=0.1),
                 power_draw_kw=5, emergency_hazard_threshold=3)
    queued = Job("J2", JobType.REPAIR_SYSTEM, JobStatus.QUEUED, queued_eta,
                 owner_id="D1", target=TargetRef("ship_system", "sensors"),
                 params={"drone_id": "D1", "repair_scrap": 3}, power_draw_kw=5)
    state.jobs.jobs.update(J1=active, J2=queued)
    state.jobs.active_job_ids.extend(("J1", "J2"))
    return state


@pytest.mark.parametrize("queued_eta,seconds", [(8, 2), (0, 0)])
def test_disabled_owner_rejects_active_and_queued_without_work_or_double_refund(
    queued_eta, seconds,
):
    state = disabled_work_state(queued_eta=queued_eta)
    before_energy = state.ship.power.e_batt_kwh
    before_scrap = state.ship.cargo_scrap
    result = advance(state, seconds)
    assert result.blocked_reason is None
    assert [state.jobs.jobs[key].status for key in ("J1", "J2")] == [
        JobStatus.FAILED, JobStatus.FAILED]
    assert state.jobs.jobs["J1"].eta_s == 9
    assert state.jobs.jobs["J1"].emergency_hazard_accumulated == 0
    assert state.jobs.jobs["J2"].eta_s == queued_eta
    assert state.ship.power.e_batt_kwh == pytest.approx(before_energy)
    assert state.ship.cargo_scrap == before_scrap + 3
    assert state.ship.drones["D1"].location.id == "ENG-R1"
    assert sum(event.data.get("message_key") == "job_failed_drone_disabled"
               for event in result.events) == 2
    assert not any(event.type == EventType.JOB_COMPLETED for event in result.events)
    assert advance(state, 0).blocked_reason is None
    assert state.ship.cargo_scrap == before_scrap + 3


def test_disabled_owner_zero_eta_move_does_not_apply_effect():
    state = disabled_work_state()
    state.jobs.jobs["J1"].eta_s = 0
    result = advance(state, 0)
    assert result.blocked_reason is None
    assert state.jobs.jobs["J1"].status == JobStatus.FAILED
    assert state.ship.drones["D1"].location.id == "ENG-R1"
    assert not any(event.type == EventType.JOB_COMPLETED for event in result.events)


def test_disabled_owner_can_start_queued_reboot_after_interruption():
    state = disabled_work_state()
    reboot = Job("J3", JobType.REBOOT_DRONE, JobStatus.QUEUED, 5,
                 owner_id="D1", target=TargetRef("drone", "D1"),
                 params={"drone_id": "D1"})
    state.jobs.jobs["J3"] = reboot
    state.jobs.active_job_ids.append("J3")
    result = advance(state, 1)
    assert result.blocked_reason is None
    assert state.jobs.jobs["J3"].status == JobStatus.RUNNING
    assert state.jobs.jobs["J3"].eta_s == pytest.approx(4)
    assert state.jobs.jobs["J1"].status == JobStatus.FAILED


def test_disabled_owner_zero_eta_reboot_can_restore_drone(monkeypatch):
    state = disabled_work_state()
    state.ship.drones["D1"].integrity = 1
    reboot = Job("J3", JobType.REBOOT_DRONE, JobStatus.QUEUED, 0,
                 owner_id="D1", target=TargetRef("drone", "D1"),
                 params={"drone_id": "D1"})
    state.jobs.jobs["J3"] = reboot
    state.jobs.active_job_ids.append("J3")
    monkeypatch.setattr(Engine, "_job_rng", lambda *_: type("Rng", (), {"random": lambda self: 0})())
    result = advance(state, 0)
    assert result.blocked_reason is None
    assert state.jobs.jobs["J3"].status == JobStatus.COMPLETED
    assert state.ship.drones["D1"].status == DroneStatus.DOCKED


def test_disabled_owner_revalidation_survives_save_load(tmp_path):
    state = disabled_work_state(queued_eta=8)
    slot = tmp_path / "disabled.sav"
    save_single_slot(state, slot)
    loaded = load_single_slot(slot).state
    result = advance(loaded, 2)
    assert result.blocked_reason is None
    assert loaded.jobs.jobs["J2"].status == JobStatus.FAILED
    assert loaded.jobs.jobs["J2"].eta_s == 8
    assert loaded.jobs.jobs["J1"].eta_s == 9
    assert loaded.jobs.jobs["J1"].emergency_hazard_accumulated == 0
    assert loaded.ship.drones["D1"].location.id == "ENG-R1"


@pytest.mark.parametrize("module", ["reinforced_frame", "rapid_maneuver_module"])
def test_recall_integrity_frontier_uses_effective_maximum_and_strict_crossing(module):
    from retorno.config.balance import Balance

    state = deployed_state(battery=1, autorecall=True)
    drone = state.ship.drones["D1"]
    drone.installed_modules.append(module)
    engine = Engine()
    maximum = engine._drone_profile(state, drone).integrity_max_effective
    threshold = Balance.DRONE_RECALL_MIN_INTEGRITY
    equal = threshold * maximum
    drone.integrity = equal
    while not engine._drone_has_min_integrity(state, drone, threshold):
        equal = math.nextafter(equal, math.inf)
        drone.integrity = equal
    drone.integrity = equal
    assert engine._drone_has_min_integrity(state, drone, threshold)
    drone.integrity = math.nextafter(equal, -math.inf)
    assert not engine._drone_has_min_integrity(state, drone, threshold)
    drone.integrity = equal + 10 * Balance.DRONE_BASE_DECAY_PER_S
    interval, _ = engine._begin_job_interval(state, ordinary_causal=True)
    selection = engine._select_ordinary_boundary(state, 20, interval)
    matching = [cause.limit for cause in selection.causes
                if cause.limit.kind == "drone_recall_integrity:D1"]
    assert len(matching) == 1
    assert matching[0].time_s == pytest.approx(10, abs=1e-8)
    result = advance(state, 20)
    assert result.blocked_reason is None
    assert not engine._drone_has_min_integrity(
        state, state.ship.drones["D1"], threshold)
