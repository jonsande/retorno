"""Ordinary interior work remains productive during emergency inertia."""

import pytest
from unittest.mock import patch

from retorno.config.balance import Balance
from retorno.core.actions import DroneDeploy, DroneMove, DroneRecall, Repair, PowerShed
from retorno.core.engine import Engine
from retorno.io.save_load import load_single_slot, save_single_slot
from retorno.model.drones import DroneLocation, DroneState, DroneStatus
from retorno.model.events import EventType
from retorno.model.jobs import JobStatus, JobType
from retorno.model.systems import SystemState
from retorno.runtime.loop import GameLoop
from tests.test_nav_engine_repair_inertia import enqueue_repair, repairable_inertia


def _queued(state, job_type):
    jobs = [state.jobs.jobs[key] for key in state.jobs.active_job_ids
            if state.jobs.jobs[key].job_type == job_type]
    assert len(jobs) == 1
    return jobs[0]


def test_deploy_move_repair_and_recall_while_inertia_continues(tmp_path):
    state = repairable_inertia()
    drone = state.ship.drones["D1"]
    drone.status = DroneStatus.DOCKED
    drone.location = DroneLocation("ship_sector", "DRN-BAY")
    core = state.ship.systems["power_core"]
    core.health = .6
    core.state = SystemState.DAMAGED
    start = state.ship.physical_transit.motion
    start_clock = (state.clock.t, state.clock.ship_elapsed_s)
    fuel = state.ship.antimatter_capsules
    scrap = state.ship.cargo_scrap
    loop = GameLoop(Engine(), state)

    assert any(event.type == EventType.JOB_QUEUED
               for event in loop.apply_action(DroneDeploy("D1")))
    deploy = _queued(state, JobType.DEPLOY_DRONE)
    loop.advance_interval(deploy.eta_s / 2)
    assert state.jobs.jobs[deploy.internal_id].status == JobStatus.RUNNING
    save_single_slot(state, tmp_path / "inertia.dat")
    loop.close()
    state = load_single_slot(tmp_path / "inertia.dat").state
    loop = GameLoop(Engine(), state)
    loop.advance_interval(state.jobs.jobs[deploy.internal_id].eta_s)
    assert state.ship.drones["D1"].status == DroneStatus.DEPLOYED

    loop.apply_action(DroneMove("D1", core.sector_id))
    move = _queued(state, JobType.MOVE_DRONE)
    loop.advance_interval(move.eta_s)
    assert state.ship.drones["D1"].location.id == core.sector_id

    loop.apply_action(Repair("D1", "power_core"))
    repair = _queued(state, JobType.REPAIR_SYSTEM)
    assert state.ship.cargo_scrap < scrap
    health_before = state.ship.systems["power_core"].health
    loop.advance_interval(repair.eta_s)
    assert state.jobs.jobs[repair.internal_id].status == JobStatus.COMPLETED
    assert state.ship.systems["power_core"].health > health_before

    loop.apply_action(DroneRecall(drone_id="D1"))
    recall = _queued(state, JobType.RECALL_DRONE)
    events = loop.advance_interval(recall.eta_s)
    assert state.ship.drones["D1"].status == DroneStatus.DOCKED
    assert state.ship.drones["D1"].location.id == "DRN-BAY"
    assert state.ship.physical_transit.intent == "coast"
    assert state.ship.physical_transit.motion.beta == start.beta
    assert state.ship.physical_transit.motion.distance_m > start.distance_m
    assert state.clock.t > start_clock[0]
    assert state.clock.ship_elapsed_s > start_clock[1]
    assert state.ship.antimatter_capsules == fuel
    assert not any(event.type == EventType.ARRIVED for event in events)
    loop.close()


@pytest.mark.parametrize("second_cut", [False, True])
def test_distinct_drone_repairs_can_run_together(second_cut):
    state = repairable_inertia()
    if second_cut:
        repair = enqueue_repair(state)
        GameLoop(Engine(), state).advance_interval(repair.eta_s)
        Engine().apply_action(state, PowerShed("engines"))
        GameLoop(Engine(), state).advance_interval(1)
        assert state.ship.physical_transit.inertial_continuation is not None
    core = state.ship.systems["power_core"]
    core.health = .6
    core.state = SystemState.DAMAGED
    state.ship.drones["D2"] = DroneState(
        "D2", "Operator D2", DroneStatus.DEPLOYED,
        DroneLocation("ship_sector", core.sector_id))
    state.ship.cargo_scrap = max(200, state.ship.cargo_scrap)
    first_health = state.ship.systems["engines"].health
    second_health = core.health
    fuel = state.ship.antimatter_capsules
    before = state.ship.physical_transit.motion
    loop = GameLoop(Engine(), state)
    loop.apply_action(Repair("D1", "engines"))
    loop.apply_action(Repair("D2", "power_core"))
    jobs = [state.jobs.jobs[key] for key in state.jobs.active_job_ids]
    assert len(jobs) == 2
    assert {job.owner_id for job in jobs} == {"D1", "D2"}
    loop.advance_interval(max(job.eta_s for job in jobs))
    assert all(state.jobs.jobs[job.internal_id].status == JobStatus.COMPLETED
               for job in jobs)
    assert state.ship.systems["engines"].health > first_health
    assert state.ship.systems["power_core"].health > second_health
    assert state.ship.physical_transit.motion.distance_m > before.distance_m
    assert state.ship.physical_transit.motion.beta == before.beta
    assert state.ship.antimatter_capsules == fuel
    loop.close()


def test_emergency_deploy_failure_and_resource_gate_remain_productive():
    state = repairable_inertia()
    drone = state.ship.drones["D1"]
    drone.status = DroneStatus.DOCKED
    drone.location = DroneLocation("ship_sector", "DRN-BAY")
    bay = state.ship.systems["drone_bay"]
    bay.state = SystemState.OFFLINE
    bay.forced_offline = True
    engine = Engine()
    before = state.ship.physical_transit.motion
    with patch.object(Balance, "EMERGENCY_DEPLOY_P_FAIL_PER_S", 1.0):
        queued = engine.apply_action(state, DroneDeploy("D1", emergency=True))
    assert any(event.type == EventType.JOB_QUEUED for event in queued)
    deploy = _queued(state, JobType.DEPLOY_DRONE)
    events = engine.tick(state, 1)
    assert state.jobs.jobs[deploy.internal_id].status == JobStatus.FAILED
    assert state.ship.physical_transit.motion.distance_m > before.distance_m
    assert any(event.type == EventType.JOB_FAILED for event in events)

    state.ship.cargo_scrap = 0
    state.ship.drones["D1"].status = DroneStatus.DEPLOYED
    state.ship.drones["D1"].location = DroneLocation(
        "ship_sector", state.ship.systems["engines"].sector_id)
    blocked = engine.apply_action(state, Repair("D1", "engines"))
    assert any(event.type == EventType.BOOT_BLOCKED for event in blocked)
    assert not state.jobs.active_job_ids
