# Physical transit radiation forecast (NAV-BRAKE-01B3F)

## TEMP-01B2D3B internal ordinary level notices

The ordinary selector additionally chooses the first effective descending
ship environmental or internal radiation level. Equality remains in the
upper category because the productive level comparison is inclusive. Docked
drone decontamination similarly cuts at the first dose below an inclusive
level threshold. These alert cuts are local to the internal ordinary path;
the physical forecast and navigation integrator are unchanged.

`src/retorno/core/nav_radiation.py` is a pure, conditional forecast for the
one-dimensional `MotionSegment` positions in `nav_physics.py`. `Engine.tick()`
now admits a restricted internal inertial interval, described in
[navigation segments](nav-physics.md); this module does not change public travel,
alerts, hibernation or persistence. The earlier playable route interpolates
ambient radiation by elapsed ETA in `_compute_env_radiation_rad_per_s()`;
01B3F uses actual travelled metres instead.

## Spatial model and clocks

`RadiationProfile(A_m, B_m, A_rad_per_s, B_rad_per_s)` is immutable and requires
`B_m > A_m` and nonnegative endpoint rates. Ambient radiation varies linearly
with physical position between A and B. Before A it holds A's rate; beyond B
it holds B's rate, including overshoot and a stop beyond B. This endpoint rule
is provisional and does not model the full interstellar medium. Segment
position is in metres; conversion from light-years uses `LIGHT_YEAR_M` in
`nav_physics.py`. The profile never reconstructs position from a rest-start
plan or nominal ETA. Replacing one continuous segment with another at the same
position therefore does not change ambient radiation.

Rates are rad/s; integrated dose is rad. `integrate_segment_radiation()` accepts
any relative galactic-time subinterval of one segment and initial hull integrity
at its beginning. It reports ambient dose on both the galactic and ship proper
clocks, internal dose on the proper clock, and the integral of the normalized
internal radiation wear factor in proper seconds. Ordinary hull and system wear
use proper time. Productive drone dose still uses galactic time and a drone's
shield factor; this forecast does not apply drone effects.

## Hull and internal coupling

`internal_radiation_rate()` and `hull_decay_rate()` are the same pure formulas
used by productive `Engine._compute_internal_radiation_rad_per_s()` and
`Engine._apply_hull_degradation()`. Hull loss per proper second is the base
rate times `1 + (HULL_RAD_DECAY_MULT_MAX - 1) * clamp(env/HULL_RAD_REF)` and the
existing transit/hibernation multiplier. It stops at integrity zero; God mode
keeps hull fixed. Ingress is linear in `1 - current_hull` between its existing
min/max, so internal radiation uses the hull at each instant, never the final
hull retroactively. God mode still has a physical radiation rate and dose but
does not lose hull or system integrity.

The integrator splits at A, B, the hull-radiation saturation, and any hull-zero
instant. On each branch, `MotionSegment` gives proper time and position;
hyperbolic closed forms integrate ambient proper dose and its first proper-time
moment. Ordinary hull loss and internal dose then follow algebraically, with
the latter including the change in ingress while the hull wears. A bracketed
position/hull inverse resolves branch instants to floating-point time
resolution. No fixed-second stepping is used. `integrated_system_wear()`
combines a caller-provided quality integral with the normalized internal
radiation integral through `ordinary_wear_rate()` at its basis values; it
returns a calculated loss and never applies it.

Ambient galactic dose when radiation varies under acceleration, and the
clipped internal radiation wear factor, use deterministic adaptive Simpson
integration. Callers supply positive absolute and relative tolerances
(defaults `1e-8` and `1e-10`); the algorithm sums local a posteriori error
estimates, checks the aggregate against the requested tolerance, and raises
if the requested estimate is not met or refinement runs
out of floating-point/depth resolution. These estimates are numerical control,
not certified mathematical upper bounds. Tests compare against an independent
fine midpoint reference and exact constant/coasting cases. A future productive
adapter must retain this convergence failure as a hard cut and decide whether
a certified bound is required for powered movement.

