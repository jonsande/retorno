# Emergency job risk — TEMP-01B1B

Spanish counterpart: [emergency-job-risk.es.md](emergency-job-risk.es.md).
Owners: [`Job`](../../src/retorno/model/jobs.py) and the shared job scheduler
and physical boundary selector in [`Engine`](../../src/retorno/core/engine.py).
This contract applies only to jobs marked `emergency`; other discrete job
risks retain their existing models.

## Implemented

`p_fail_per_s` is the probability of failure in one second of effective
execution. For `0 < p < 1`, the hazard rate is `λ = -log1p(-p)`. A job samples
one unit-exponential threshold `H = -log1p(-U)` when it first becomes
effectively runnable. The job-local deterministic stream is keyed by the save
seed and persistent internal job ID, independently of the outer tick's end
time. The current-version save persists `emergency_hazard_threshold` and
`emergency_hazard_accumulated`. Repeated preparation, resumed work and loading
do not sample another threshold. Queries do not change productive state or
RNG; physical forecasts use a private state copy when they need to preview
zero-time activation. Public CLI and Textual job rows omit these fields.

For runnable G time `t`, the scheduler adds `λt` to accumulated hazard,
limited to the job's remaining ETA. Failure is due when accumulated hazard
reaches `H`; at constant rate this yields `P(failure,t) = 1 - (1 - p)^t`.
The read-only next-failure duration participates in the same physical
boundary selection as job completion. Exact failure/completion ties resolve
failure first, before the job effect. A direct physical tick beyond the cut
rolls back; the selected cut resolves once. On failure, the scheduler retains
only exposure up to the crossing, marks the job terminal and applies the
existing damage/disable outcome, including god-mode protection. A zero-risk
job samples no threshold. `p = 1` fails at the zero-time activation boundary
for a positive-ETA job; a zero-ETA job has no risk exposure.

The forecast compares the positive time to failure with the remaining ETA
before any clock-resolution decision. A failure after completion is excluded;
a positive representable failure cut remains positive even at an advanced G
clock. The existing causal coordinator handles cuts that cannot advance that
clock. Resolution uses accumulated exposure against the same threshold, with
only hazard-scale rounding tolerance at the crossing; it does not turn a
future failure into an immediate one. An exact tie still fails first.

At a causal job slice, each running job retains its positive ETA until that
job's own completion cut is reached. A cut for another job, including a
zero-time cut, debits only the elapsed duration. The absolute G clock's ULP
does not round a later job's remaining ETA to zero. This also preserves its
unspent hazard exposure and prevents early effects or resource changes.

Queue time, suspension for confirmation, cancellation and time after a
terminal result add no hazard. Other discrete job draws are unchanged.

## B2 limits and related follow-up

The ordinary path still resolves jobs at the end of an outer tick. B1B makes
the sampled threshold, accumulated exposure and failure outcome independent
of its subdivision under the same operating conditions. The event timestamp,
relative order against arrival or another effect, and a queued job activated
by an earlier completion may still depend on that outer tick. B2 must place
those effects at causal boundaries without repeating RNG or debits. All
productive job ETAs and emergency exposure remain provisional G; temporal
domain migration is separate.

B2 must also review passive-repair cuts in physical navigation when an
electrical transition invalidates part of a B1A repair interval; the current
conservative whole-interval check can omit earlier valid repair time.

Focused regression coverage: [B1B tests](../../tests/test_temp_01b1b.py),
[causal scheduler tests](../../tests/test_causal_job_scheduler.py), and the
existing job-ID and god-mode smoke scripts.

The ordinary B2D2C-F coordinator debits ETA and cumulative hazard
for a completed positive leg before terminal `core_os` shutdown is resolved.
If shutdown and a predicted job completion or failure share the endpoint,
the elapsed exposure is kept while the discrete job outcome is suppressed.
B2E uses this coordinator productively for ordinary rest and legacy local
transit; `_process_jobs()` remains only on the historical reference path.

**Implemented in D2B2-A:** ordinary interior jobs, including emergency drone
deployment, execute during inertia under these same admission, elapsed
exposure, failure and resource rules. Operational state and local conditions,
not galactic-frame speed, govern interior work. The inertial path reuses the
productive scheduler phases and G-time hazard exposure; it does not add a
separate job scheduler. See [navigation physics](nav-physics.md).
