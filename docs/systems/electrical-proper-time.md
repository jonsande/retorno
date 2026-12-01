# T-04B1 — ordinary electricity in ship proper time

## TEMP-01B2D3B internal alert coordination

The internal ordinary selector adds alert classification cuts at SoC 10% and
25% and power quality 0.25 and 0.70, using the existing electrical forecast
and proper-time energy trajectory. It revalidates alerts after zero-time
regulation and after endpoint work, so a completed job's load or generation
change cannot leave a stale or transient notice. Distribution instability
uses the existing absolute G threshold of 120 s when the system is damaged
or critical; its temporal meaning is still a later policy decision. The
productive physical integrator and its thresholds are unchanged.

Implemented on 2026-11-10 after T-04A. The owning code is
`src/retorno/core/engine.py`; `core/temporal.py` remains the sole relativistic
interval calculation. This change keeps all configured powers, capacities,
efficiencies, thresholds and automatic shedding rules.

`power_core` generation and active system/job electrical demand are onboard kW.
The ship battery stores kWh. `Engine._integrate_power_interval(state, dt_ship)`
uses onboard seconds for battery charge/discharge, `low_q_shed_timer_s`, and
`brownout_sustained_s`. Existing charge/discharge rate limits, efficiencies,
capacity clamps, power quality and instantaneous shedding remain in force.
Generation and load are instantaneous kW, with no velocity multiplier on the
power itself. Only the integration interval changes. At rest it is identical
to galactic elapsed seconds, including when the power profile is CRUISE.

`Engine._tick_interval` reuses the intervals already calculated for the ship
clock. Interstellar movement uses T-04A's frozen `transit_speed_ly_per_year`,
including after engine damage, repair or configuration changes. Local movement
uses the existing 20 km/s speed. Hibernation does not scale electrical energy
by the separate biological ageing rate.

An electrical segment still samples generation, computes load and shedding,
updates the low-quality timer, integrates battery energy, and updates quality
and brownout persistence in the existing order. Without arrival this remains
at the same point in the outer tick, after jobs and the lore scheduler. The
initial generation sample is retained as before; this task does not reschedule
jobs or reconstruct their completion times inside an interval.

When a tick reaches or crosses arrival, electricity has two segments:

1. Integrate the moving proper-time interval with the in-flight electrical
   state, before arrival hooks and job completion can replace that state.
2. Process the existing arrival, jobs and lore/recovery calls once, in their
   existing galactic order. Refresh generation for the resulting state and
   integrate the stationary remainder, where proper and galactic seconds agree.

At exact arrival the second segment has zero duration. It refreshes final
telemetry/regulation without charging or discharging energy for that segment.
A change to generation or load at arrival cannot price the preceding transit.
The electrical integrator does not invoke a narrative scheduler, advance clocks,
process jobs, change location, apply wear or maintain drones. There is no
per-second simulation loop. Existing drone decision boundaries in `Engine.tick`
remain intact; T-04B2 also reuses these segments for ordinary system/hull wear.
Electrical events retain the existing enclosing tick's galactic timestamp.

`clock.t`, `last_dt`, navigation ETA, historical events, narrative and radio
remain galactic. T-04B2 converts [ordinary system/hull wear](wear-proper-time.md)
to proper time without changing this electrical policy. Jobs, repairs, radiation,
drone consumption/charging/maintenance and life-support/hibernation rules still
receive their existing galactic interval once. Antimatter departure charging and abort rules
are unchanged. New saves persist the existing power values and timers without
new fields, migrations or changes to the save format.

Existing dependencies and limits are explicit:

- Sustained brownout and power quality still feed the existing wear model.
  The persistence threshold is measured onboard. T-04B2 now also measures the
  wear interval onboard, preserving its existing quality/brownout multipliers.
  These sampled conditions can activate consequences at different galactic times.
- Jobs and drone support already read electrical availability. Changed energy
  may change their admission/support, but their durations, drain and maintenance
  rates are not converted. No additional electrical cost for drones is added.
- Continuous reconstruction of battery-empty/full instants, intermediate job
  transitions and repeated shedding thresholds inside a large tick is outside
  this task. The existing sampled policy remains. Long/small-step equivalence
  is tested for stable circuits without such transitions.
- Recovery opportunity forecasts in `core/deadnode_opportunities.py` still use
  their existing coarse galactic-duration energy estimates. They are not the
  runtime integrator and have not been migrated or used as an energy oracle.

CLI/Textual power readings keep their commands and units. The bilingual power
manuals explain onboard kW/kWh and timers; no help command syntax or event text
changes are needed. Tests and results:
[verification](../testing/electrical-proper-time-review.md).

## PT001-07B update

The account above preserves T-04B1's historical scope. Since 07B, drone
charging adds variable kW load and is integrated in proper seconds alongside
electricity. Other drone maintenance still uses galactic seconds. The
[charging specification](drone-charging.md) defines calibration, the 25%
reserve threshold, allocation, and causal cuts.

## Internal ordinary B2D2 coordination

The internal ordinary candidate reuses `power_limits` for battery, SoC,
quality, charging and regulation cuts and `_integrate_power_interval` for
state changes. B2D2 leaves the productive equations and path unchanged.
Wear-driven generation and distribution transitions still require a
reliable health cut before their changed electrical conditions may be used
for a following interval. An unpredicted change rolls back its candidate.

## Internal B2D2B endpoint regulation

The causal candidate uses the same productive electrical slice to integrate
energy, drone charging and timers under the initially regulated load. When
`power_limits` selects a timed shed at the leg endpoint, the slice defers that
terminal action. After the old regime's wear is accounted for, the
productive zero-duration slice performs the shed and refreshes load, quality
and brownout. The next candidate recomputes its limits, and job and known
radio conditions are rechecked. A timed shed encountered before the selected
endpoint rejects the candidate. An empty battery that first produces
brownout exactly at the endpoint contributes no preceding brownout seconds.

Energy is checked against the existing battery forecast for the pre-shed
load. The historical ordinary and physical-navigation calls retain the
default slice behavior and electrical equations. Wear-driven health cuts
remain B2D2C work.

The internal causal slice uses `power_limits` for the active side of exact
quality and SoC thresholds. Equality with a descending trajectory enters the
lower regime; equality with an ascending or stationary trajectory does not.
This applies to the critical-quality timer, low-SoC regulation and quality
collapse. The timer has no clock-size-dependent early-shed tolerance in this
path: a shed occurs at its selected frontier, after preceding wear. Zero-time
settlement blocks if executable electrical regulation remains pending rather
than recording its limit as resolved. These B2D2B-F rules do not change the
default historical or physical-navigation slice.

## Internal B2D2C wear-driven electrical changes

Power-core and distribution health cuts are now selected from integrated
pre-frontier wear. After their health states change, the internal candidate
recomputes generation, enforces distribution consequences and runs productive
zero-duration regulation before checking jobs and radio. The preceding leg
retains its old generation, load and energy debit. The next leg forecasts
from the regulated state; unexpected changes still roll back. No productive
historical or physical electrical behavior changes.