## Conditional limits and invalidation

`environmental_limits()` predicts ambient elevated/high/extreme crossings,
hull-radiation saturation, and an upward hibernation wake threshold when
hibernating is requested. `radiation_limits()` adds ordinary hull-zero and
the first internal elevated/high/extreme and wear-saturation threshold even
when ambient radiation falls while ingress rises. It splits at A, B, hull wear
saturation and hull zero. On each smooth branch, with internal rate `R=E*I`,
`E' = spatial_slope*c*beta*gamma` and `I' = ingress_range*hull_decay_rate(E)`
until hull zero (or zero throughout God mode). Endpoint ranges for `E`, `I`,
`E'` and `I'` enclose the product and derivative over a branch. A product bound
can exclude a threshold; a derivative bound can prove one direction of motion,
after which bracketed bisection finds its first crossing. Ambiguous intervals
are bisected left first, so a later root cannot hide an earlier unresolved
interval. Constant fields before A and after B are recognized by their local
zero slope even if the route's overall slope is negative. All calculable limits
are proper-time `TemporalLimit`s; `select_next_boundary()` converts them using
the active segment and retains simultaneous causes and deferred limits.

The interval arithmetic is evaluated in ordinary floating point, with outward
one-ULP padding, and is **not a formally certified enclosure**. A candidate
root is accepted only if nearby rates separate the threshold by 64 ULPs; the
probe starts at the larger of 1024 time ULPs and `1e-12` of the remaining
segment, then expands. A branch that cannot be classified within 48 bisections,
8192 nodes, or representable proper-time progress returns `time_s=None` with
an explicit uncertainty reason. A tangency at an interior maximum, including
an exact threshold equal to that maximum, may therefore remain deferred. A
threshold just above the maximum can be excluded; one just below can yield the
first of two crossings. No fixed-second samples or invented times are used.
Productive movement must stop at a deferred limit until a certified enclosure
or another valid resolution is available.

The productive radiation classifications use `>=`. An initial rate within two
ULPs of a threshold is treated as equality to absorb the rounding of a
product of endpoint rate and ingress; this is a numerical heuristic, not a
change to the productive classifier. At an upward equality the
new category is already active. At a downward equality, the lower category is
entered only on the posterior side: a `post_crossing_check` at zero is emitted.
After processing it, `resolve_radiation_limit()` returns a marker bound to the
profile, segment, instant, hull integrity and operating flags. Passing it back
to a predictor with the same snapshot removes only that zero. Direct calls to
`environmental_limits()` must pass `hull_integrity` and operating flags when
reusing such a marker. Repair, damage, hibernation or God-mode changes, a new
profile or segment, or time advance make the old marker inapplicable.
Mathematical cuts,
classification changes, future alerts and a hibernation wake remain separate;
the predictor sends no notifications. Endpoint plateaus do not generate false
downward crossings.

`radiation_invalidation_reasons()` detects a changed profile or segment,
unexpected hull integrity, physical position, or operating snapshot
(`in_transit`, `hibernating`, `god_active`) relative to the prediction. The
caller must supply the latter two snapshots if it wants those checks and
resample after destination/radiation endpoint changes, segment interruption,
repair or extraordinary hull damage. No query
mutates `GameState` or consumes RNG. Before public physical movement can be enabled,
the causal adapter must combine these proper-time limits and wear
integrals with electric quality, engine-health and galactic job limits, resolve
same-instant effects, and replan from real position/speed. Deferred internal
limits near tangencies or floating-point resolution still need certified root
enclosures before those intervals can be accepted. Since 01B3H-A, the
internal powered adapter rejects unresolved deferred limits and requires a
prepaid segment receipt; automatic emergency braking remains pending. Crossing
B is not a successful arrival and creates no waypoint.
