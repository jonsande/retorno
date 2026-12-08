# Current development status and pending work

Spanish counterpart: [current-status.es.md](current-status.es.md). DOC-DEV-01
snapshot. The historical [`TODO.md`](../../TODO.md) remains unchanged and is
not a current implementation specification. Technical owners are indexed in
[system-contracts.md](system-contracts.md).

## Implemented and observed

- **Implemented and approved:** NAV-BRAKE R2 and R2-F. As an earlier milestone,
  the R2-V general suite passed 642 tests and 169 subtests. After R2-F, the user
  personally ran one definitive general suite on Ubuntu with the exact result
  `646 passed, 169 subtests passed in 358.01s (0:05:58)`. R2-F also passed four
  new targeted tests and 65 related regressions during its intervention. See the
  [R2 review](../testing/nav-playtest-r2-review.md) and
  [navigation physics](../systems/nav-physics.md).
- **Real playtest observation reported by the developer:** the later journeys
  to HARBOR_12 and P-4.2.2.0 finished without technical errors. This does not
  close every transit issue.
- **Measured on private save copies after R2-F:** PT001-04 and PT001-05
  hibernation processing took 12.00 s and 13.81 s, with arrival and unchanged
  fuel. R2-E had measured 3.44 s and 7.12 s. R2-F restricted extended blocks
  to stable nominal coast; no further optimization was attempted. See the
  [R2-F measurement record](../testing/evidence/MEDICIONES-R2-F.json).
- **Implemented in PT001-07B and corrected in 07B-F:** variable-load drone
  charging, reserve above 25% SoC, and causal cuts after effective regulation.
  The 07A proposal, previously held only in a
  conversation, is now recorded in the
  [charging specification](../systems/drone-charging.md). See the
  [targeted verification](../testing/pt001-07b-review.md).
- **PT001-07 approved after definitive general validation reported by the developer:**
  `677 passed, 169 subtests passed in 362.72s`. This is the completed
  PT001-07 validation result, not a suite run in PT001-08.
- **PT001-01/09-B definitively validated as reported by the developer:**
  `727 passed, 169 subtests passed in 461.08s`. TEMP-01A did not rerun that
  suite. The [scheduler diagnosis](../testing/pt001-01-09-diagnosis.md)
  retains its focused measurements and remaining real-terminal limitation.
- **Implemented and reviewed in PT001-08, 08-F, and 08-F2:** normal hibernation hides simulation progress,
  clocks, and intermediate panels until wake; debug mode retains real progress
  through the existing mechanism. Technical blocks return to the interface
  with automatic time paused and actual progress shown, without wake narration.
  The recorded end event also presents a technical stop when consulted later. See the
  [presentation record](../testing/pt001-08-review.md).
- **Implemented in PT001-10:** CLI and Textual now explain specific departure
  blockers through the same pure public diagnosis; route rows use it too.
  Hidden destinations remain indistinguishable from absent ones. See the
  [focused validation](../testing/pt001-10-review.md).

## Open playtest issues and design directions

**D2B2-A implemented:** the inertial path now executes ordinary interior jobs
through the productive causal scheduler, with shared drone battery, dose,
integrity and return cuts in the physical selector. A private copy of the
PT002-03 real save reproduced the original queued `drone deploy! D1` block;
after the change, D1 deployed, moved to `PWR-A1`, repaired `power_core`, and
returned to the bay. Public `power on` commands restored `power_core` and
`energy_distribution`, making braking capacity available again. The ship
continued inertially at the same beta and fuel balance; no braking recovery
was claimed. Four new tests and 127 directly related regressions passed in
focused runs; the general suite was not run. See
[navigation physics](../systems/nav-physics.md). That was the D2B2-A baseline.

**D2B2-B implemented locally, pending review:** effective braking restoration
now replans and resumes the same paid journey automatically through CLI and
Textual's shared GameLoop. The old manual recovery preparation, repair
evidence and repeated-charge pipeline has been removed from the productive
engine; historical state fields remain for the current-save layout. A private
PT002-03 copy used public deploy, move, repair, recall and power commands:
braking resumed while recall was still running, without engine repair or fuel
debit. Recall completed during the brake. The vessel then stopped beyond
ECHO_7 at physical waypoint `NAV_PT_0001`, with no fictitious arrival and
unchanged antimatter. Focused tests cover restoration, successive losses,
trajectory selection, persistence, interior work, physical stops, drone cuts
and rollback. B1 corrected causal and electrical coordination, the 15%
threshold and local horizon resolution; B2 verified persistence and rollback
and corrected the overshoot notice during recovered braking. Each increment
passed its focused tests; combined validation of the final tree remains
pending. The general suite was not run. Waypoint departure was handled in
D2B2-C; the remaining propulsion losses belong to D2B2-D.

