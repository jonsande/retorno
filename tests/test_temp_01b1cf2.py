"""GameLoop resolution at committed physical endpoints and local ETA cuts."""

from math import ulp
from types import SimpleNamespace as NS

import pytest

from retorno.runtime.loop import GameLoop, NavigationAdvanceBlocked


START = 648.0075573277359
PHASE_S = 15.026992818043336
REQUEST_S = 15.026992818043368
END = START + PHASE_S
TAIL_S = REQUEST_S - PHASE_S


class EndpointEngine:
    def __init__(self, *, next_phase=None, end_job_eta=None,
                 end_failure_s=None):
        self.steps = []
        self.next_phase = next_phase
        self.end_job_eta = end_job_eta
        self.end_failure_s = end_failure_s

    def next_physical_step(self, state, horizon_s):
        segment = state.ship.physical_transit
        return min(horizon_s, segment.active_segment.duration_galactic_s)

    def _next_emergency_failure_s(self, job):
        return job.failure_s

    def tick(self, state, dt):
        self.steps.append(dt)
        physical = state.ship.physical_transit
        state.clock.t += dt
        for job in state.jobs.jobs.values():
            job.eta_s -= dt
            if job.failure_s is not None:
                job.failure_s -= dt
        if physical is not None:
            if dt == physical.active_segment.duration_galactic_s:
                state.ship.physical_transit = (None if self.next_phase is None else
                    NS(active_segment=NS(start=NS(galactic_s=state.clock.t),
                                         duration_galactic_s=20.0),
                       elapsed_galactic_s=0.0,
                       pending_transition=(None if self.next_phase == "ready"
                                           else self.next_phase),
                       nominal_plan=None))
                if self.end_job_eta is not None:
                    state.jobs.jobs["J"] = NS(eta_s=self.end_job_eta,
                                              failure_s=self.end_failure_s)
                    state.jobs.active_job_ids.append("J")
            else:
                physical.elapsed_galactic_s += dt
                physical.active_segment.duration_galactic_s -= dt
        return []


def endpoint_state():
    physical = NS(active_segment=NS(start=NS(galactic_s=START),
                                    duration_galactic_s=PHASE_S),
                  elapsed_galactic_s=0.0, pending_transition=None,
                  nominal_plan=None)
    return NS(clock=NS(t=START, last_dt=0.0),
              ship=NS(physical_transit=physical, in_transit=False,
                      arrival_t=0.0),
              jobs=NS(jobs={}, active_job_ids=[]),
              meta=NS(rng_seed=1))


@pytest.mark.parametrize("job_eta", [None, 1.0])
def test_reached_endpoint_closes_only_arithmetic_tail(job_eta):
    assert START + REQUEST_S == END
    assert 0 < TAIL_S < ulp(END)
    state = endpoint_state()
    engine = EndpointEngine(end_job_eta=job_eta)

    GameLoop(engine, state).step(REQUEST_S)

    assert state.clock.t == END
    assert state.ship.physical_transit is None
    assert engine.steps == [PHASE_S]
    if job_eta is not None:
        assert state.jobs.jobs["J"].eta_s == job_eta > TAIL_S


@pytest.mark.parametrize("frontier", ["completion", "failure"])
def test_reached_endpoint_keeps_a_pending_job_frontier(frontier):
    state = endpoint_state()
    engine = EndpointEngine(end_job_eta=(TAIL_S / 2 if frontier == "completion" else 1),
                            end_failure_s=(TAIL_S / 2 if frontier == "failure" else None))

    with pytest.raises(NavigationAdvanceBlocked) as blocked:
        GameLoop(engine, state).step(REQUEST_S)

    assert blocked.value.elapsed_s == END - START
    assert state.clock.t == END
    assert engine.steps == [PHASE_S]
    assert (state.jobs.jobs["J"].eta_s if frontier == "completion"
            else state.jobs.jobs["J"].failure_s) > 0


def test_initially_unrepresentable_request_is_blocked_without_a_tick():
    state = endpoint_state()
    engine = EndpointEngine()

    with pytest.raises(NavigationAdvanceBlocked) as blocked:
        GameLoop(engine, state).step(ulp(START) / 4)

    assert blocked.value.elapsed_s == 0
    assert engine.steps == []
    assert state.clock.t == START


def test_reached_endpoint_continues_for_representable_rest_time():
    state = endpoint_state()
    engine = EndpointEngine()
    requested = PHASE_S + 2.0

    GameLoop(engine, state).step(requested)

    assert engine.steps == [PHASE_S, 2.0]
    assert state.ship.physical_transit is None
    assert state.clock.t == START + requested


@pytest.mark.parametrize("next_phase,blocks", [("ready", False),
                                                 ("safety_brake", True)])
def test_phase_change_closes_tail_only_after_resolving_transition(next_phase, blocks):
    state = endpoint_state()
    engine = EndpointEngine(next_phase=next_phase)
    if blocks:
        with pytest.raises(NavigationAdvanceBlocked) as blocked:
            GameLoop(engine, state).step(REQUEST_S)
        assert blocked.value.elapsed_s == END - START
    else:
        GameLoop(engine, state).step(REQUEST_S)
    assert state.clock.t == END
    assert engine.steps == [PHASE_S]
