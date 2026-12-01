# TEMP-01B0 — Design for ordinary causal advancement

Spanish counterpart: [ordinary-causal-advance.es.md](ordinary-causal-advance.es.md).
Status: **TEMP-01B2 technical validation complete; B2E productive activation,
B2V-A1 bounded health rule and B2V-B/F checks implemented; PLAYTEST-002 next**.
The baseline table below records 01B0 observations before B1A. This design
addresses the [TEMP-01B blocker](temporal-bases-audit.md)
before the shared G/P job scheduler can be introduced. The separately
[approved domain policy](temporal-domain-policy.md) is not yet implemented.
The B1C–B2D sections below retain their milestone-time wording as historical
evidence; the B2E contract immediately below describes the productive path.
The subsequent user-run general suite passed **1002 tests in 607.64 s
(0:10:07)**. The physical subresolution job-ETA diagnosis remains open; the
approved later temporal migrations remain pending.

## PT002-01 productive PROLOGUE boot correction

PROLOGUE starts with sensors deliberately OFFLINE at 0.85 health. The first
ordinary request selects a power-core strict-health cut about `5.02e-7 s`
after G=0. Wear then used the general health classifier on every system and
reactivated sensors inside that leg. The causal guard correctly rejected the
unselected operating-state transition and rolled back the tick. Degradation
now leaves an already OFFLINE system offline; its health still decreases.
Explicit boot and repair retain their existing paths. Selected health cuts,
causal rollback and clock-resolution checks remain in force. A failed
automatic advance retains its coordinator diagnostic in
`GameLoop.last_auto_diagnostic`; `debug status` exposes it only while debug
mode is enabled, without adding it to normal events or status output.

PT002-01V aligns the health forecast with that rule: an already OFFLINE
non-engine system is not given an ordinary operating-band cut when degradation
cannot change its operating state. Forced-offline communications retain their
special visible hardware classification and corresponding cuts. Engines keep
their own health-based operating classifier. Offline health still wears, and
the existing instant strict-health rule remains available only for effective
operating-state transitions. The early degradation return also stops an
offline system's service if a stale running flag is present.

## B2V-A1 approved and implemented: bounded instant strict-health transition

For ordinary advancement only, an integrated-wear forecast may project a
positive strict-health cut to the current instant when health is exactly at
`0.85`, `0.60` or `0.35`, the outer request is representable, that health cut
is the earliest positive limit, G or P cannot represent its duration, and its
lead is at most `1e-9 s` G. The wear search must first establish the positive
crossing inside the request. Equal earliest health cuts settle one at a time
with a fresh forecast after each effective transition;
distinct nearby cuts are not grouped. An earlier job, arrival, electrical,
risk or survival cut retains priority. Zero wear, god mode, locked systems,
inclusive zero health, deferred forecasts and material health jumps receive
no exception.

The selected limit becomes a zero-time cause in the existing bounded instant
settlement loop. It moves health by one `nextafter` step below the strict
threshold, calls the existing health classifier and consequences, and then
rebuilds jobs, electrical regulation and all forecasts. No time, energy,
wear integral, job ETA, risk, maintenance or alert age is debited for this
instant. The following positive leg integrates its full selected duration
once under the new regime. Health, state and events commit together through
the existing disposable-candidate transaction; a rejected candidate rolls
back. The existing no-progress limits still apply.

The approved game approximation advances the regime change by no more than
`1e-9 s` G per admitted crossing and adds at most one health ULP. It does not
remove any elapsed G/P/B time or require a compensating debit. Repeated
repair/degradation cycles can accumulate these bounded onset and quantization
errors; no persistent error budget is introduced. Cases outside the gate
retain the ordinary numeric block and rollback. Clock and save formats,
physical navigation and the general temporal-resolution policy are unchanged.
Another subresolution frontier reached after a projected health change may
still block the whole disposable candidate; it is never silently merged with
that health event.

## B2V-A0 decision: bounded instant health transition (historical evaluation)

This section records the evaluation before A1 authorization; the A1 section
above is the current implemented contract.

Retorno may treat a physically justified, gameplay-negligible wear crossing as
an instantaneous rule. In the reference state, health starts exactly at the
strict `0.85` band. The forecast's first lower health is
`nextafter(0.85, -inf)`, a change of `1.1102230246251565e-16`; its local
crossing is `5.5477864512550296e-15 s`. Resolving that state change at the
current instant would advance no clock and debit no energy, job ETA, hazard,
maintenance or alert age **at the zero-time transition**. The subsequent
positive leg would still integrate the full requested duration exactly once
under the new regime; no G/P/B time is dropped. The approximation is that the
new regime begins `5.55e-15 s` early. Directly setting health to the first
lower float also adds one health ULP to later integrated wear. That one-off
quantization is an explicit error budget, not a second positive-duration wear
pass. If even one extra health ULP is unacceptable, an equality-state latch
or a persisted wear credit would be needed. Saved health, operating state and
event would be post-transition; a fresh forecast would target the next band,
so load and continuation need no hidden time remainder under the quantized
variant.

This is a plausible **localized first choice**, subject to directed tests.
Only a selected *positive* strict health cut may qualify, after the outer
request has passed its ordinary representability check and integrated wear
has established positive loss within that request. The initial proposal is
the equality case (or a separately proven one-health-ULP neighborhood), not
an arbitrary health jump from above the band. Zero wear, god mode, locked or
isolated systems, and inclusive zero-health/terminal crossings are not
implicitly eligible. A positive earlier job, failure, arrival, electrical or
survival cut must keep its priority. Ties and several nearby cuts require an
explicit ordering rule or the existing technical block; no broad tolerance
may turn them all into one event.

The existing `_settle_ordinary_causal_instant()` loop supplies the useful
structure: arrival and already-due work settle first, electrical regulation
is revisited after state changes, and attempts are bounded. A future health
branch would need to select the qualifying local cut *before* projecting it
to a zero-duration marker, apply only the first lower representable health,
call the existing health-state consequences, and restart the instant forecast
inside the disposable transaction. It must prove that this selected health
cut is the earliest relevant positive limit; blindly inserting a zero health
limit would preempt earlier work. A repeated marker without an effective
state change remains a block. At A0 this remained a proposal; A1 above is the
current behavior.

The reference transition is advanced by at most `5.55e-15 s`, about `4.65e-8`
of one absolute G/P ULP. G/P/B duration is not lost; possible energy, wear,
risk and timer error is bounded by the difference between pre- and
post-transition rates integrated over that tiny lead time. A general gate
must impose a small **absolute gameplay-time cap** independent of the
possibly enormous absolute-clock ULP, plus bounds on those rate differences
and the one-health-ULP quantization. For example, a provisional `1e-9 s`
lead-time cap would bound one million qualifying advances to `1e-3 s` of
cumulative regime-time displacement, not clock drift. Repeated repair and
degradation cycles mean there is no unconditional lifetime bound on summed
effect error without a persistent budget or a proven finite transition count.
A cap, a per-request limit and measured long-run frequency are acceptance
conditions; the exact budget remains a design decision. If the gate fails,
retain transactional
`TemporalResolutionError` rather than silently consuming a full ULP.