**D2B2-D1 implemented locally:** effective electrical or operational loss
during positive-beta nominal acceleration now enters inertia from the real
acceleration segment, wakes hibernation, and can resume the same paid journey
through D2B2-B automatic braking. The 35% preventive brake remains available
when only acceleration capability is lost. The stationary beta-zero case is
addressed in D2B2-D3; the remaining positive-beta nominal and preventive
losses are addressed in D2B2-D2. See [navigation physics](../systems/nav-physics.md).

**D2B2-D2 implemented locally:** transient propulsion loss in nominal cruise
preserves a viable paid plan. Unavailable braking at the nominal boundary or
the 35% preventive transition, and loss during active preventive braking,
enter inertia from actual motion with an emergency notice. D2B2-B restores
braking automatically without another charge. Directed GameLoop regressions
also cover electrical loss after a positive acceleration interval, emergency
wake, persistence and fuel conservation. The beta-zero case is addressed in
D2B2-D3; NAV-BRAKE-01C remains open. See
[navigation physics](../systems/nav-physics.md).

**D2B2-D3 implemented locally:** a paid nominal departure cancelled before
physical acceleration refunds its exact prepaid fuel once and returns the
ship to ordinary time at its real origin. Operational and electrical failures,
hibernation wake, repair, a later public journey and save/load have directed
GameLoop coverage. Positive-beta interruptions retain the paid journey and do
not refund it. See [navigation physics](../systems/nav-physics.md).

PT002-03: a private copy of the real post-wake save reproduced a zero-time
`power_core` load shed at 10% SoC while nominal braking was active. The old
physical transaction rejected propulsion and rolled the shed and its event
back, causing the automatic block. The localized braking transition now
commits that electrical loss, invalidates the nominal plan, continues by
inertia, and wakes hibernation as an emergency without pausing automatic time.
Warnings distinguish the loss, inability to stop with immediately restored
previous braking, and actual destination crossing. The invalid nominal ETA
is hidden. A directed regression and real-copy continuation are recorded in
the PT002-03 delivery; the general suite was not run. Electrical restoration
and public recovery, other maneuver loss histories, and later causal or
survival boundaries remain pending. See [navigation physics](../systems/nav-physics.md).

PT002-01: the first real PLAYTEST-002 PROLOGUE launch stopped at G/P/B=0.
Diagnosis and correction are recorded in [ordinary causal advance](../systems/ordinary-causal-advance.md).
The productive first tick and Textual automatic continuation now pass focused
validation. PLAYTEST-002 remains in progress; the general suite was not rerun.
PT002-01V found and corrected a stale OFFLINE health cut in ordinary B2V-A1
and physical forecasts. Four new directed cases plus 30 directly affected
regressions passed. The wider real playtest is still pending.

PT002-02: a real save from the second hibernated trip blocked at a physical
electrical timer cut. The represented endpoint carried a 27 ns proper-time
tail after load shedding; fixed-power energy validation differed from the
actual two-regime integration by 1.125e-12 kWh. A local two-regime check now
accepts only this bounded, observed timer case while retaining material-error
blocking. Five new directed tests and 65 related regressions passed. On an
isolated copy, automatic time, a short hibernation, and hibernation to
HARBOR_12 completed. The original save and player profile were untouched; the
general suite was not run. The playtest remains in progress.

TEMP-01B2E directed validation: 11 new productive tests, 145 B2D/physical/
hibernation regressions, and 60 historical/automatic/drone regressions passed
in separate focused runs. A later affected-path run passed 66 cases; the final
new/scheduler run passed 22. The seed-1810 productive 1,000,000 G-second request
completed; the ordinary probe's four job/arrival/electrical/queue defects are
closed. No general suite or real player save was available for this phase.
Short comparative timings and the strict-health clock-resolution block are
recorded in [ordinary causal advance](../systems/ordinary-causal-advance.md).
TEMP-01B2E-F focused validation passed 19 B2E tests, 56 related hibernation/
automatic/physical regressions and 10 startup regressions. It did not run a
general suite or benchmarks.
TEMP-01B2V-B directed runs passed 46 new/productive/runtime cases and 60
related A1/survival/physical/hibernation cases. Private in-memory copies of
PT001-04 and PT001-05 advanced one physical second and round-tripped through
current save/load; PT001-06 retained its expected causal survival block.
The physical subresolution job-ETA reproduction and its recovery path are recorded in
[nav boundaries](../systems/nav-boundaries.md).
The user's subsequent 1,002-test general run identified regressions in six
legacy modules. TEMP-01B2V-B-F updates their expectations for committed object
replacement, causal interval partitioning, confirmed local durations and
one-ULP clock rounding. Its productive correction rejects invalid frozen
legacy transit speeds before transaction staging. The six affected modules
and the directly related B2V-B regressions passed in a focused run. The user's
subsequent general suite passed **1002 tests in 607.64 s (0:10:07)**,
completing TEMP-01B2 technical validation. PLAYTEST-002 is next. The physical
subresolution ETA diagnosis remains open.

