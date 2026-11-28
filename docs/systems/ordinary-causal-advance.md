# TEMP-01B0 — Design for ordinary causal advancement

Spanish counterpart: [ordinary-causal-advance.es.md](ordinary-causal-advance.es.md).
Status: **01B0 diagnosis and proposal; B1A repair prerequisite now implemented**.
The baseline table below records 01B0 observations before B1A. This design
addresses the [TEMP-01B blocker](temporal-bases-audit.md)
before the shared G/P job scheduler can be introduced. The separately
[approved domain policy](temporal-domain-policy.md) is not yet implemented.

## Reproducible baseline

Run the synthetic [probe](../../tests/temporal_ordinary_probe.py) from the
repository root:

```sh
PYTHONPATH=src:. ../retorno_venv/bin/python tests/temporal_ordinary_probe.py
```

It creates disposable sandbox states with seed 1810, zero system base loads,
zero wear, no lore deadline, a 50 kWh battery and a `CARGO_AUDIT` job. Each
scenario compares one `Engine.tick(10)` with ten `Engine.tick(1)` calls. The
job is synthetic and is not an admission-rule test. The output is JSON;
the following values were observed in this checkout:

| Scenario | 1×10 s | 10×1 s | Consequence |
| --- | --- | --- | --- |
| Rest, J1 ETA 2 s | J1 completed/event and manifest sync at G+10; ETA −8 s | J1 at G+2; ETA 0 | Completion depends on call size. |
| Legacy local arrival at G+5 | `ARRIVED` then J1, both stamped G+10 | J1 at G+2, then `ARRIVED` at G+5 | Non-simultaneous effects reverse order; a real same-time tie still needs a declared order. |
| J1 draws 36 kW until completion | Battery 50.00 kWh | Battery 49.99 kWh | The long tick charges 0 s of job load; short ticks charge 1 s, because resolution precedes electricity even in the terminal tick. Correct 2 s load would debit 0.02 kWh at unit discharge efficiency. |
| J1 ETA 2 s, same-owner queued J2 ETA 4 s | J1 at G+10; J2 still queued | J1 at G+2; J2 at G+6 | Queue activation and productive output depend on tick size. |
| Docked D1, integrity 0, 100 scrap | Integrity 0.05; scrap 99 | Integrity 0.50; scrap 90 | Passive repair charges and repairs once per `_update_drone_maintenance` call, not per elapsed time. |

These were 01B0 baseline defects, not expected assertions for the future scheduler.
The passive-repair row is fixed by B1A; the other four remain open.
The probe is deliberately outside automatic pytest collection. It records
event order, ETAs, energy, scrap and integrity so a later phase can compare
against the corrected behavior without adding a failing test to the general
suite. No general suite or benchmark was run for 01B0.

## Current execution and reusable phases

[`Engine.tick`](../../src/retorno/core/engine.py) sends physical travel to a
staged transaction, but ordinary travel/rest to `_tick_interval` on the live
state. The latter advances clocks and legacy arrival, runs `_process_jobs`
once, then lore, electricity, wear, drone maintenance, survival, radio and
alert ageing. `GameLoop.advance_interval` only selects physical cuts, plus
optional arrival stop. The ordinary drone-autorecall cut does not make all
jobs causal.

The existing job primitives supply most *discrete* mechanics:

| Function | Reuse and constraint |
| --- | --- |
| `_begin_job_interval` | Activate eligible queued work at a boundary in stable active-job order; it mutates job status and may emit events, so run inside the candidate transaction. |
| `_next_job_completion_s` | Pure minimum RUNNING ETA, including zero. It currently assumes all ETAs are G; TEMP-01B must compare converted G instants after domain tagging. |
| `_advance_job_timers` | One-use debit with a guard against passing a causal completion. Its current `dt` is G; later debit each job by elapsed seconds in its own persisted domain. |
| `_resolve_job_interval` | One-use interruption, risk and effect resolution in scheduler order. It must run after continuous effects for the interval and at the true boundary timestamp. Risk semantics across subdivisions still need a decision. |
| `_begin_physical_job_slice` | Model for zero-ETA closure and reactivation at the same instant. Reuse the shared scheduler logic; do not call the entire physical travel integrator for rest. |