| Policy | Reach and benefit | Cost or limitation |
| --- | --- | --- |
| Bounded instant strict-health transition | Small ordinary-path change; reference case can resume with existing G/P/B and save format. | Advances the state change by a tiny local time and may add one health ULP, while the full request is still integrated. Does not solve unrelated subresolution cuts. Requires eligibility, ordering, effect and accumulation bounds. |
| General effective-time policy | One game-scale rule for all small causal cuts. | Broader change to jobs, failure, electricity, radio, survival and physical travel; tie priorities and accounting need a new cross-system contract. |
| Persistent compensated clocks | Retains local physical durations and strict ordering through save/load. | Most precise and most invasive: clock, persistence, deadlines and physical handoff change. Appropriate if sub-ULP distinctions prove gameplay-relevant. |

The recommended next experiment is the bounded strict-health rule, beginning
with exact equality and keeping all other numeric guards. Its acceptance must
include no-wear and pre-horizon negatives, multiple close cuts, terminal
non-admission, save/reload, long-versus-split requests, and a measured error
budget. The design intentionally relaxes exact onset time and up to one
health ULP only below declared gameplay caps; it does not relax conserved
elapsed time or repeat resource debits for positive intervals. A0 did not
authorize implementation; A1 above did.

The estimated implementation surface for this option is the ordinary health
cut selector, the bounded instant settlement loop, the existing health-state
consequences, and directed transaction/save tests. It needs no new persistent
clock field or save schema: health, state and the published event must be
committed together, and a mixed ordinary/physical request must hand off the
unchanged G/P/B clocks after the fully integrated ordinary leg. Similar
instant rules might be justified for monotone, one-shot, quantized state
thresholds with proven positive causes and bounded effects. They do not
automatically apply to arrival, job completion, hazard, electrical depletion,
radio windows or terminal survival; those may depend on the exact order or
an inclusive endpoint and require their own proof. This scope estimate is a
design hypothesis, not an implementation authorization.

## B2V-A subresolution clock decision (historical diagnosis)

At G=P=`1e9 s`, sensors at health `0.85` with positive wear reach the first
strictly lower representable health after `5.5477864512550296e-15 s` of
local time. The absolute binary64 G/P ULP is `1.1920928955078125e-7 s`.
`first_integrated_wear_at()` correctly returns the local crossing; adding it
to either absolute clock leaves that clock unchanged. Before B2V-A1, the
ordinary selector therefore raised `TemporalResolutionError` before
integration. This is a
representation conflict, not a missing wear forecast or failed rollback.
The [productive regression](../../tests/test_temp_01b2e.py) now checks an
unsupported crossing beyond the approved lead cap for technical rollback.

Three approaches have different consequences:

1. Rounding every sub-ULP cut to the next absolute ULP is small and retains
   the existing float-clock and save shape, but moves this health
   transition by about 21 million times its selected local duration. It can
   debit energy, wear, job ETA, risk, maintenance and alert age under the
   wrong regime, and can collapse distinct local events into one timestamp.
   This does not satisfy the causal or accounting contract.
2. Keeping sub-ULP progress only in the current transaction avoids a save
   format change and can order local events until the next representable
   absolute instant. A terminal stop,
   interruption, save or resumed request inside that interval would lose the
   progress and could repeat debits. This also fails the current contract.
3. Persisting compensated G/P/B clock coordinates and using them for ordinary
   causal selection, integration, comparison and handoff would preserve local
   order and resumability, including through save/load. It adds arithmetic,
   validation and integration complexity and changes the clock representation
   and its interactions with arrival, radio, narrative deadlines, physical transit,
   serialization and event timestamps. It requires complete round-trip
   persistence for the resulting current version, transactional tests and a
   focused architecture review before implementation. Compatibility with
   older experimental saves is not required.

For a contract that requires exact sub-ULP local time, option 3 commits each
local cut once and guards progress on the compensated coordinate. B2V-A0 above
instead evaluates a bounded game abstraction as the simpler first option.
Outer requests whose entire
duration is below the supported absolute-clock resolution remain rejected;
that rule must be separate from internal cuts of a representable request.
Existing global resolution checks must remain for genuinely unresolved cases.

The current `ClockState` stores G, P and B as absolute binary64 values.
`select_duration_boundary()` rejects a positive cut when adding it does not
move G or P; `_advance_ordinary_causal_interval()` also requires each positive
candidate to move absolute G. Merely relaxing either check leaves no saved
record of the elapsed local time. Reforecasting from the same absolute date
can repeat a cut or debit and can misorder a nearby job, arrival or survival
transition. The physical selector's next-representable-instant rule is valid
for its segment contract but cannot by itself preserve these ordinary local
durations and distinct sub-ULP causes.

A compensated-clock design would affect `ClockState`, the ordinary selector
and candidate, job/risk and electrical/wear integration, P/B ageing, arrival
and fixed G deadlines, radio and narrative opportunities, event order and
timestamps, the `GameLoop` confirmed-duration boundary, and save/load's
checksummed pickle payload and `save_version`. Stable-owner transactional
publication must copy every new clock component. Departure currently builds
`MotionState(clock.t, ..., clock.ship_elapsed_s)`; physical ticks then set G/P
from segment samples, and a stopped physical journey can continue ordinarily
in the same public request. A nonzero compensated remainder must cross both
handoffs without being discarded, rounded into an extra duration, or debited
again. The physical segment's local elapsed coordinate can remain authoritative
only if its origin and return conversion preserve that same instant.

If authorized, implementation can be divided into bounded, sequentially
verified units: (1) compensated clock arithmetic and current-version save
round-trip; (2) ordinary selector and transactional local cuts; (3) deadline,
work and opportunity consumers with same-ULP ordering; (4) physical departure,
arrival and mixed-request handoff; (5) runtime publication and directed
end-to-end validation. Partial units are not independently releasable while
their affected time paths still disagree. B2V-B's separate automatic-debt and
hibernation-budget audit remains outside these units.

## B2E productive contract

`Engine.tick()` now uses `_advance_ordinary_causal_interval()` for rest and
legacy local transit. Physical transit keeps its physical integrator.
An invalid frozen speed in a legacy transit is rejected with `ValueError`
before the ordinary transaction starts. It is an invalid state, not a
recoverable causal frontier; no clock or game state is committed.
`GameLoop.advance_interval()` passes arrival, wake predicates and single-step
requests to the ordinary coordinator, so each confirmed frontier can stop a
long request. `step()` and `step_many()` retain their event-list interfaces;
`advance_interval()` records confirmed local G duration in `clock.last_dt`;
`step()` preserves it instead of recomputing it from absolute clock dates.

