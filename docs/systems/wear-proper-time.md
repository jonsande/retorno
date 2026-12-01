# T-04B2 — ordinary system and hull wear in proper time

Implemented on `main` from `1b963ea` (T-04A, T-04B1, CANON v0.6.0).
Owning code: `src/retorno/core/engine.py`, specifically `_tick_interval`,
`_apply_degradation` and `_apply_hull_degradation`. Relativistic intervals
continue to come exclusively from `core/temporal.py`.

Ordinary `ShipSystem.health` loss and ordinary hull ageing now use ship proper
seconds. Rest uses the galactic interval; transit uses the already frozen speed
and clock interval, never a speed recomputed from current engine health. The
existing local-speed rule also feeds that clock calculation. No additional
velocity multiplier is applied. All configured base rates remain unchanged,
now interpreted per proper second for these two ageing routines.

The existing modifiers are preserved:

- System `k_power` quality penalty and `k_rad` normalized internal radiation.
- Sustained-brownout multipliers for power_core and energy_distribution.
- NORMAL transit system wear multiplier; CRUISE retains its existing modifier.
- Hull ambient-radiation modifier and its existing transit-or-hibernation factor.
- Existing health bands, state locks, forced isolation, god-mode protections,
  and ordinary engine health/module transitions.

At arrival the implementation reuses T-04B1's moving and stationary durations.
After the moving electrical segment, before arrival/jobs, it retains that
segment's final power quality, sustained-brownout Boolean, operating mode,
ambient-radiation point sample and hull-filtered internal sample. The second
sample uses the final stationary electrical state and final ambient/internal
readings. Wear is then applied in chronological segment order at its original
stage, after jobs, narrative and electrical integration. Explicit sampled
transit/mode arguments preserve the moving wear modifiers even though the
live ship has arrived. The stationary remainder is applied only when positive;
at exact arrival there is no extra wear pass for a zero-length remainder.

Without arrival there is one ordinary wear pass using the total proper interval
and the same end-of-electrical-interval quality/brownout/environment samples as
before. Brownout persistence is already onboard seconds under T-04B1. No timer
or electricity formula is modified here. Health transitions are still emitted
at the enclosing tick's galactic timestamp. Deterioration affects later
operations; it does not retroactively recalculate this tick's electricity,
frozen speed, arrival timestamp or proper clock interval. A reactor derated by
ordinary wear is sampled by the following tick's electrical generation.

Sampling remains deliberately coarse:

- Each segment uses its final quality and sustained-brownout condition for its
  whole duration. Threshold crossings inside that segment are not reconstructed.
- Jobs/repairs retain their existing galactic scheduling before the wear stage;
  completion times and intermediate health states are not replayed. Wear applies
  to the systems available at that stage, with their existing rates/coefficients.
- Environmental radiation remains a point sample. The existing interpolation
  reads the enclosing tick's advanced clock; at/crossing arrival it clamps to
  destination radiation even for the retained moving sample. This does not
  distinguish corridor exposure from arrival conditions precisely. Both internal
  samples use hull shielding before this tick's deferred wear; no continuous
  shielding/exposure integration is introduced.
- Long/small-step equivalence is established for stable conditions. Sampled
  quality, threshold transitions, repairs or changing radiation can still make
  coarse and subdivided ticks differ.

`_damage_hull` instantaneous damage and `_apply_radiation` dose integration are
unchanged. No relativistic external flux, interstellar-medium damage or new
radiation model is invented. Drone drain, integrity, charging, decontamination
and upkeep remain in their previous domain. Jobs, repairs, life-support timers,
hibernation rules, biological efficacy, narrative, radio, worldgen and recovery
remain unchanged; none is called twice for these wear segments. No per-second
loop, new save field or migration is added.

Engine ageing still produces LIMITED/DAMAGED/CRITICAL transitions and can block
future departure. The subsequent [engines speed implementation](engines-antimatter.md)
adds target selection, revised equipment ceilings and speed-tier fuel pricing;
it leaves this proper-time wear integration and its coefficients unchanged.

This closes A-TECH-005's specific system/hull ageing discrepancy against
C-TIME-003, as already recorded by CANON v0.6.0. Local manoeuvres,
acceleration/braking and in-transit speed changes remain open. `docs/canon/universo.md` is deliberately unchanged.
Player-facing EN/ES manuals describe ageing separately from dose. Existing
commands, help syntax and event strings need no additions.

See [verification](../testing/wear-proper-time-review.md) and
[the electrical contract](electrical-proper-time.md).

## Internal ordinary B2D2B integration

The internal causal candidate now combines the existing exact quality
integral with physical navigation's coupled radiation/hull exposure and
`integrated_system_wear`. It captures the regulated electrical and operating
state before the leg and uses that state for its whole preceding interval.
At a selected timed-shed boundary, productive zero-time regulation changes
the system only after this wear has been applied. Brownout's sustained
multiplier starts on the next leg when its threshold is attained at the
current endpoint. The productive historical wear stage and physical
navigation remain unchanged.

At rest the ambient field is constant. Legacy transit maps its existing
linear time interpolation to a constant-speed coast segment, so hull loss,
internal wear exposure and drone dose follow the field throughout the leg.
A system health-band transition or hull floor without a selected wear
boundary still rejects the candidate and rolls it back. B2D2C must locate
those first wear-derived transitions, including those that change
generation, radio or job eligibility.

## Internal ordinary B2D2C wear cuts

The internal coordinator now selects the first integrated wear crossing of
each system's next health band within the current electrical regime. It uses
the same `integrated_system_wear` and radiation exposure for forecasting and
debit; the ordinary rest path passes its actual non-transit hull conditions
to `first_integrated_wear_at`. Strict bands require a value below the
threshold, whereas zero is inclusive. Selected endpoint changes are applied
after preceding wear, then electrical and work conditions are rebuilt. The
coupled hull floor and existing radiological cuts are selected as well. An
unselected state change still rejects its disposable candidate. B2D3 remains
responsible for drone maintenance and alert ageing coordination.

B2D2C-F removes a redundant equality-only leg for positive strict health
bands: the integrated-wear search targets the first representable lower
health from either side of equality. Inclusive zero is unchanged. A truly
unrepresentable positive crossing at an advanced absolute clock remained an
explicit transactional block before B2V-A1; crossings outside its approved
gate still block.

## B2V-A1 approved bounded instantaneous strict-health rule

For a selected positive strict-band cut below absolute G/P resolution,
the [ordinary causal contract](ordinary-causal-advance.md) implements a
bounded instantaneous degradation. Starting exactly at a positive strict
threshold, the first lower `nextafter` health is applied through the existing
state classifier at zero elapsed time only after positive integrated wear is
proven within a representable outer request, the cut is first, and its lead
is at most `1e-9 s` G. The zero-time transition debits
no positive-duration wear, energy, job time, risk or maintenance; the following
positive leg integrates the full requested duration once under the changed
regime. Thus the approximation advances the regime change and may add one
health ULP through `nextafter`, but does not omit clock time or repeat a
positive-duration debit. The inclusive zero-health boundary and materially
large health jumps remain outside this rule. Unsupported cuts retain the
transactional block. No clock or save format changes are needed.