| ID | Status | Issue or approved outcome; technical work remaining |
| --- | --- | --- |
| PT001-01/09 | B implemented; definitive general validation complete | Automatic time retains active-time debt after missed deadlines and recovers it in bounded, yielding steps. Pauses, manual advance, hibernation, errors and close discard debt; permitted restarts begin fresh epochs. 727 tests and 169 subtests passed. Sustained overload and real-terminal perception remain open; see the [diagnosis](../testing/pt001-01-09-diagnosis.md). |
| PT001-06 | 06B1: physical core shutdown implemented; 06B2 pending | The real save confirms terminal `core_os` shutdown at the opening physical instant without movement. A shutdown reached during motion retains elapsed physical state and work debit, then stops further effects. GameLoop, automatic time and hibernation classify the result as terminal; current-version save/load preserves the lock and motion. Public critical-system shutdown prevention remains. Physical life-support grace belongs to 06B2. |
| PT001-07 | Approved; definitive general validation complete | Variable charging load and reserve with a 25% SoC threshold, energy accounting, and causal cuts after effective electrical regulation. 677 tests and 169 subtests passed. |
| TEMP-01 | B2E productive activation and B2V-A1/B/F implemented; TEMP-01B2 technical validation complete; PLAYTEST-002 next; B1A/B1B/B1C consolidated; B2A/B2B/B2C approved; B2D1/F internal; B2D2/F survival approved; B2D2B/F, B2D2C/F, B2D3A/F and B2D3B/F implemented internally | [Passive bay repair](../systems/drone-passive-repair.md) uses persisted one-second ship-proper opportunities. [Emergency job risk](../systems/emergency-job-risk.md), including F/F2 numerical fixes, uses a persistent exponential threshold and cumulative exposure. B1C extracts the historical ordinary tick into named phases, while F/F2 preserve physical local-duration and endpoint resolution. Definitive user-run general validation after B1C-F2: **771 tests and 169 subtests passed in 484.24 s**. The [ordinary causal design](../systems/ordinary-causal-advance.md) coordinates scheduled lore, known radio windows, recovery and exact G-time life-support expiry on transactional legs; B2D2-F reports terminal shutdown at exact endpoints and zero duration. B2D2B separates selected terminal shedding from prior energy and integrated-quality wear, then revalidates work and radio. B2D2B-F aligns exact electrical threshold direction in the selector and causal integrator and prevents early timer shedding. A full seed-1810 new game completes a 1,000,000 G-second internal request in directed validation. B2E now routes productive ordinary advancement through the causal coordinator. B2D2C selects integrated system-health, hull-floor and radiological cuts, then resolves generation, distribution, jobs, radio and survival at their frontiers. B2D2C-F accounts for elapsed job ETA and hazard before terminal core shutdown and removes redundant strict-health equality cuts at advanced clocks. B2D3A/F coordinates drone maintenance, battery/dose frontiers, return and disabled operators. B2D3B adds fractional G alert age, effective alert/radiation frontiers and endpoint revalidation on the internal path; B2D3B-F coordinates final opportunities with arithmetic request closure. All productive jobs remain G; TEMP-01B3 and later TEMP-01C/D/E/F migrations have not started. |
| PT001-08 | 08-F2 implemented; focused validation complete | Normal Textual hibernation stays dark during processing; CLI remains silent after its cleared screen. Existing debug mode shows real progress. Ordinary and legitimate emergency wakes retain their sequence. Exceptions and returned causal blocks pause automatic time, show actual progress, and omit wake narration; the recorded end event reports a technical stop on later consultation. CLI can still save on exit. |
| PT001-10 | Implemented; focused validation complete | Specific EN/ES departure diagnostics cover engine power/health, target speed, transit/docking, route knowledge/range, fuel and electrical/core OS restrictions. CLI, Textual and route rows share the read-only result. Admission and debit remain in Engine. |
| QA-01 | Future audit pending | Audit regression scripts excluded from automatic pytest collection, assess their current contracts and decide explicitly which should be collected or run separately. No QA-01 implementation in PT001-01/09-A. |
| BAL-01A | Audit pending | Audit the materials and scrap economy before changing repair balance. |
| BAL-01B | Balance pending | Review repair timing and economics after BAL-01A. The user's provisional preference is **35 ship-proper seconds per passive repair operation**; the implemented one-second cadence remains unchanged in this intervention. |
| BAL-01C | Policy design pending | Configurable automatic-maintenance policies are approved conceptually: enable/disable, target integrity, and a protected scrap reserve. No policy implementation yet. |
| PT001-11 | Approved design; implementation pending | `ACTIVE` during acceleration and braking; `STANDBY` during cruise with early reactivation; automatic `OFFLINE` after the ship actually stops at its destination. Separate operational state, system health, and disconnection cause. Reactivation for a new departure, power use, wear, and startup times need definition in NAV-BRAKE-01C. |