`OrdinaryCausalAdvanceResult` carries requested, confirmed and pending local G
durations, confirmed events, `interrupted`, `terminal`, and the internal
`blocked_reason`. Terminal survival is explicitly distinguished from a
technical block even though the legacy internal reason string is retained for
B2D tests. Direct `Engine.tick()` raises `OrdinaryAdvanceStopped` with the
result after a partial technical or terminal stop. `GameLoop` raises
`NavigationAdvanceBlocked` with confirmed elapsed time and events; its public
message is generic for ordinary technical blocks and its internal diagnostic
is separate. A confirmed terminal exactly at the horizon returns normally.
Neither path retries a failed leg through `_tick_interval()`.

Each ordinary request keeps one opportunity ledger for lore, radio and
recovery across its causal legs. CLI and Textual receive the confirmed event
batch once. Automatic time still uses bounded monotonic debt recovery;
terminal stops pause it without manufacturing a technical warning. Hibernation
tests every ordinary frontier for an authorized wake, distinguishes a terminal
wake from a technical stop, and retains its worker-thread and debug-progress
policy. The opening tick queues its confirmed events once for CLI/Textual,
including a terminal exactly at its horizon. Hibernation-end exploration
recovery runs for ordinary and nonterminal interrupted wakes, but does not
run after a confirmed terminal or unresolved technical block: that call can
advance structural plans, deliver content, retry radio and use RNG. A physical
arrival can be followed by ordinary time in the same fixed
request. `_tick_interval()` remains only as a historical validation reference;
`_process_jobs()` and the old outer phases are outside the productive ordinary
route. Current G bases for jobs and life-support grace are unchanged.

Directed validation: the five rows of `temporal_ordinary_probe.py` now agree
between 1×10 s and 10×1 s through `Engine.tick()`. A seed-1810 new game
completed 1,000,000 requested G seconds through `GameLoop.advance_interval()`
without a causal block. At an advanced G clock, a system starting exactly on
a strict health threshold can still require a crossing smaller than one
representable G step; the selector reports an explicit resolution block
without debiting time. This historical observation was addressed by B2V-A1. The separate physical
maintenance audit remains pending.

The short reproducible comparison is `tests/temporal_b2e_measure.py` (median
of three private clones except one long-game sample). Historical versus causal
wall time here was 213/135 ms for a quiet 1 s tick, 211/133 ms for an active
1 s job, 205/157 ms for a 10 s active-plus-queued request, 213/139 ms with a
docked drone, 210/134 ms with a deployed drone, 206/131 ms for a quiet 1,000 s
request, and 208/297 ms for a new-game 1,000,000 s request. For the quiet 1 s
causal sample, selection/integration/cloning/commit cost
0.87/0.53/1.83/0.16 ms; for the long new-game sample it cost
44.42/25.59/32.43/3.11 ms. Integration measures the causal duration stage;
cloning covers all pickle round trips. Most cold short-tick cost lies in the
other candidate work: a directed profile attributed 261 of 312 instrumented
ms to the existing lore scheduler and 216 ms to its forced-piece evaluation.
No real player save was available in this checkout, and no separate fast path
was added.

## Historical reproducible baseline

Run the synthetic [probe](../../tests/temporal_ordinary_probe.py) from the
repository root:

```sh
PYTHONPATH=src:. ../retorno_venv/bin/python tests/temporal_ordinary_probe.py
```

It creates disposable sandbox states with seed 1810, zero system base loads,
zero wear, no lore deadline, a 50 kWh battery and a `CARGO_AUDIT` job. Each
scenario compares one `Engine.tick(10)` with ten `Engine.tick(1)` calls. The
job is synthetic and is not an admission-rule test. The output is JSON;
the following values were observed before B2E:

| Scenario | 1×10 s | 10×1 s | Consequence |
| --- | --- | --- | --- |
| Rest, J1 ETA 2 s | J1 completed/event and manifest sync at G+10; ETA −8 s | J1 at G+2; ETA 0 | Completion depends on call size. |
| Legacy local arrival at G+5 | `ARRIVED` then J1, both stamped G+10 | J1 at G+2, then `ARRIVED` at G+5 | Non-simultaneous effects reverse order; a real same-time tie still needs a declared order. |
| J1 draws 36 kW until completion | Battery 50.00 kWh | Battery 49.99 kWh | The long tick charges 0 s of job load; short ticks charge 1 s, because resolution precedes electricity even in the terminal tick. Correct 2 s load would debit 0.02 kWh at unit discharge efficiency. |
| J1 ETA 2 s, same-owner queued J2 ETA 4 s | J1 at G+10; J2 still queued | J1 at G+2; J2 at G+6 | Queue activation and productive output depend on tick size. |
| Docked D1, integrity 0, 100 scrap | Integrity 0.05; scrap 99 | Integrity 0.50; scrap 90 | Passive repair charges and repairs once per `_update_drone_maintenance` call, not per elapsed time. |

These were 01B0 baseline defects, not expected assertions for the future scheduler.
The passive-repair row was fixed by B1A; B2E's productive probe now closes
the other four.
The probe is deliberately outside automatic pytest collection. It records
event order, ETAs, energy, scrap and integrity so a later phase can compare
against the corrected behavior without adding a failing test to the general
suite. No general suite or benchmark was run for 01B0.

## B1C historical execution and reusable phases

[`Engine.tick`](../../src/retorno/core/engine.py) sends physical travel to a
staged transaction, but ordinary travel/rest to `_tick_interval` on the live
state. The latter advances clocks and legacy arrival, runs `_process_jobs`
once, then lore, electricity, wear, drone maintenance, survival, radio and
alert ageing. `GameLoop.advance_interval` only selects physical cuts, plus
optional arrival stop. The ordinary drone-autorecall cut does not make all
jobs causal.

### B1C ordinary phase contracts

`_tick_interval` remains the historical, live-state orchestrator. It invokes
the following extracted methods once per positive outer call, in this order;
there is no new scheduler, state clone or causal subdivision:

| Method | Current contract and B2 constraint |
| --- | --- |
| `_advance_ordinary_clocks` | Computes the pre-arrival G/P/B span and advances all three clocks. B2 must use the selected leg and committed trajectory, not the outer request. |
| `_integrate_ordinary_pre_arrival_power` | Only for a legacy arrival crossed inside the call, integrates the moving electrical leg before the arrival and saves its wear conditions. Regulation and events remain inside the existing power integrator. |
| `_resolve_ordinary_arrival` | Performs the legacy node/knowledge transition and emits `ARRIVED` before jobs. B2 must invoke it at the selected arrival instant, including exact ties. |
| `_run_ordinary_pre_power_opportunities` | Checks initial drone battery alerts, runs `_process_jobs` once for the full outer G interval, evaluates lore once, and runs arrival recovery if needed. Jobs currently combine timer debit with effects; B2 must replace that call with the shared job phases. Lore must retain an independent semantic opportunity. |
| `_integrate_ordinary_duration_stage` | Runs post-job electrical regulation, power, radiation alerts, wear, radiation exposure, and drone maintenance in their existing order. Electricity and wear use P where already implemented; other maintenance retains its current G base, except P-timed passive repair. Its callees can emit threshold events or use repair resources/RNG, so B2 cannot simply repeat the whole method per leg. |
| `_finish_ordinary_outer_call` | Runs critical consequences and alerts, then recovery-plan advancement, radio opportunity retry, event recording and alert ageing once for the outer call. Arrival recovery also invokes recovery-plan advancement earlier, so a call crossing arrival currently invokes it twice. Alert ageing still truncates `dt` per call. |

