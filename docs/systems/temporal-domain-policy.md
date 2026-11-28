# Temporal domain decisions (TEMP-01B0)

Spanish counterpart: [temporal-domain-policy.es.md](temporal-domain-policy.es.md).
These are **approved design rules, not a claim of implementation**. The
[audit](temporal-bases-audit.md) records current deviations, and the
[ordinary causal design](ordinary-causal-advance.md) proposes the prerequisite
job integration. Galactic time `G` is a chosen coordinate frame; ship proper
time `P` and biological ageing `B` are distinct quantities. An event's G
timestamp records history and does not set the duration domain of its cause.

1. **Drone location.** Drones aboard or comoving with the ship use ship P.
   Drones at stationary nodes use the node's local time, coincident with G in
   the current model. An independently relativistic actor would need its own
   clock in a future model. The job-domain matrix in the audit is a proposal;
   ambiguous work is not migrated by this decision alone.
2. **Life support and physiology.** Life-support grace and onboard
   environmental processes use P. Physiological harm depends on exposure and
   character state. Biological ageing is a separate quantity, derived from P
   and physiological state; it must not silently replace an equipment timer.
3. **Passive drone repair.** Bay repairs require timed opportunities in P and
   persisted progress. The number of integrator calls must not determine
   repairs, scrap debit or RNG draws. Opportunity cadence and numerical
   calibration still require a proposal and approval.
4. **Stationary external frame.** Stationary nodes and sources share their
   local time with G in this approximation. Gravitational relativity and
   orbital motion are outside this work.
5. **Radio reception.** Reception is determined by intersections of
   propagation windows with the ship trajectory and receiver operating
   conditions, including hibernation. Simulation chunk size must not decide
   acquisition. The current tick-based retry logic does not yet meet this
   full rule; implementation is separate.
6. **Remote nodes.** Deferred remote-node evolution must agree with elapsed
   time and must not depend arbitrarily on player visits or queries.
7. **Narrative.** Narrative events use the domain of their underlying
   phenomenon, or an event counter where that is their nature; a single
   universal narrative clock is not prescribed.
8. **Hibernation duration.** Galactic, ship proper and biological hibernation
   durations are distinct. `--galactic`, `--ship`, `--biological` and
   `until_arrival` are illustrative syntax, not a finalized command design.
   Keep the existing unqualified command behavior for now. Final syntax and
   biological wake scheduling need later design and approval.

None of these decisions authorizes TEMP-01C/D/E/F or changes the present
simulation. Current-version save fidelity remains required when a later
phase introduces persistent progress or clocks.
