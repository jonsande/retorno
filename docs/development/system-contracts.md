# System contracts: index and cross-system invariants

Spanish counterpart: [system-contracts.es.md](system-contracts.es.md). This
index points to owning specifications; it does not replace them. **Implemented**
means current behavior, **approved** means binding design that may remain
unimplemented, and **proposal** needs a technical decision.

## Interpretation of simulation contracts

The physical and causal coherence required by these contracts does not imply unlimited mathematical precision or an exhaustive simulation of every phenomenon.

Contracts may define explicit approximations, abstractions, discretizations and probabilistic models when they suffice to preserve the coherence of the universe and relevant gameplay consequences.

Guarantees must be evaluated according to the approved simulation resolution and rules, not a requirement for absolute mathematical exactness.

Interpret numerical guarantees at the precision each mechanic needs for coherent, meaningful outcomes; storage precision alone does not set validation precision. Negligible discrepancies may be resolved consistently when they cannot accumulate into material resource changes, exploits, incorrect threshold decisions or causal differences. Document concrete tolerances and resolution rules in each subsystem's owning specification, with their units, scale and gameplay justification; this index sets no universal tolerance.

This principle does not authorize unilateral weakening of existing contracts. Changes to their guarantees require justification and an approved design decision.

See the full numerical sufficiency principle in [working-rules.md](working-rules.md).

## Contracts and invariants

- **D2B2-A/B implemented:** ordinary
  interior operations during inertia follow operational state and local
  conditions rather than galactic-frame speed. Restored effective braking
  automatically replans the original paid journey without another authorization
  or charge. The former manual recovery contract is historical. Owners: [navigation physics](../systems/nav-physics.md),
  [engine and antimatter](../systems/engines-antimatter.md),
  [emergency job risk](../systems/emergency-job-risk.md), and
  [drone charging](../systems/drone-charging.md).

- **Required; implemented on the documented paths:** physical motion,
  galactic and proper clocks, electricity, radiation, wear, job limits and
  propulsion limits advance causally where supported. A failed physical atomic
  tick leaves the prior committed state intact. Ordinary job completion
  now resolves at causal G frontiers through B2E; strict health crossings below
  G clock resolution can still block explicitly. Owners:
  [navigation physics](../systems/nav-physics.md),
  [boundaries](../systems/nav-boundaries.md),
  [electrical time](../systems/electrical-proper-time.md),
  [wear](../systems/wear-proper-time.md),
  [radiation](../systems/nav-radiation.md).
- **Implemented:** drone charging draws variable power and accounted energy
  in proper seconds, with reserve use gated by SoC. Owner:
  [drone charging](../systems/drone-charging.md).
- **Implemented in TEMP-01B1A:** passive repair opportunities for physically
  docked bay drones use persisted ship-proper progress and the existing
  scrap, degradation and failure calibration. Mid-interval ordinary condition
  changes are coordinated on the internal ordinary path in B2D3A; the
  productive ordinary path uses that coordination after B2E; the physical path
  retains its documented maintenance limit. Owner:
  [passive drone repair](../systems/drone-passive-repair.md).
- **Implemented in TEMP-01B1B:** emergency jobs accumulate persistent hazard
  during effective execution; physical travel cuts at a forecast failure.
  Ordinary outcomes now resolve at B2E causal frontiers. Owner:
  [emergency job risk](../systems/emergency-job-risk.md).
- **Approved temporal invariant; partially implemented:** internal physical
  processes of the ship use proper time. External processes use their
  physically appropriate time base. Biological time derives from proper time
  and is modulated by physiological state. Ship clocks, electrical charging,
  and the documented physical wear paths already use proper time; biological
  clock integration derives from it. **TEMP-01** will audit and progressively
  correct the remaining subsystems, without treating their current timing as
  already compliant. Owners: [electrical time](../systems/electrical-proper-time.md),
  [wear](../systems/wear-proper-time.md), the [approved temporal-domain
  policy](../systems/temporal-domain-policy.md), the [ordinary causal design](../systems/ordinary-causal-advance.md),
  and [current status](current-status.md).
- **Implemented/required:** a new journey pays its ordinary fare once;
  interruption and recovery after physical movement retain that payment without
  a new debit or refund. D2B2-D3 refunds an unstarted nominal departure exactly
  once when propulsion is lost before acceleration. Arrival
  requires a real physical stop at the destination. Owners:
  [engines and antimatter](../systems/engines-antimatter.md) and
  [navigation physics](../systems/nav-physics.md).
- **Implemented/required:** operations affecting navigation, jobs and world
  preserve transaction order and current-version save/load fidelity. Migration
  of old saves is separate scope. Owners: [navigation physics](../systems/nav-physics.md)
  and [structural recovery](../systems/structural-recovery.md).
- **Approved knowledge boundary:** distinguish physical existence, acquired
  knowledge and operational routes; public output must be grounded in evidence.
  Owners: [navigation and intel](../systems/discovery-navigation-intel.md),
  [information capabilities](../systems/information-capabilities.md),
  [design contract](../design/navigation-recovery-contract.md) and
  [`C-DATA-004`](../canon/universo.md).

The [current status](current-status.md) lists open phases and playtest issues.
An issue or proposal there does not alter implemented contracts. Detailed
thresholds, equations, economics and persistence schemas stay with the owners
above; do not reproduce them wholesale in prompts or this index.