B1C only moved these operations into named methods. The [ordinary probe](../../tests/temporal_ordinary_probe.py)
still gives equal long/split passive repair and the same four unresolved
job/arrival/electricity/queue differences as before B1C. The
[characterization tests](../../tests/test_temp_01b1c.py) freeze rest and
legacy-local arrival results, order and discrete invocation counts. B1A's
repair opportunities and B1B/F/F2's cumulative emergency risk remain in
their existing implementations.

For B2, select ordinary G job/failure, arrival, electrical and drone limits
before integrating a leg; preserve the pre-completion job load through that
leg. Apply continuous clocks/power/wear/exposure with the effective duration,
then resolve threshold effects, arrival, due jobs and newly eligible queues
at the endpoint. Reforecast after each mutation. The extracted duration stage
must be split further where regulation or maintenance settles discrete
effects. Keep lore and radio tied to their own semantic opportunities;
recovery-plan advancement needs an explicit arrival-versus-outer-call rule.
Commit each candidate leg transactionally while retaining earlier committed
legs if a later one fails. Passive repair needs exact subinterval eligibility
when jobs or electrical regulation change the bay, including during physical
navigation; B1A's conservative whole-interval check can omit valid earlier
time. These are B2 tasks, not implemented by the B1C extraction.

### B1C-F: physical inertial completion regression

The user reported a general run of **761 passed, 169 subtests
passed, one failed, in 454.91 s**. The sole failure was the existing
`test_productive_repair_completes_at_causal_time_while_ship_moves`. B1C only
rearranged `_tick_interval`; this test uses physical inertia and never enters
that method. An in-memory run with HEAD's original `_tick_interval` and
`GameLoop.advance_interval` reproduced the failure without changing files.
The F2 change to `_advance_job_timers` correctly preserved
positive ETA and exposed an older `GameLoop.advance_interval` rounding error.

In the failing trace, initial G was `25.199911329735148` (ULP
`3.552713678800501e-15 s`) and repair ETA was `45.0 s`. The first request
was `22.5 s`, but subtraction of absolute dates
passed `22.499999999999996 s` to both `next_physical_step` and `_tick_inertial`.
G then reached `47.699911329735144` with ETA
`22.500000000000004 s` and G ULP `7.105427357601002e-15 s`. The second
request used that exact ETA. Its absolute endpoint was `70.19991132973514`,
whose subtraction from the current G gave only `22.5 s`; that was also the
selected and effectively integrated local interval. The job correctly kept
`3.552713678800501e-15 s` ETA at G `70.19991132973514` (G ULP there:
`1.4210854715202004e-14 s`). GameLoop's old four-ULP tail condition then
returned without another cut. No physical time or job debit was fabricated.

The correction keeps the unsnapped requested duration as a local budget and
subtracts only committed selected intervals. The four-ULP tail shortcut now
applies only to nominal absolute-endpoint snapping. Forecast and execution
still use the same positive cut; a request ending before a repair ETA leaves
it RUNNING with no repair effect. The original test is unchanged, and a new
near-cut regression checks the positive ETA, resources and effects. This
does not introduce ordinary B2 slicing.
Focused validation passed: 100 tests across the five requested modules and
three directly related causal/scheduler modules, plus 37 nominal and public
physical navigation tests. The general suite was not rerun.

### B1C-F2: local residues at physical endpoints

The next user-run general suite reported **761 passed, 169 subtests passed,
two failed, in 443.57 s**. The inertial repair test passed. Both new failures
ended in `NavigationAdvanceBlocked` after a recovery trajectory had actually
reached its requested G endpoint. The B1C-F local budget retained an
unrepresentable positive subtraction residue, while the earlier four-ULP
shortcut had applied only to nominal endpoint snapping. These are arithmetic
remainders after committed motion, not missing physical intervals.

In the five-payment cycle, G began at `648.0075573277359` with ULP
`1.1368683772161603e-13 s`; the request was `15.026992818043368 s` and its
G endpoint `663.0345501457792`. The recovery brake had
`15.026992818043336 s` remaining; the selector and integrator used exactly
that interval. G reached the endpoint, beta reached zero and physical transit
ended. The local remainder was `3.197442310920451e-14 s`, below one G ULP.
No jobs or physical transitions remained.

In external braking, G began at `70.19991132973514` (ULP
`1.4210854715202004e-14 s`), request `507.93132968878496 s`, endpoint
`578.1312410185201`. The coast cut was `477.85944551029337 s`, reaching
G `548.0593568400285` and activating the brake. Local budget then held
`30.071884178491587 s`; selector and integrator used the brake's actual
`30.071884178491544 s`. G reached `578.1312410185201` (ULP
`1.1368683772161603e-13 s`), transit ended and `4.263256414560601e-14 s`
remained locally. No jobs or transitions remained. In both traces the
integrated intervals and committed G motion were recorded separately; no
fictitious advance was needed.

The loop now closes an unrepresentable tail only if at least one interval
was committed, G equals the requested endpoint, physical transit has ended
or a new phase has begun without a pending transition, and no job completion,
emergency failure or due local arrival lies within the tail. Otherwise it
keeps the clock-resolution block. This checks actual state, not a general
ULP proximity tolerance; an initially subresolution request still blocks.
The local budget remains authoritative for representable cuts and F/F2 ETA
ordering remains untouched. Ordinary B2 slicing is still pending.

Focused validation passed: 193 tests in the required modules and directly
related physical, numerical, hibernation and automatic scheduling modules,
plus 11 R2 navigation tests. The general suite was not rerun.

The existing job primitives supply most *discrete* mechanics:

| Function | Reuse and constraint |
| --- | --- |
| `_begin_job_interval` | Activate eligible queued work at a boundary in stable active-job order; it mutates job status and may emit events, so run inside the candidate transaction. |
| `_next_job_completion_s` | Pure minimum RUNNING ETA, including zero. It currently assumes all ETAs are G; TEMP-01B must compare converted G instants after domain tagging. |
| `_advance_job_timers` | One-use debit with a guard against passing a causal completion. Its current `dt` is G; later debit each job by elapsed seconds in its own persisted domain. |
| `_resolve_job_interval` | One-use interruption, risk and effect resolution in scheduler order. It must run after continuous effects for the interval and at the true boundary timestamp. Risk semantics across subdivisions still need a decision. |
| `_begin_physical_job_slice` | Model for zero-ETA closure and reactivation at the same instant. Reuse the shared scheduler logic; do not call the entire physical travel integrator for rest. |

