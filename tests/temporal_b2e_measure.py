"""Brief reproducible TEMP-01B2E comparison; outside pytest collection."""

from __future__ import annotations

from copy import deepcopy
from statistics import median
from time import perf_counter
import json
import pickle

from retorno.bootstrap import create_initial_state_sandbox
from retorno.core import engine as engine_module
from retorno.core.engine import Engine
from retorno.model.drones import DroneLocation, DroneStatus
from retorno.model.jobs import JobStatus
from tests.temporal_ordinary_probe import base_state, job


def scenarios():
    yield "quiet_1s", base_state(), 1.0
    active = base_state()
    job(active, "J1", 2.0, owner="same", draw=36)
    yield "active_1s", active, 1.0
    queued = deepcopy(active)
    job(queued, "J2", 4.0, status=JobStatus.QUEUED, owner="same")
    yield "active_queued_10s", queued, 10.0
    docked = base_state(keep_drone=True)
    docked.ship.drones["D1"].integrity = 0.0
    yield "docked_drone_1s", docked, 1.0
    deployed = base_state(keep_drone=True)
    deployed.ship.drones["D1"].status = DroneStatus.DEPLOYED
    deployed.ship.drones["D1"].location = DroneLocation(
        "world_node", deployed.world.current_node_id)
    yield "deployed_drone_1s", deployed, 1.0
    yield "quiet_1000s", base_state(), 1000.0
    yield "new_game_1s", create_initial_state_sandbox(seed=1810), 1.0
    yield "new_game_1Ms", create_initial_state_sandbox(seed=1810), 1_000_000.0


class TimedEngine(Engine):
    def __init__(self):
        self.timing = {"selection": 0.0, "integration": 0.0,
                       "candidate": 0.0,
                       "clone": 0.0, "commit": 0.0}

    def _select_ordinary_boundary(self, *args, **kwargs):
        start = perf_counter()
        try:
            return super()._select_ordinary_boundary(*args, **kwargs)
        finally:
            self.timing["selection"] += perf_counter() - start

    def _advance_ordinary_causal_candidate(self, *args, **kwargs):
        start = perf_counter()
        try:
            return super()._advance_ordinary_causal_candidate(*args, **kwargs)
        finally:
            self.timing["candidate"] += perf_counter() - start

    def _integrate_ordinary_causal_duration_stage(self, *args, **kwargs):
        start = perf_counter()
        try:
            return super()._integrate_ordinary_causal_duration_stage(*args, **kwargs)
        finally:
            self.timing["integration"] += perf_counter() - start

    def _commit_physical_state(self, *args, **kwargs):
        start = perf_counter()
        try:
            return super()._commit_physical_state(*args, **kwargs)
        finally:
            self.timing["commit"] += perf_counter() - start


class TimedPickle:
    HIGHEST_PROTOCOL = pickle.HIGHEST_PROTOCOL

    def __init__(self, timing):
        self.timing = timing

    def dumps(self, *args, **kwargs):
        start = perf_counter()
        try:
            return pickle.dumps(*args, **kwargs)
        finally:
            self.timing["clone"] += perf_counter() - start

    def loads(self, *args, **kwargs):
        start = perf_counter()
        try:
            return pickle.loads(*args, **kwargs)
        finally:
            self.timing["clone"] += perf_counter() - start


def measure(state, duration, causal, repeats):
    rows = []
    for _ in range(repeats):
        sample = deepcopy(state)
        engine = TimedEngine()
        start = perf_counter()
        if causal:
            engine_module.pickle = TimedPickle(engine.timing)
            try:
                result = engine._advance_ordinary_causal_interval(sample, duration)
            finally:
                engine_module.pickle = pickle
            if result.blocked_reason is not None:
                raise RuntimeError(result.blocked_reason)
        else:
            engine._tick_interval(sample, duration)
        elapsed = perf_counter() - start
        row = {"total": elapsed}
        if causal:
            row.update(engine.timing)
        rows.append(row)
    return {key: round(median(row[key] for row in rows) * 1000, 3)
            for key in rows[0]}


def main():
    output = {}
    for name, state, duration in scenarios():
        repeats = 3 if duration < 1_000_000 else 1
        output[name] = {
            "historical_ms": measure(state, duration, False, repeats),
            "causal_ms": measure(state, duration, True, repeats),
        }
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
