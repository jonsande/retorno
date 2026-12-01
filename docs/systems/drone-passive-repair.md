# Passive drone repair — TEMP-01B1A

Spanish counterpart: [drone-passive-repair.es.md](drone-passive-repair.es.md).
Owner: [`Engine._advance_passive_drone_repair`](../../src/retorno/core/engine.py),
[`DroneState`](../../src/retorno/model/drones.py), and
[`Balance`](../../src/retorno/config/balance.py). This specification concerns
passive bay repair only. Charging, idle drain, dose, decontamination and
other maintenance retain their current time bases pending later TEMP-01 work.

## Implemented in B1A

- A repair opportunity occurs after each
  `Balance.DRONE_PASSIVE_REPAIR_INTERVAL_PROPER_S` of **effective ship proper
  time**, provisionally 1.0 s. Each drone persists fractional
  `passive_repair_progress_s` in the current-version save. A dormant fraction
  is retained but receives no additional time while work is unavailable;
  there is no backlog of missed opportunities.
- Only a `DOCKED` drone physically located in the ship's drone-bay sector is
  eligible. The bay must operate, energy distribution must meet its existing
  availability rule, scrap must cover the next opportunity, and integrity
  must be below the drone's effective maximum. A drone newly eligible at the
  end of an interval receives no time from the preceding interval.
- Due opportunities are processed in increasing proper-time offset, then
  stable drone ID order for simultaneous demands. Each spends the existing
  bay-dependent scrap cost before one risk draw, if the existing risk is
  nonzero. Success gains the existing `DRONE_REPAIR_INTEGRITY_PER_SCRAP`
  times the bay repair multiplier; failure applies the existing hit unless
  god mode suppresses it. Reaching effective maximum stops further attempts
  and debits. Resource exhaustion freezes remaining fractions at the instant
  of exhaustion.
- Ordinary `_tick_interval` passes its integrated `dt_ship`; physical
  `_tick_physical_segment` passes its actual segment `proper_dt`. Only this
  repair uses those P durations. Opportunity processing stops at full
  integrity or exhausted resources, so a long interval does not loop over
  irrelevant seconds.

## Current causal limit

The ordinary integrator still resolves jobs before electricity and
maintenance at the end of a requested tick. It cannot locate a bay, resource,
drone-location or integrity change caused by such a job *inside* that tick.
Electrical regulation can also change bay availability. B1A captures repair
conditions at the start and checks them at the maintenance stage. If the
global bay/risk/resource conditions differ, or a candidate drone's
integrity/effective maximum/eligibility differs, it credits **none** of the
ambiguous interval and retains its prior fraction. This conservative rule
prevents retroactive repair under newly acquired conditions, but may omit
valid earlier operating time. Exact partial credit and event ordering need
the ordinary causal slices of B2. No extra subdivision or job-rule change is
made here. A transient change that returns to the same snapshot is not
resolved by B1A and belongs to B2's boundary audit.

Physical travel already has segment cuts and a staged transaction. B1A uses
the state after zero-time job settlement as the start condition and executes
repair before endpoint job effects, while checking for electrical changes.
The physical departure policy may leave the bay off; P-time alone does not
make an unavailable bay repair.

## Focused validation

The [direct tests](../../tests/test_temp_01b1a.py) cover rest and legacy
relativistic durations, physical motion, fractions, save/reload, bay grades,
resource competition, full integrity, critical failure and RNG. The
[ordinary probe](../../tests/temporal_ordinary_probe.py) now reports the
same passive result for 1×10 s and 10×1 s: integrity 0.50 and scrap 90 from
integrity 0 and scrap 100. Its other four job/arrival/electricity/queue
defects remain pending B2. A brief direct measurement with one nearly full
drone took 0.97 ms for 10⁶ s and 0.76 ms for 10⁸ s, one opportunity in each
case; these are diagnostics, not a broad benchmark.

**Approved for later B1B:** emergency-job risk is continuous and cumulative,
with `P(failure,t) = 1 − (1 − p)^t` and a persistent random threshold.
**Approved tie rule for B2:** arrival precedes a job at an exact temporal tie,
then the job is revalidated. Neither rule is implemented by B1A.

## Internal ordinary coordination in B2D3A

The causal candidate now calls productive passive repair before selected
terminal bay-health and electrical shedding transitions. Its start snapshot
therefore remains valid for the full preceding leg, including a leg that ends
with the bay becoming unavailable. A bay restored at an endpoint contributes
only to later legs. Fractional P progress persists across save/load and
ineligible intervals; due opportunities retain time/ID ordering, exact scrap
debits and risk draws. The established cadence and costs are unchanged.

After B2E this coordination is productive for ordinary rest and legacy local
transit. `_tick_interval()` retains its historical ordering only as a
validation reference. Physical navigation's equivalent endpoint condition
audit is still pending. Directed B2D3A tests compare large and split intervals,
concurrent drones, scrap exhaustion, RNG and bay transitions.