### B2A selector contract

[`Engine._select_ordinary_boundary`](../../src/retorno/core/engine.py) is an
internal, read-only forecast for rest and legacy local transit. It accepts a
candidate `GameState`, a remaining **local G duration**, and a fresh causal
`_JobInterval` returned by `_begin_job_interval` on that same candidate.
Preparation can activate/interrupt jobs and draw the one persistent emergency
threshold, so it belongs to a future staged transaction; the selector never
performs preparation. Optional electrical zero-limit markers and previously
seen zero selections are scoped to the current candidate instant. It rejects
a stale/resolved interval or a physical-navigation state.

The result reuses `BoundarySelection` and `TemporalLimit`: selected local G
duration, corresponding G endpoint and accumulated P, ordered `causes`,
conditional `deferred` limits, and a re-evaluation flag. A zero duration is
an **instantaneous** cut requiring resolution without clock advancement; a
positive duration must move both representable G and P clocks. Repeating an
unresolved zero signature raises `TemporalResolutionError`. The new
`select_duration_boundary` utility in `nav_coordinator` compares local
durations exactly. Distinct positive ETA/failure cuts a few ULP apart are not
grouped because their absolute G dates round together. An unrepresentable
positive cut blocks; the B1C-F2 arithmetic-tail rule remains a separate
post-commit rule in `GameLoop`.

The candidate set contains the requested horizon, `arrival_t` (the one
necessary absolute-date subtraction for legacy arrival), RUNNING job ETAs,
read-only emergency-failure cuts, existing `power_limits` from the current
electrical/charging snapshot converted from P using the pre-arrival constant
proper-time rate, and deployed-drone idle-drain return-reserve cuts. Exact
ties retain input order: arrival before jobs, stable prepared-job order, and
failure before completion for the same job. Queued/confirmation-held jobs
have no completion duration until preparation makes them runnable. Drone
reserve assumes fixed drain and return requirement; a job's discrete battery
cost is reconsidered at its own completion. No resources, RNG, events,
knowledge or public output are changed by selection.

**B2B/B2C consumer contract:** inside a candidate transaction, prepare jobs,
settle zero-time work and electrical regulation, then select a positive leg.
Integrate clocks, electricity with the *pre-completion* job load, wear and
other continuous effects only to that cut. Debit timers by the committed G
duration. At the endpoint settle continuous thresholds, arrival, failures
and jobs in their approved order; revalidate work after arrival, activate
new queues and reforecast. Publish a leg only after validation; retain
earlier committed legs if a later candidate fails. Do not invoke narrative,
radio, maintenance or RNG opportunities once per extra slice. With no
relevant cut, retain the existing one-call ordinary fast path.

This selector does **not** predict state changes caused by load shedding,
job effects, bay eligibility, passive-repair resources, autorecall creation,
survival, radio windows or narrative opportunities. Electrical zero checks
must be resolved on the candidate and the snapshot rebuilt; later changed
conditions require reforecast or an explicit technical block. `deferred`
only describes limits supplied with unknown time, not all unmodeled
phenomena. B2B/C must establish these guards before using the selector in
productive advancement. B2A leaves `_tick_interval` and physical navigation
unchanged. The ordinary probe still shows the four known job/arrival/power/
queue chunk differences and equal passive-repair results.

B2A focused validation: 151 tests and 14 subtests passed across the selector,
job risk and scheduling, B1C/F2, power, and proper-time electrical regressions.
The ordinary probe completed with the same four pending differences; no
general suite was run for B2A.

### B2B disposable-candidate leg

[`Engine._advance_ordinary_causal_candidate`](../../src/retorno/core/engine.py)
advances at most one positive B2A-selected leg on a **caller-owned disposable
candidate** and returns its selection and events. It is not called by
`Engine.tick`, `GameLoop` or the physical integrator. It does not clone,
commit or roll back a state; a caller must discard the candidate after any
exception or `OrdinaryCausalBlocked`. A zero requested horizon only settles
instantaneous work and returns without fictitious clock advancement.

`_settle_ordinary_causal_instant` applies a due legacy arrival before work,
prepares eligible jobs through `_begin_job_interval`, resolves zero ETA or
zero hazard with the shared one-use timer/resolver, and repeats for newly
eligible queues. It performs zero-duration electrical regulation, revalidates
jobs if regulation changes operating states, binds processed mathematical
zero limits to the current snapshot, and handles a due drone return-reserve
decision and immediate battery alert. It has a finite progress guard. Before
a positive leg, the unit rejects deferred limits and known uncoordinated
survival, narrative, radio, recovery and power-bus conditions.

The selected positive G duration drives `_advance_ordinary_clocks`; its
actual P duration drives the existing ordinary electrical and wear stage and
the B1A passive-repair opportunities. That stage runs **before** terminal
job effects, so a running job contributes its full power draw until its
completion or failure cut. The same G duration is debited once through
`_advance_job_timers`, including B1B hazard exposure. Continuous threshold
checks precede arrival; arrival is resolved before the shared job resolver,
which gives failure priority over completion for the same job. The unit then
activates new queues and closes zero-time successors at that same G instant.
It records returned events once on the candidate. Each subsequent call
prepares and forecasts afresh, so job effects that change demand cannot
reuse an old electrical decision. `causes` describes coincidences; it does
not itself define the order of unlike effects.

The unit blocks if an operating-state change, hull floor or drone status
change occurs inside a leg without a corresponding safe ordinary cut. A
known narrative deadline, pending radio record, recovery plan, critical
survival state, power-bus alert or unforecast deployed-drone low-battery
crossing also blocks before duration integration.
These guards are conservative: they do not establish complete forecasts for
system wear, radiation, life-support grace, radio discovery or all drone
conditions. In particular, endpoint electrical shedding that changes a
system state is rejected rather than crediting pre-shed wear or repair to
post-shed conditions. A blocked candidate is discarded; B2C publishes only
independently validated legs, reports unresolved local tails without skipping
real work, and retains earlier committed progress. B2D must
coordinate narrative, radio, structural recovery, alert ageing and other
outer-call opportunities, and extend cuts or guards for the remaining
unmodeled transitions. The B1A physical-navigation repair ambiguity after
electrical change remains separate.

If floating-point addition lands the absolute G clock on a legacy arrival
although the selected **local duration** was shorter, the candidate blocks
instead of declaring arrival. The shared job timer likewise retains positive
ETA at a nearby cut; B2C reports any remaining positive tail without turning
it into work or an early transition.

