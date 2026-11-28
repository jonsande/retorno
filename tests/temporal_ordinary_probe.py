"""TEMP-01B0: explicit ordinary-time diagnostic, outside pytest discovery.

Run: PYTHONPATH=src:. ../retorno_venv/bin/python tests/temporal_ordinary_probe.py
The script uses disposable synthetic states and prints observations as JSON.
"""

from __future__ import annotations

from copy import deepcopy
import json

from retorno.bootstrap import create_initial_state_sandbox
from retorno.core.engine import Engine
from retorno.model.events import EventType
from retorno.model.jobs import Job, JobStatus, JobType, TargetRef
from retorno.model.systems import SystemState
from retorno.model.world import SpaceNode


def base_state(*, keep_drone: bool = False):
    state = create_initial_state_sandbox(seed=1810)
    state.jobs.jobs.clear()
    state.jobs.active_job_ids.clear()
    state.world.lore_placements.next_non_forced_eval_t = 1e9
    if not keep_drone:
        state.ship.drones.clear()
    for system in state.ship.systems.values():
        system.health = 1.0
        system.state = SystemState.NOMINAL
        system.forced_offline = False
        system.base_decay_per_s = 0.0
        system.p_nom_kw = 0.0
    power = state.ship.power
    power.p_gen_base_kw = power.p_gen_kw = 0.0
    power.e_batt_max_kwh = 100.0
    power.e_batt_kwh = 50.0
    power.p_charge_max_kw = power.p_discharge_max_kw = 100.0
    power.eta_charge = power.eta_discharge = 1.0
    power.quality_offset = power.power_quality = 1.0
    return state


def job(state, key, eta, *, status=JobStatus.RUNNING, owner=None, draw=0.0):
    item = Job(
        key, JobType.CARGO_AUDIT, status, eta,
        owner_id=owner, target=TargetRef("ship", state.ship.ship_id),
        power_draw_kw=draw,
    )
    state.jobs.jobs[key] = item
    state.jobs.active_job_ids.append(key)
    return item


def run(state, step):
    engine = Engine()
    events = []
    for _ in range(int(10 / step)):
        events.extend(engine.tick(state, step))
    return {
        "timeline": [
            {"type": event.type.value, "t": event.t, "key": event.data.get("job_key")}
            for event in events if event.type in {EventType.JOB_COMPLETED, EventType.ARRIVED}
        ],
        "job_events": [
            {"t": event.t, "key": event.data.get("job_key")}
            for event in events if event.type == EventType.JOB_COMPLETED
        ],
        "arrival_events": [event.t for event in events if event.type == EventType.ARRIVED],
        "jobs": {key: {"status": value.status.value, "eta_s": value.eta_s}
                 for key, value in state.jobs.jobs.items()},
        "energy_kwh": state.ship.power.e_batt_kwh,
        "manifest_last_sync_t": state.ship.manifest_last_sync_t,
        "scrap": state.ship.cargo_scrap,
        "drone_integrity": state.ship.drones["D1"].integrity if "D1" in state.ship.drones else None,
    }


def pair(state):
    return {"1x10": run(deepcopy(state), 10), "10x1": run(deepcopy(state), 1)}


def main():
    rest = base_state()
    job(rest, "J1", 2.0)

    arrival = deepcopy(rest)
    origin = arrival.world.space.nodes[arrival.world.current_node_id]
    target = "TEMP_PROBE_LOCAL"
    arrival.world.space.nodes[target] = SpaceNode(
        target, target, "station", x_ly=origin.x_ly + 1e-12,
        y_ly=origin.y_ly, z_ly=origin.z_ly,
    )
    arrival.ship.in_transit = True
    arrival.ship.transit_from = origin.node_id
    arrival.ship.transit_to = target
    arrival.ship.transit_start_t = arrival.clock.t
    arrival.ship.arrival_t = arrival.clock.t + 5.0
    arrival.ship.last_travel_is_local = True

    electrical = base_state()
    job(electrical, "J1", 2.0, draw=36.0)

    queue = base_state()
    job(queue, "J1", 2.0, owner="same")
    job(queue, "J2", 4.0, status=JobStatus.QUEUED, owner="same")

    passive = base_state(keep_drone=True)
    passive.ship.drones["D1"].integrity = 0.0
    passive.ship.drones["D1"].battery = 1.0
    passive.ship.cargo_scrap = 100

    results = {
        "rest_job_2s": pair(rest),
        "job_before_local_arrival_5s": pair(arrival),
        "job_load_36kw": pair(electrical),
        "queued_same_owner": pair(queue),
        "passive_drone_repair": pair(passive),
    }
    print(json.dumps(results, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