## Proposed causal order for an ordinary interval

1. At the current instant, prepare eligible jobs in a candidate transaction.
   Repeatedly resolve ETA-zero work and newly unblocked queues without
   advancing clocks. Stop only when no zero-time transition remains; require
   a status/event/queue change on each pass or report a technical block.
2. Forecast the earliest positive limit among running-job completion,
   legacy arrival, existing drone-reserve/electrical cuts, and the requested
   horizon. Select all limits within the shared numerical tolerance. A future
   P job ETA converts to a G instant through the active trajectory; at rest
   P=G, and legacy fixed-speed travel has a constant proper-time factor on
   each side of arrival. Reforecast after any load, status or phase change.
3. Integrate **continuous** clocks, power (including the load of jobs active
   throughout this leg), wear, exposure and other time-rate effects over the
   chosen leg. Debit running ETAs with the same actual G/P durations. Do not
   execute call-counted maintenance, narrative evaluation, radio retries or
   discrete RNG rolls merely because a job cut was inserted.
4. At the endpoint, settle continuous threshold effects, then the legacy
   arrival transition if selected, then resolve due/interrupted jobs in
   stable active-job order. This preserves the current arrival-before-job
   priority for an *exact* tie; this policy is now approved for B2.
   A job strictly before arrival resolves before it. Record events with the
   endpoint G timestamp and recompute power/eligibility for the next leg.
5. Activate newly unblocked queued jobs and drain any resulting zero-ETA
   closure at the same instant. Continue only after demonstrating positive
   clock progress or a finite change of discrete state. A forecast at or
   below clock resolution must stop as a technical causal block rather than
   silently skip or repeat the boundary.

An interruption is checked against the committed state at its candidate
boundary, after earlier simultaneous effects in the declared order. A
conditional forecast that becomes invalid must be recomputed before power
or ETA is integrated. Queue activation does not retroactively charge power
or time. Terminal jobs cannot debit fuel, material or RNG twice.

## Subdivision hazards and scope gates

| Process / code | Why naive subdivision changes behavior | Prerequisite or deferral |
| --- | --- | --- |
| Passive bay repair in `_update_drone_maintenance` | At 01B0, one scrap and possibly one RNG draw per call, regardless of `dt`; the probe showed 1 versus 10 debits. | **B1A implemented:** persistent P-time opportunities at provisional 1 s cadence; see the [repair specification](drone-passive-repair.md). Mid-interval ordinary condition changes still need B2. |
| Emergency job risk in `_maybe_fail_emergency_job` | At 01B0, one draw with `clamp(p_fail_per_s × interval.dt_s)` at resolution changed probability and RNG order across slices. | **B1B implemented:** [cumulative hazard](emergency-job-risk.md) and persistent threshold; ordinary event timing still requires B2. |
| Electrical load and job effects | `_process_jobs` currently finishes a job before integrating any electricity for that call. | **Required.** Integrate pre-boundary load first, then mutate job status; recalculate charging and regulation after the effect. |
| Drone idle drain, decontamination, exposure, alert age | Upkeep mixes continuous G rates with per-call repair; `_update_alert_timers` truncates each `dt` with `int(dt)`. | **Required to avoid new chunk artifacts.** Extract duration-based parts, preserve current domains pending migration, and accumulate fractional alert age or leave alert ageing at an explicitly documented outer-call stage. |
| Lore scheduler and recovery plans | Evaluated once per ordinary call; evaluations can certify world knowledge or use RNG. | Keep one invocation per scheduled semantic opportunity, never once per new job slice. Full lore-domain redesign may be deferred if no job transition changes its eligibility; otherwise forecast or block the dependent case. |
| Radio retry and candidate paging | Retry/search budget is call-driven and receiver state may change at a job boundary. | Do not multiply retries on subdivision. Trajectory/window intersection and hibernation reception are approved future behavior; cases where a job changes receiver eligibility need an explicit radio cut or technical deferral. |
| Survival, alerts, autorecall and world triggers | Some effects are sampled at call end and can change eligibility; repeated checks can duplicate notices or RNG. | Audit each hook before moving it inside the leg loop. Keep idempotent boundary checks keyed to state transition; unresolved rate/threshold semantics are separate work. |