Focused B2B validation: **174 tests and 14 subtests passed**, including 23
new candidate tests, job/electrical/repair regressions and advanced-clock
cases. The historical ordinary probe still reports its four pending
chunk-dependent results; B2B is not wired to that path. No general suite or
benchmark was run for B2B.

### B2C internal transactional coordinator

[`Engine._advance_ordinary_causal_interval`](../../src/retorno/core/engine.py)
accepts a finite local G duration on a nonphysical state and returns
`OrdinaryCausalAdvanceResult(requested_s, advanced_s, remaining_s, events,
blocked_reason)`. It is an **internal, explicit path**: neither `Engine.tick`
nor `GameLoop.advance_interval` invokes it. Each iteration serializes the
current committed state into a disposable candidate inside the existing
`universe_rules_transaction` scope, runs one B2B leg, validates its selected
duration and representable clock progress, and publishes through the existing
`_commit_physical_state` stable-owner commit. The next iteration starts from
the newly committed state. Exceptions in preparation, integration, endpoint
resolution or publication return a technical block after the current leg is
discarded. Earlier legs remain committed. The same rule scope isolates its
call-local mutable configuration dictionary; world records, knowledge,
resources, RNG counters and events belong to the staged `GameState`.

The coordinator keeps the requested local duration as its remaining budget.
Only a successfully published positive leg reduces that budget; zero-time
work may commit but adds no elapsed time. An unrepresentable positive cut or
tail remains outstanding with a block reason. No absolute-date tolerance
marks a pending job, risk or arrival as complete. A finite zero-progress guard
prevents repeated instantaneous candidates. A caller can save the committed
state and resume from `remaining_s`; the coordinator never falls back to the
historical integrator after a block.

B2B may receive events from routines that also append them internally. Before
publication, B2C journals those records and merges them with the leg's returned events by their
monotone event sequence, records each exactly once in generation order, and
retains the existing recent-event bound. Discarded candidates publish no
events. The result contains only events from committed legs. The immediate
`GameState` owners retain their identity, including across partial progress.

The [directed B2C tests](../../tests/test_temp_01b2c.py) cover the four
ordinary probe scenarios, zero ETA, queue chains, arrival ties, emergency
failure, nearby ULP boundaries, passive repair, save/reload, injected failure
at each transaction phase, retry, and event ordering. A full, unsimplified
sandbox new game **at B2C validation** blocked before its first positive leg
at the due narrative opportunity; its state and time remained unchanged.
B2D1 later removed this particular gate. In a brief local
measurement (12 fresh synthetic states per case, 10 requested seconds),
median confirmation time was **3.0 ms without work** and **6.9 ms with a
2-second job** (two legs). These are diagnostic timings, not a throughput
benchmark or a productive fast-path result.
Focused validation passed **136 tests** across B2C, B2B, B2A, B1A, B1B,
B1C, the causal job scheduler, navigation coordination and inertial engine
repair. The historical ordinary probe still reproduces its four expected
chunk-dependent defects; B2C has not replaced that path. No general suite
was run.

**B2D activation prerequisites:** account for alert ageing and remaining
call-driven maintenance; forecast or conservatively block electrical, wear,
survival and drone transitions before crossing them. A safe fast path should use
the same causal semantics and validated boundary contract when there is no
eligible job or relevant cut, and avoid candidate cloning in that proven
case. It must not silently invoke the historical job ordering as a fallback.
The B1A repair ambiguity during physical navigation, broader G/P migrations,
independent external clocks, and complete radio propagation redesign remain
later TEMP-01C/D/E/F work where they do not gate a specific productive
transition.

### B2D1 semantic opportunities on the internal path

The B2C coordinator passes an immutable, commit-only opportunity context to
each B2B candidate. A discarded candidate cannot mark an opportunity used.
The existing B2A selector now admits a positive G cut for a scheduled
non-forced lore evaluation and for the arrival start of a **known, pending**
radio emission while the receiver and spatial/content gates admit it. No cut is introduced when
those dates are irrelevant. A due lore evaluation at the initial instant is
settled after zero-ETA jobs, without clock advance. At a positive cut, the
order is continuous integration, arrival, job risk/completion and queue
closure, scheduled lore, arrival-triggered recovery, then known pending radio
capture. At the end of the outer request, the existing forced lore evaluation
runs once, followed by general `advance_recovery_plans()` and one full
`retry_radio_opportunities()` discovery/retry. The default productive lore
call still runs both evaluations together; B2D1 only uses its new optional
flags on the internal path. Arrival recovery remains distinct and retains
the existing `ensure_exploration_recovery(..., "arrival")` call, including
its own plan advance and radio retry. No unrelated job or electrical cut
adds an outer radio search page, structural plan pass or forced lore pass.

Known emission capture reuses `capture_radio_opportunity()` and responds to
window starts or changed effective admission for each pending emission. The
signature uses the productive `radio_block_reason(state, opportunity)` gate,
including spatial, docking and content restrictions. When one reception
changes another emission's admission at the same instant, the coordinator
rechecks in deterministic key order until no newly eligible identity remains;
each identity is attempted at most once per invocation, with a finite guard.
An unchanged rejected admission is not retried at every computational cut.
Arrival recovery and a known-emission capture invalidate the previous cut
even if the routine returns no reception event. A receiver regime that
changes inside an unforecast leg causes an explicit block and rollback.
Undiscovered emissions remain on the existing outer-call search budget; full
trajectory/window intersection and reception during hibernation belong to
the approved later radio work. Structural recovery has no independent date
in its current contract: general reevaluation remains once per completed
outer request, while arrival invokes its event-specific path. If a later leg
blocks, only earlier committed opportunity effects persist; resuming does
not repeat a recorded periodic lore deadline or captured radio identity.

B2C now journals every append to a candidate's event history before its
50-record bound can evict it, merges that journal with events returned by the
candidate, and publishes unique IDs in generation order. This covers
multi-event radio/arrival routines and routines that record internally,
without using the recent history as the sole source of committed events.
The journal is discarded with a failed candidate. No public knowledge is
derived from a hidden candidate or an unreceived transmission.

The [B2D1 tests](../../tests/test_temp_01b2d1.py) exercise initial and
future dates, ties, cut-count independence, real local radio retry, a known
emission window, general and arrival recovery, more than 50 internally
recorded events, rollback, partial resume and hidden-world variation. A
full unsimplified sandbox new game advances **30 G seconds** through its
initial narrative opportunity without a new block. This short probe does
not establish productive readiness: B2D2/D3 still own alert ageing and
unmodeled electrical, wear, survival and drone transitions. The historical
ordinary path and productive physical navigation are unchanged.