These rows distinguish observed defects from approved future behavior. None
claims PT001-11 is implemented; PT001-06B1/B2 cover physical core shutdown
and life-support grace. Causal, economic,
transactional and knowledge contracts remain in force.

## Immediate TEMP-01 work

- **TEMP-01B2D3A-F:** internal ordinary admission and zero-duration resolution
  reject disabled drone operators; `REBOOT_DRONE` remains eligible. The recall
  integrity cut uses effective maximum integrity and strict crossing.
- **TEMP-01B2D3B/F:** internal alert coordination and transactional final
  opportunities at arithmetic request closure implemented.
- **TEMP-01B2E:** productive ordinary routing, partial outcomes, frontier
  interruption, terminal classification and CLI/Textual hibernation integration
  implemented. B2E-F closes hibernation-end recovery after terminal/technical
  stops, publishes opening-tick events once and preserves confirmed local
  duration. The historical ordinary phases remain for reference.
- **TEMP-01B2V-A1 (approved and implemented):** the reference advanced-clock
  strict-health block resolves through a bounded instant transition. Only an
  earliest, positive integrated-wear cut at exact positive-band equality may
  settle this way, with at most `1e-9 s` G of early regime change and one
  health ULP of quantization. The full positive duration remains accounted
  once; unsupported cuts still block atomically. Save/load and directed
  ordinary/physical handoff were exercised. The [ordinary causal contract](../systems/ordinary-causal-advance.md)
  records the rule and remaining limits. Persistent compensated clocks and a
  general effective-time policy are not approved. **TEMP-01B3** still owns
  explicit G/P job domains; **TEMP-01C/D/E/F** retain their approved temporal
  migrations.
- **TEMP-01B2V-B (directed validation complete):** offline life support within
  its grace pauses automatic time while allowing post-hibernation exploration
  recovery. Physical `last_dt`, automatic debt and hibernation budgets now use
  confirmed local durations. The [physical ETA diagnosis](../systems/nav-boundaries.md)
  reproduces a subresolution arithmetic residue and a distinct positive tail;
  a physical completion rule needs design approval before changing the current
  exact-ETA contract. The demonstrated DEBUG-wait case is recoverable by
  cancelling the affected job and does not by itself prevent PLAYTEST-002.
  Normal-play frequency is unmeasured; PLAYTEST-002 remains pending.

## General roadmap beyond TEMP-01

- **TEMP-01B3 and TEMP-01C/D/E/F:** retain the approved typed job-domain,
  onboard-work, drone, survival/records and external/narrative migrations in
  the order specified by the [temporal audit](../systems/temporal-bases-audit.md).
- **PT001-06B2 implemented locally:** physical life-support grace uses the
  ordinary G-time debit, recovery and terminal order at causal cuts, including
  simultaneous repairs. Directed checks cover GameLoop, automatic advance,
  hibernation wake and current-version save/load. See
  [navigation physics](../systems/nav-physics.md).
- **NAV-BRAKE-01B3H-D2B2:** A/B implemented locally; C/D remain pending.
  Retain the full identifier for the previously recorded D2B2 milestone.
- **NAV-BRAKE-01C:** pending engine operational-state work associated with
  PT001-11.
- **NAV-BRAKE-02:** new navigation sounds, events and alerts remain pending.
- **BAL-01A/B/C** and **QA-01:** pending economy, maintenance-policy and
  regression-audit work as described in the issue table above.
- **Physical-navigation causal maintenance audit:** an equivalent review of
  drone maintenance coordination in productive physical navigation remains
  pending.
- **PLAYTEST-002:** in progress; PT002-01 boot correction passed focused validation, with the remaining real-play validation pending.
- **GIT-01:** audit integration and assess a possible merge of
  `feature/nav-brake` into the main branch. First evaluation follows B2E/B2V
  and a satisfactory real validation game; this records no merge approval.

Handle open issues in small, reviewable interventions. Preserve original
saves and unrelated edits; use the [work rules](working-rules.md).
