# Permanent work rules for Retorno agents

Spanish counterpart: [working-rules.es.md](working-rules.es.md). This expands
[AGENTS.md](../../AGENTS.md). Current issues belong to
[current-status.md](current-status.md).

## Scope and repository

- Work in small, bounded interventions. Define behavior, affected surfaces,
  acceptance criteria and exclusions before expanding a task.
- Inspect the working tree first. Preserve unrelated changes, untracked
  material, player profiles and original evidence saves. Use private copies.
- Do not commit, push or merge without authorization. Do not reset another
  person's work. Stop and report evidence and impact if a problem exceeds the
  authorized scope.
- Reuse existing infrastructure, unify duplicated logic and avoid parallel
  infrastructure. Ask for authorization before implementing changes with
  significant architectural risks. Use
  this checkout's `/home/jon/prog/retorno_case/retorno_venv/bin/python` for
  every Python command, never system `python` or plain `pytest`.

## Evidence and interruption recovery

- Run focused tests during development; use the general suite at significant
  integration milestones or when explicitly requested.
- Record exact commands, results, failures, measurements and code state in
  resumable intermediate notes. Never claim an interrupted test passed.
- Reuse completed validation while the code it covers is unchanged. Repeat
  only for a concrete remaining risk or required gate. Keep reference data for
  performance comparisons.
- Verify affected paths and links. Every new or modified document must have
  EN/ES versions with semantic parity, checked before handoff.

## Design principles: coherence and simplicity of the simulation

Retorno is a science fiction video game, not a scientific simulator. The simulation serves the gameplay experience, immersion, exploration and the player's ability to make meaningful decisions.

A traditional role-playing game can offer a remarkably coherent universe through very simple rules. It does not need to calculate exhaustively every physical process within it. Its rules need to be sufficiently consistent, decisions need to have intelligible consequences, and the world must not behave arbitrarily or contradictorily.

The coherence of the simulated universe must not be confused with the exhaustiveness or mathematical exactness of its simulation.

**Design and implementation criteria**

- Simulate in detail what enriches the game, and abstract details that add nothing for the player.
- Prefer the simplest model that preserves relevant gameplay consequences and the coherence of the universe.
- Allow approximations, discretizations, probabilistic models, heuristics and simplified resolutions when they represent a phenomenon adequately.
- Match numerical and temporal precision to the actual needs of the game mechanics.
- Weigh the development, maintenance, validation and execution cost of each solution against its contribution to the game.
- Before expanding the simulation architecture to solve a complex technical problem, consider whether a legitimate simplification of the rules can resolve it.

### Numerical sufficiency and playable robustness

Require only the numerical precision needed to preserve mechanical coherence and meaningful consequences for the player. Greater precision being available does not make it a required guarantee. Distinguish storage, calculation, presentation and validation precision: retaining available floating-point precision internally does not require independent calculations to agree to the last decimal place.

Bounded, negligible discrepancies with no meaningful gameplay consequences may be tolerated, reconciled or absorbed by consistent rules. For example, 78% versus 78.01% battery charge may be negligible if it causes no relevant later consequence; this is illustrative, not a universal tolerance or a battery contract. Judge each tolerance, approximation and resolution by its units, scale and gameplay consequences. A small relative difference may matter over decades of elapsed time but be irrelevant for a normalized charge or integrity value. Do not impose one tolerance across all quantities.

Check for accumulated error, material creation or loss of resources, exploits, operational transitions and thresholds, survival and system availability, differences between time scales, causal dependencies, and sensitivity to tick frequency or partitioning. Avoid indiscriminate rounding that erases small consumption, creates bias or makes results depend on update frequency.

Preserve causal coherence without demanding exhaustive mathematical exactness. Reserve technical blockers for inconsistencies that cannot be resolved safely, rather than negligible numerical discrepancies. For recoverable discrepancies, first consider justified tolerances, reconciliation, reevaluation or unambiguous threshold rules; do not use them to conceal material inconsistencies. Favor robustness, simplicity, maintainability, performance and continuity of play over mathematical exactness without gameplay relevance. Justify and seek approval for any solution that changes an approved simulation contract.

**Evaluating complexity**

Before proposing a major architectural change, answer these questions:

1. What problem would the player actually experience if we did not make this change?
2. Can we resolve it with a simpler rule or abstraction?
3. Does the gameplay improvement justify the technical cost of the solution?

The way a good game master would resolve a phenomenon can serve as a reference: what information must be retained, which consequences must be represented, and which details can be ignored without harming the world's coherence.

**Limits of simplification**

Simplifications must not introduce relevant contradictions, arbitrary behavior, opportunities for exploitation, unjustified resource losses or significant inconsistencies between different modes of time advancement.

They must preserve persistence, the coherence of the universe, the limits of player knowledge and the relevant consequences of player decisions.

When a simplification changes a previously approved simulation contract, it must be justified, documented and submitted for approval by the person responsible for the design.

Implementation complexity is not a virtue in itself. Success is measured by the quality of the resulting video game.

Retorno should aspire to be a deep video game, not necessarily a game that is complicated to program.

## Game and presentation

- Preserve physical and causal continuity, finite resources and fuel receipts,
  deterministic order, atomic rollback and correct save/load for the **current
  version**. Old-save migration is a separate task unless explicitly scoped.
- Update the owning technical document for observable behavior changes; also
  review manuals, help, tests and both languages. Distinguish implemented
  behavior, approved design and technical proposals. The index is
  [system-contracts.md](system-contracts.md).
- All player-facing text and diegetic manuals require EN/ES through existing
  localization. Keep identifiers stable; comments need no artificial
  translation. Follow the [manual style guide](../manuals_style_guide.md).
- Apply [`C-DATA-004`](../canon/universo.md) and the
  [coherence guide](../canon/guia_coherencia.md): separate physical truth, ship
  knowledge and scheduler state. Hidden nodes, lore and recovery ledgers are
  not player knowledge. Check CLI, Textual, events, sounds, completion and
  errors for leaks; test nondisclosure and retention of acquired information.
  Where applicable, hold player observations constant, vary hidden internal
  data and verify that public output does not change.
- Put omniscient diagnostics behind explicit `debug_enabled` commands.
  Ordinary `status` and `diag` stay public even in debug. Diagnostic queries
  must not mutate state, consume RNG, generate sites or import intel.
  Keep normal ship-state feedback diegetic; reserve internal progress and
  implementation details for debug. Controls and save/load need no fictional
  pretext.