Focused validation: **39 passed** in B2D1/B2C after the final radio-gate
adjustment; **59 passed** in the unchanged B2B/B2A/job/navigation group in
the same intervention; **29 passed** in directly related physical-navigation
tests and **13 passed** in selected structural-recovery smoke cases. Lore
smoke and 43 radio-spacetime smoke groups passed. The complete structural
and exploration smoke scripts stop at legacy `ship.in_transit` assertions
after physical Travel; those assertions are outside this internal path and
remain subject to QA-01. The historical ordinary probe retained its four
known chunk-dependent defects and call-independent passive repair. No
general suite or extended benchmark was run.

**B2D1-F directed validation:** 46 B2D1/B2C tests passed after the
effective-admission fix; all 43 radio-spacetime and 18 passive-communications
smoke groups passed. The added cases cover a content block released during
or after a finite window, discrete release, unchanged gates, dependent
emissions, eventless invalidation, rollback and resume, and an unchanged
outer discovery budget. B2D2 and later radio work remain outside this fix.

## Proposed causal order for an ordinary interval

1. At the current instant, prepare eligible jobs in a candidate transaction.
   Repeatedly resolve ETA-zero work and newly unblocked queues without
   advancing clocks. Stop only when no zero-time transition remains; require
   a status/event/queue change on each pass or report a technical block.
2. Forecast the earliest positive limit among running-job completion,
   legacy arrival, existing drone-reserve/electrical cuts, and the requested
   horizon. Select only exactly coincident local durations. A future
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

## B2D2 bounded survival unit (internal path)

The internal selector now includes the remaining **galactic** life-support
grace duration when `life_support` is offline. This preserves the current
productive time base; the approved P migration belongs to TEMP-01E. A leg
debits only the offline regime that existed throughout it. Arrival and due
work settle at its endpoint before the zero-duration survival consequence,
so a repair at the exact expiry may avert the lock. A new offline state from
endpoint work starts its grace at that instant, without charging the earlier
leg. The existing productive consequence routine owns the warning, counter,
reset and terminal reason. A `core_os` shutdown is settled immediately.

The coordinator commits the exact expiry cut and returns `terminal survival:
life_support_offline` or `terminal survival: core_os_offline` with the unspent
local duration. This is a committed terminal state, distinct from a technical
`OrdinaryCausalBlocked` rollback. Repeated requests cannot advance it. A
warning for the same zero-duration grace start is emitted only once. Arrival
still precedes work at an exact tie; emergency failure still precedes the
same job's completion.

B2D2-F reports that terminal reason even when expiry exactly matches the
requested horizon or a zero-duration request confirms an already due terminal
state. Once `core_os` shuts down, zero-ETA queue closure stops before another
job starts; an initially due narrative evaluation and later radio/recovery
opportunities do not run. At grace expiry, due arrival and work, including a
zero-ETA repair successor, still settle before the terminal check.

Existing `power_limits` continue to select battery empty/full, SoC, quality,
charging and regulation cuts. The productive electrical integrator and its
zero-time shedding remain the only state writers. B2D2 did not change those
equations. B2D2B below resolves selected electrical endpoint changes and
varying quality. An unforeseen health-state change or hull floor still rolls
back; the last committed leg remains available for resumption. B2D2C owns
wear-derived health and hull cuts; B2D3 owns drone maintenance and alert
ageing. No productive ordinary or physical-navigation path is switched to
this coordinator.

Directed validation: `tests/test_temp_01b2d2.py` covers expiry, restoration,
immediate `core_os` shutdown, arrival/work ties, battery empty/recharge and
rollback of an unsupported wear transition. A full unsimplified sandbox new
game at seed 1810 advanced both 30 G seconds and 3600 G seconds on this
internal path with no block. Before B2D2B, a 1,000,000-second request
committed 4624.000000000002 G seconds and blocked at the next
`low_quality_shed_timer` cut, +10 G seconds.

## B2D2B: electrical interval and terminal regulation

The internal candidate settles initial zero-time regulation before selecting
the leg. It captures regulated generation, load, charging allocation, battery
energy, operating mode, brownout persistence and system wear factors. The
productive electrical slice integrates energy, charging and timers for the
selected proper-time duration. At a selected timed-shedding frontier it
defers the terminal shed until the preceding interval's wear is priced. A
productive zero-duration regulation resolves that shed at the frontier. The
next candidate rebuilds its forecast from the resulting state.

System wear combines `nav_electricity.integrate_quality` and physical
navigation's `integrated_system_wear`: the exact piecewise-affine quality
integral under the pre-shed electrical snapshot, coupled radiation/hull
exposure and the productive ordinary wear coefficients. At rest the ambient
field is fixed; legacy transit uses its existing linear endpoint radiation
interpolation on a constant-speed coast segment. Drone dose uses that
segment's galactic radiation integral. This avoids retroactive post-shed
pricing and a constant initial-quality sample. A brownout first born at an
empty-battery endpoint starts its persistence clock at zero there. The
historical tick and physical navigation are unchanged.

One selected timed shed may change a noncritical system at the endpoint.
Jobs are rechecked for interruption and queued eligibility, and known radio
admission is probed against the terminal receiver state. An unselected system
transition, health-band change, unexpected energy debit or hull floor still
rejects the disposable candidate. B2D2C must select the first wear-derived
system-health and hull boundary before those transitions can be committed.
If a legacy transit field varies but has no positive physical distance, the
candidate blocks instead of fabricating an exposure.

Directed `tests/test_temp_01b2d2b.py` covers exact endpoint shedding, energy
and wear across it, varying quality, battery and brownout cuts, subdivision,
job/radio revalidation, rollback and terminal survival. The full seed-1810
sandbox probe now confirms the +10 G shedding cut and completes the
1,000,000 G-second request without a technical block.

### B2D2B-F: exact electrical threshold direction

At an exact critical-quality, low-SoC or quality-collapse threshold, the
internal causal integrator now uses the same crossing direction as the
selector's `power_limits`. A descending equality applies the post-crossing
regime; ascending and stationary equality retain the upper regime. A
critical-quality timer therefore accrues during the full pre-shed interval
when quality starts exactly at 0.4 and descends. Timed shedding is deferred
until its selected endpoint; the causal timer comparison does not advance it
by a clock-dependent tolerance. Instant settlement only records a zero-time
electrical limit as resolved after any executable regulation has actually
completed. Energy, pre-shed wear and subsequent job/radio checks keep the
B2D2B order. The default historical and physical paths remain unchanged;
wear-derived boundaries still belong to B2D2C.

## B2D2C: selected wear and hull boundaries

The internal selector first bounds the current electrical and operating
regime by the earlier ordinary cut. Within that interval it reuses the same
constant-speed legacy coast and ambient-radiation profile as the duration
stage. `radiation_limits` contributes positive ambient, internal-radiation
and hull-floor cuts. `first_integrated_wear_at` locates each system's next
0.85, 0.60, 0.35 or inclusive zero health threshold using the existing
quality integral and coupled hull/radiation exposure. At an exact strict
threshold, it searches for the first representable value below it. The
selector then compares these cuts with jobs, arrival, electricity, survival
and the requested horizon in local G/P durations.