The first three rows and a safe separation of per-call hooks are gating for
general job slicing. Complete radio, narrative, remote-node, life-support and
biological migrations are distinct TEMP-01 work, but a job-induced change to
their conditions cannot be silently ignored. Avoid extra cuts when there is
no active job or relevant boundary; retain the ordinary fast path and R2
hibernation throughput.

## Bounded transaction and partial progress

Use the existing state-commit and universe-rule transaction principles for
**each selected causal leg**, not a mandatory full clone on every ordinary
tick. A first implementation may stage only job/arrival-sensitive legs with
the existing pickle transaction; the no-boundary fast path remains direct.
Later, a measured field-level journal may replace staging. Publish state and
events only after that leg validates its forecast and effects. A failure in
leg N discards only leg N; legs 1…N−1 remain committed, including clocks,
resources, RNG state and events. Return or raise a structured result carrying
the elapsed G time and committed events so `GameLoop` reports the real advance
and pauses automatic time. Do not replay committed legs on retry or allow a
save between an uncommitted mutation and its rollback.

The endpoint G clock should be authoritative for partial progress; own and
biological clocks advance by the actually integrated trajectory. Persisted
job ETAs/progress must match that endpoint. Use the same selected boundary
for forecast and integration and handle simultaneous limits once. Preserve
the existing stable outer `GameState` references when committing a staged
leg. A performance gate should compare job-free hibernation and short
automatic ticks against the current fast path before widening staging.

## Acceptance contract and incremental implementation

Compare 1×10 s with 10×1 s by causal observables: completion/arrival G
instants and stable tie order, statuses/remaining ETAs, number and order of
economic debits, energy within floating-point tolerance with existing
efficiencies, acquired knowledge, and single committed RNG opportunities.
Compare P jobs across rest and physical acceleration/cruise/braking by
integrated P duration and the inverse G boundary. Binary equality of all
world records or incidental event IDs is not required; no hidden knowledge
may enter public output. Also test zero ETA, simultaneous boundaries,
interruption, queued activation, partial failure, save/reload mid-leg and
hibernation throughput.

1. **01B1, prerequisite:** extract a continuous ordinary leg and a discrete
   endpoint stage; preserve job-free behavior. Inventory call-driven hooks
   with regression probes. B1A supplied P-timed passive repair and B1B
   supplied cumulative emergency risk before general slicing.
2. **01B2, ordinary G jobs:** use the existing job interval phases, select
   G completion/arrival cuts, account power before resolution, handle zero
   ETA and queues, and commit per leg. Validate the five baseline probes,
   atomicity and no repeated hooks. Keep product jobs G.
3. **TEMP-01B resumed:** persist an explicit G/P `Job.eta_s` domain and
   convert P remaining duration to G on ordinary and physical trajectories
   through the shared boundary coordinator. Use synthetic P jobs and current
   save/reload tests; do not migrate ambiguous productive work.
4. **TEMP-01C/D/E/F:** migrate approved productive work and remaining
   subsystems in dependency order, with separate radio, drone, survival,
   narrative and external-evolution validation. No such migration is part
   of 01B0.

Approved after 01B0: provisional 1 s P passive-repair cadence (B1A),
cumulative emergency risk with persistent threshold (implemented B1B), and
arrival-before-job exact-tie priority with revalidation (pending B2).
Still pending: execution frames for ambiguous job types, final hibernation
syntax and biological wake scheduling. Four other 01B0 probe defects remain
pending B2.