Energy, exposure and wear are debited under the regime preceding the selected
frontier. Only selected health transitions may change a system there; an
unselected transition still rolls back the candidate. Generation and
distribution are refreshed and zero-duration electrical regulation follows
health resolution. The resulting conditions govern job interruption and due
effects, then known radio admission. Arrival still precedes due work. A core
shutdown settles terminal survival before later work or opportunities; life
support newly lost at the frontier starts its G-time grace there. Reforecasting
uses the new state on the next leg. Hull integrity may reach zero without a
new terminal consequence. The historical ordinary tick and physical
navigation remain unchanged.

Directed validation covers all health bands, exact equality, generation,
distribution, service and job changes, radio rechecks, terminal survival,
hull exhaustion, electrical proximity, G/P conversion and transactional
rollback. B2D3 still owns coordinated drone maintenance and alert ageing;
unselected or unsupported transitions remain explicit blocks.

### B2D2C-F: terminal interval debit and strict health cuts

After a positive leg, the internal candidate debits running jobs' G-time ETA
and cumulative emergency exposure exactly once, before checking whether
`core_os` shut down at its endpoint. A terminal shutdown suppresses discrete
job completion and failure effects, queued successors and later opportunities;
the already elapsed interval remains accounted for. Nonterminal resolution
still puts arrival before due work, and due work before life-support grace
expiry at an exact tie.

For a positive strict health threshold, the selector now searches directly
for the first representable health below the band even when initial health is
above it. It no longer commits a separate equality-only leg that can strand
the next crossing below an advanced G or P clock's resolution. The zero-health
threshold remains inclusive. If health already equals a strict threshold and
its genuine next crossing cannot advance the absolute clock, the candidate
still blocks and rolls back; no clock tolerance moves that transition early.

### B2D3A: drone maintenance and transition frontiers

The internal ordinary selector cuts deployed idle drain at low battery,
empty battery and automatic return reserve, and cuts external dose at the
productive warning/decay bands. It also selects docked decontamination bands
and deployed integrity floors. Repair opportunities retain the existing
one-second P cadence, stable drone-ID tie order, scrap cost and RNG; no
one-second G cuts are introduced. Charging remains in the productive
electrical P-time integrator, including its SoC and full-battery cuts.

Continuous charging, deployed drain, decontamination and passive repair use
the regime at the start of each selected leg. External dose is applied at
the endpoint, so a newly crossed dose band prices the following leg. Repair
is credited before endpoint system-health transitions and electrical shedding;
a newly restored bay starts earning time on the next leg. Running jobs first
receive their G-time ETA and hazard debit. Core shutdown then suppresses
their discrete effects and later drone return opportunities. Otherwise an
arrival precedes battery notices and automatic return, which precede job
effects and queue revalidation. A depleted deployed drone is disabled only at
its selected empty-battery frontier.

Directed tests cover bay shedding and wear, concurrent repair and RNG,
normal/slow charging, battery and dose cuts, return/job ties, save/load,
rollback and terminal survival. The full seed-1810 internal request remains
successful. The historical ordinary path and productive physical navigation
are unchanged. Alert ageing and its ordinary thresholds remain B2D3B;
broader activation and migration work remains B2E and later TEMP-01 phases.

### B2D3B: alert age and effective alert frontiers

The internal ordinary candidate refreshes alerts after zero-time work and
regulation, credits each positive leg's G duration to alerts active and
unacknowledged throughout that leg, then refreshes after endpoint arrival,
jobs, electrical regulation and survival. Age is stored as a float in the
current-version save. A newly active alert receives no preceding time; a
cleared alert keeps all preceding active time. Acknowledgement pauses credit,
and reactivation creates a fresh unacknowledged alert under the existing
severity rule. Public `alerts`/`alert explain` still display whole seconds;
event and first/last-seen dates retain their integer G chronology. The
historical and physical timer helper now retains fractional time as well,
without changing their ordering or navigation behavior.

The ordinary selector cuts at the existing absolute G bus-instability time
when distribution is damaged or critical. It also selects effective SoC
10%/25% and quality 0.25/0.70 alert comparisons, alongside existing
electrical limits. Docked decontamination selects the first dose below an
inclusive level threshold. Ship environmental and internal descending levels
use a local effective-classification cut; shared physical radiation forecasts
are unchanged. Endpoint work and arrival are settled before publishing
ordinary alerts, so a condition lasting zero time at a job tie emits no
transient notice. All selected cuts remain transactional; discarded candidate
ages and notices are rolled back. Core shutdown retains the preceding age
while suppressing later discrete effects.
### B2D3B-F: transactional completion of an arithmetic tail

If local subtraction leaves at most one G ULP and the absolute clock reaches
the requested endpoint, the candidate probes the residual interval after
endpoint effects. It closes the request only if no causal frontier remains in
that tail. A scheduled narrative evaluation already due at the rounded
endpoint is settled once before the probe. The candidate then runs forced
narrative, general recovery and general radio opportunities in its own
transaction and marks the arithmetic closure. The coordinator accepts only
that mark; it does not infer completion from the clock alone. A real pending
frontier or technical block retains the residue, and terminal survival skips
final ordinary opportunities. No extra duration, ETA, risk, energy, wear or
alert age is credited for arithmetic closure. Exact completion keeps the
existing final-opportunity order.

The remaining explicit blocks are classified for B2E as follows. The
uncoordinated candidate's narrative/radio/recovery outer-call gates need no
new mechanism in the coordinated interval, but productive activation must
route through that coordinator and verify its event order and throughput.
Deferred radiological isolation, unrepresentable G/P cuts, inconsistent
forecasts, nonprogressing zero cuts and unmatched state changes are defensive
numerical or invariant blocks; they must remain visible, not be removed to
force a probe through. G/P job-domain conversion belongs to TEMP-01B3;
onboard work, drone timing, survival/records and external/narrative migrations
belong to TEMP-01C/D/E/F. Physical-navigation maintenance and survival
audits remain separate. B2E still needs productive routing, focused real-state
integration and performance validation before B2V.

### B2D3A-F: disabled operators and effective integrity

The internal ordinary scheduler rejects queued and running work owned by a
disabled drone during preparation, before assigning owner occupancy or drawing
work power, ETA or emergency exposure. Zero-duration resolution and positive
endpoint revalidation use the same interruption event and one-time reserved
repair-scrap refund. Elapsed work before a drone becomes disabled at an endpoint
remains debited. `REBOOT_DRONE` retains its productive recovery exception, so a
queued reboot may start as soon as the disabled owner's prior job is removed.
Physical navigation and the historical ordinary scheduler retain their paths.

The automatic-return integrity cut now uses the drone's effective integrity
maximum, as does productive admission. Equality still passes the admission
gate; the selector targets the first representable value below it. A crossing
too small to advance the absolute clock remains an explicit transactional
block. Descending decontamination levels and their notices remain B2D3B.
