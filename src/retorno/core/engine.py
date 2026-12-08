from __future__ import annotations

import heapq
import hashlib
import pickle
import random
from copy import deepcopy
from dataclasses import fields, replace
from typing import Callable, Iterable
import difflib
import math
from dataclasses import dataclass, field

from retorno.core.temporal import SPEED_OF_LIGHT_KM_S, biological_time_interval, proper_time_interval
from retorno.core.nav_boundaries import (TemporalLimit, ordinary_wear_rate,
                                         acceleration_available, braking_available)
from retorno.core.nav_coordinator import (BoundarySelection, TemporalResolutionError,
                                         select_next_boundary,
                                         select_duration_boundary)
from retorno.core.nav_electricity import (battery_energy_after, power_quality_components,
                                         capture_power_snapshot, power_limits, integrate_quality,
                                         energy_at, quality_at, battery_rate_kwh_per_proper_s,
                                         resolve_electrical_limit,
                                         invalidation_reasons)
from retorno.core.drone_charging import decide_drone_charging
from retorno.core.nav_physics import (MotionSegment, MotionState, TravelPlan, accelerate_to, append_segment,
                                      brake_to_stop, braking_profile, coast_for, light_years_to_metres,
                                      plan_travel, proper_time_in_segment,
                                      proper_time_between_segment, sample_segment)
from retorno.core.nav_state import (PhysicalTransitState, PropulsionAuthorization,
                                    NominalTravelState, NominalBrakingSubstitution,
                                    InertialContinuation, RecoveryExecution,
                                    RecoveryInterruption, RecoveryCoastInterruption)
from retorno.core.nav_recovery import RecoveryPlan, plan_inertial_recovery
from retorno.core.nav_radiation import (RadiationProfile, hull_decay_rate, internal_radiation_rate,
                                        integrate_segment_radiation, integrated_system_wear,
                                        first_integrated_wear_at,
                                        radiation_limits, resolve_radiation_limit)

from retorno.core.actions import (
    Action,
    AuthRecover,
    Boot,
    Diag,
    EngineSpeed,
    Dock,
    Undock,
    DroneDeploy,
    DroneMove,
    DroneReboot,
    DroneRecall,
    DroneSurvey,
    DroneUninstall,
    Hibernate,
    CargoAudit,
    Install,
    PowerPlan,
    PowerShed,
    Scan,
    SystemOn,
    Repair,
    SelfTestRepair,
    Salvage,
    SalvageData,
    SalvageDrone,
    RouteSolve,
    SalvageModule,
    SalvageScrap,
    Status,
    Travel,
    TravelAbort,
    JobCancel,
    RepairAutoMoveDecision,
)
from retorno.core.gamestate import GameState
from retorno.core.lore import (
    LoreContext,
    build_lore_context,
    close_window_on_orbit_entry,
    collect_node_salvage_data_files,
    maybe_deliver_lore,
    mount_projection_breakdown,
    project_mountable_data_paths,
    recompute_node_completion,
    run_lore_scheduler_tick,
    survey_recoverable_data_count,
    survey_reports_data_signatures,
)
from retorno.core.deadnodes import evaluate_dead_nodes
from retorno.core.exploration_recovery import ensure_exploration_recovery
from retorno.core.communications import (
    capture_radio_opportunity, radio_block_reason, radio_link_metrics,
    retry_radio_opportunities,
)
from retorno.core.power_policy import (
    is_action_allowed_in_critical_state,
    is_critical_power_state,
    is_critical_system_id,
)
from retorno.model.drones import DroneEffectiveProfile, DroneLocation, DroneState, DroneStatus, compute_drone_effective_profile
from retorno.model.events import AlertState, Event, EventManagerState, EventType, Severity, SourceRef
from retorno.model.jobs import (
    Job,
    JobManagerState,
    JobStatus,
    JobType,
    RiskProfile,
    TargetRef,
    allocate_job_ids,
    find_job_key,
    finalize_job,
    job_id_numeric_suffix,
)
from retorno.model.ship_layout import canonical_ship_sector_id, drone_bay_sector_id_for_ship
from retorno.model.world import (
    SECTOR_SIZE_LY,
    SCAN_OBSERVATION_LIMIT,
    ScanObservation,
    ScanOutcome,
    SpaceNode,
    add_known_link,
    distance_between_nodes_ly,
    information_capabilities,
    is_hop_within_cap,
    reachable_from,
    record_intel,
    sector_id_for_pos,
)
from retorno.runtime.data_loader import load_locations, load_modules
from retorno.model.os import AccessLevel, FSNode, FSNodeType, normalize_path, mount_files
from retorno.model.systems import Dependency, ShipSystem, SystemState
from retorno.config.balance import Balance
from retorno.worldgen.generator import ensure_sector_generated, universe_rules_transaction


_INSTANT_STRICT_HEALTH_MAX_LEAD_G_S = 1e-9


@dataclass(slots=True)
class _JobActivationContext:
    running_owners: set[str] = field(default_factory=set)
    route_solve_running: bool = False


@dataclass(slots=True)
class _JobInterval:
    """One-use scheduler slice; its work list is frozen at activation."""

    state_id: int
    job_keys: tuple[str, ...]
    causal: bool
    eta_before: dict[str, float] = field(default_factory=dict)
    hazard_before: dict[str, float] = field(default_factory=dict)
    dt_s: float | None = None
    resolved: bool = False


@dataclass(frozen=True, slots=True)
class _PassiveRepairContext:
    rate_mult: float
    scrap_cost: int
    fail_p: float
    fail_hit: float
    scrap: int
    candidates: tuple[tuple[str, float, float], ...]


@dataclass(frozen=True, slots=True)
class _OrdinaryCausalLeg:
    """One candidate leg; the caller owns isolation, commit and outer opportunities."""

    selection: BoundarySelection
    events: tuple[Event, ...]
    opportunities: _OrdinaryOpportunityState | None = None
    closes_arithmetic_tail: bool = False


@dataclass(frozen=True, slots=True)
class _OrdinaryOpportunityState:
    """Outer-call bookkeeping; only a committed leg may replace this value."""

    last_lore_deadline: float | None = None
    last_radio_probe: tuple | None = None


class _CandidateRecentEvents(list):
    """Capture every internal append, including records evicted from recent."""

    def __init__(self, values):
        super().__init__(values)
        self.recorded: list[Event] = []

    def append(self, event):
        self.recorded.append(event)
        super().append(event)


@dataclass(frozen=True, slots=True)
class OrdinaryCausalAdvanceResult:
    """Committed portion of an ordinary request, in local G seconds."""

    requested_s: float
    advanced_s: float
    remaining_s: float
    events: tuple[Event, ...]
    blocked_reason: str | None = None
    interrupted: bool = False
    terminal: bool = False


class OrdinaryCausalBlocked(RuntimeError):
    """A candidate needs a causal transition outside the B2B unit's contract."""


class OrdinaryAdvanceStopped(RuntimeError):
    """Public tick stopped after its confirmed ordinary portion."""

    def __init__(self, result: OrdinaryCausalAdvanceResult) -> None:
        super().__init__("Ordinary time advance stopped at a causal boundary")
        self.result = result


class Engine:
    _MAX_RECENT_EVENTS = 50
    _EXPECTED_PHYSICAL_LIMIT_REASONS = frozenset({
        "physical tick exceeds the nominal journey endpoint",
        "physical transition after engine wear is not yet supported",
        "nominal physical next phase lacks propulsion capacity",
        "Physical nominal travel cannot continue after 35% integrity",
        "Physical braking cannot continue after 15% integrity",
        "Physical propulsion capacity is unavailable",
        "physical safety braking capacity is unavailable",
        "Physical segment with active jobs needs causal scheduler cuts",
        "Physical segment with drones needs causal drone cuts",
        "Physical segment with radio reception needs spatial cuts",
        "Physical segment with a scheduled narrative evaluation needs a causal cut",
        "Physical segment with recovery plans needs spatial cuts",
        "Physical segment with critical survival transitions needs causal cuts",
        "Physical segment crosses an unresolved power-bus alert time",
        "Physical segment electrical regime is not yet supported",
        "Physical tick extends beyond the 35% or 15% causal boundary",
        "Physical segment interval has an unresolved causal boundary",
        "Engine wear coincides with an unresolved causal boundary",
        "Physical segment reaches the hull floor",
        "Physical segment reaches a system health floor",
        "Physical segment electrical forecast changed during execution",
        "Physical segment crossed a system state boundary",
        "Physical segment produced an unresolved health event",
        "Physical segment has an unresolved forecast",
        "Physical causal forecast cannot advance the clock",
        "recovery tick exceeds its physical horizon",
        "recovery braking capacity is no longer operational",
        "recovery braking capacity is no longer available",
        "recovery braking point is no longer operational",
    })
    # The existing productive nominal API uses this default; balancing belongs to D2B.
    NOMINAL_PROPER_ACCELERATION_M_S2 = 1.0

    def tick(self, state: GameState, dt: float) -> list[Event]:
        # A malformed persisted fixed-speed transit is an invalid input, not a
        # recoverable causal frontier. Reject it before staging or mutation.
        if state.ship.in_transit and state.ship.physical_transit is None:
            proper_time_interval(0.0, state.ship.transit_speed_ly_per_year)
        if state.ship.physical_transit is not None:
            if dt == 0:
                return []
            # The whole physical interval and its zero-time operational landing
            # share one transaction. A failed world update cannot publish motion.
            # Pickle round-trip fully isolates the transaction, including
            # mutable universe records, at lower cost than Python deepcopy
            # for the large slotted playtest state. Save/load already relies
            # on this exact in-memory schema.
            with universe_rules_transaction():
                staged = pickle.loads(pickle.dumps(state, protocol=pickle.HIGHEST_PROTOCOL))
                core_os = staged.ship.systems.get("core_os")
                if staged.os.terminal_lock or (core_os and core_os.state == SystemState.OFFLINE):
                    events = self._apply_critical_system_consequences(
                        staged, 0.0, report_grace_start=False)
                    staged.clock.last_dt = 0.0
                    self._commit_physical_state(state, staged)
                    return events
                physical = staged.ship.physical_transit
                loss_events = self._braking_power_loss_at_entry(staged) if (
                    (physical.intent == "brake" or
                     physical.intent == "accelerate" and physical.nominal_plan is not None)
                    and physical.pending_transition is None
                    and physical.inertial_continuation is None
                    and physical.recovery_execution is None) else []
                core_os = staged.ship.systems.get("core_os")
                if staged.os.terminal_lock or (core_os and core_os.state == SystemState.OFFLINE):
                    loss_events.extend(self._apply_critical_system_consequences(
                        staged, 0.0, report_grace_start=False))
                    staged.clock.last_dt = 0.0
                    self._commit_physical_state(state, staged)
                    return loss_events
                physical = staged.ship.physical_transit
                if loss_events and physical is None:
                    result = self._advance_ordinary_causal_interval(staged, dt)
                    events = loss_events + list(result.events)
                    if ((result.terminal and result.remaining_s > 0)
                            or (not result.terminal and result.blocked_reason is not None)):
                        raise OrdinaryAdvanceStopped(result)
                elif loss_events:
                    events = loss_events + self._tick_inertial(staged, dt)
                elif physical.pending_transition == "safety_brake":
                    events = self._tick_safety_braking(staged, dt)
                elif (physical.pending_transition == "inertia"
                      or physical.inertial_continuation is not None):
                    events = self._tick_inertial(staged, dt)
                elif physical.recovery_execution is not None:
                    events = self._tick_recovery(staged, dt)
                elif (physical.nominal_plan is not None
                      and physical.nominal_braking_substitution is None):
                    events = self._tick_nominal_physical_travel(staged, dt, _staged=True)
                else:
                    events = self._tick_physical_segment(staged, dt, _staged=True)
                if dt > 0 and not staged.os.terminal_lock:
                    events.extend(self._finish_physical_transit(staged))
                self._commit_physical_state(state, staged)
                return events
        result = self._advance_ordinary_causal_interval(state, dt)
        state.clock.last_dt = result.advanced_s
        if ((result.terminal and result.remaining_s > 0)
                or (not result.terminal and result.blocked_reason is not None)):
            raise OrdinaryAdvanceStopped(result)
        return list(result.events)

    @staticmethod
    def _physical_propulsion_available(state: GameState, intent: str) -> bool:
        """Check separate engine capabilities and the current power path."""
        ship = state.ship
        if intent == "coast":
            return True
        engine = ship.systems.get("engines")
        if engine is None or engine.forced_offline or engine.state == SystemState.OFFLINE:
            return False
        for key in ("power_core", "energy_distribution"):
            system = ship.systems.get(key)
            if system is None or system.forced_offline or system.state == SystemState.OFFLINE:
                return False
        return (acceleration_available(ship) if intent == "accelerate"
                else braking_available(ship))

    def _braking_power_loss_at_entry(self, state: GameState) -> list[Event]:
        """Resolve effective propulsion loss before a paid maneuver moves."""
        physical = state.ship.physical_transit
        assert physical is not None
        life_support = state.ship.systems.get("life_support")
        if (life_support is not None and life_support.state == SystemState.OFFLINE
                and state.ship.life_support_offline_s
                >= Balance.LIFE_SUPPORT_CRITICAL_GRACE_S):
            # Zero-time work may still restore support before terminal
            # settlement; it precedes any new propulsion decision.
            return []
        intent = physical.intent
        available = self._physical_propulsion_available(state, intent)
        if available:
            snapshot = capture_power_snapshot(
                state, self._compute_p_gen(state), self._compute_load_kw(state))
            if not any(limit.time_s == 0 for limit in power_limits(snapshot)):
                return []
        probe = pickle.loads(pickle.dumps(state, protocol=pickle.HIGHEST_PROTOCOL))
        electrical = []
        if available:
            probe.ship.power.p_gen_kw = self._compute_p_gen(probe)
            electrical = self._integrate_power_interval(probe, 0.0)
        core_os = probe.ship.systems.get("core_os")
        if core_os and core_os.state == SystemState.OFFLINE:
            for item in electrical:
                self._record_event(probe.events, item)
            self._apply_critical_system_consequences(
                probe, 0.0, report_grace_start=False)
            self._commit_physical_state(state, probe)
            return electrical
        if self._physical_propulsion_available(probe, intent):
            return []
        physical = probe.ship.physical_transit
        assert physical is not None
        if physical.motion.beta <= 0:
            if self._unstarted_nominal_departure(probe):
                if not available:
                    probe.ship.power.p_gen_kw = self._compute_p_gen(probe)
                    electrical = self._integrate_power_interval(probe, 0.0)
                event = self._cancel_unstarted_nominal_departure(
                    probe, cause="electrical" if available else "operational")
                for item in (*electrical, event):
                    self._record_event(probe.events, item)
                self._commit_physical_state(state, probe)
                return [*electrical, event]
            raise RuntimeError("maneuver propulsion unavailable with no residual physical motion")
        if (intent == "accelerate"
                and self._physical_propulsion_available(probe, "brake")
                and probe.ship.physical_transit.nominal_plan is not None):
            nominal = probe.ship.physical_transit.nominal_plan
            probe.ship.physical_transit = replace(
                probe.ship.physical_transit, pending_transition="safety_brake",
                replan_required=True, nominal_plan=replace(nominal, invalidated=True))
            for item in electrical:
                self._record_event(probe.events, item)
            self._commit_physical_state(state, probe)
            return electrical
        if available and not any(e.data.get("cause") == "load_shed" for e in electrical):
            return []
        physical = probe.ship.physical_transit
        assert physical is not None
        if physical.recovery_execution is not None:
            for item in electrical:
                self._record_event(probe.events, item)
            events = self._interrupt_recovery(
                probe, "electrical" if available else "operational")
            self._commit_physical_state(state, probe)
            return [*electrical, *events]
        nominal = physical.nominal_plan
        probe.ship.physical_transit = replace(
            physical, pending_transition="inertia", replan_required=True,
            nominal_plan=replace(nominal, invalidated=True) if nominal is not None else None,
        )
        phase = "safety_brake" if physical.safety_braking else intent
        event = self._make_event(
            probe, EventType.PROPULSION_LOST, Severity.CRITICAL,
            SourceRef(kind="ship", id=probe.ship.ship_id),
            ("Propulsion lost during acceleration; continuing by inertia; arrival plan invalidated"
             if intent == "accelerate" else
             "Braking propulsion lost; continuing by inertia; arrival plan invalidated"),
            data={"cause": "electrical" if available else "operational",
                  "destination_id": physical.original_destination_id,
                  "phase": phase},
        )
        for item in (*electrical, event):
            self._record_event(probe.events, item)
        self._commit_physical_state(state, probe)
        return [*electrical, event]

    @staticmethod
    def _unstarted_nominal_departure(state: GameState) -> bool:
        physical = state.ship.physical_transit
        if physical is None or physical.nominal_plan is None:
            return False
        nominal = physical.nominal_plan
        start = physical.active_segment.start
        return (physical.intent == "accelerate" and nominal.phase_index == 0
                and not nominal.invalidated and not nominal.completed
                and physical.pending_transition is None
                and physical.elapsed_galactic_s == 0
                and physical.motion == start and start.beta == 0
                and start.distance_m == 0 and start.galactic_s == state.clock.t
                and start.proper_s == state.clock.ship_elapsed_s
                and state.ship.transit_from == nominal.origin_id
                and state.world.current_node_id == nominal.origin_id)

    def _cancel_unstarted_nominal_departure(self, state: GameState, *, cause: str) -> Event:
        """Refund one prepaid journey that has made no powered movement."""
        assert self._unstarted_nominal_departure(state)
        physical = state.ship.physical_transit
        assert physical is not None and physical.nominal_plan is not None
        nominal = physical.nominal_plan
        state.ship.antimatter_capsules += nominal.capsules_paid
        self._clear_physical_transit_metadata(state.ship)
        return self._make_event(
            state, EventType.PROPULSION_LOST, Severity.CRITICAL,
            SourceRef(kind="ship", id=state.ship.ship_id),
            "Departure cancelled before acceleration; prepaid fuel refunded",
            data={"cause": cause, "phase": "departure_cancelled",
                  "from": nominal.origin_id, "destination_id": nominal.destination_id,
                  "fuel_refunded": nominal.capsules_paid},
        )

    def _paid_brake_unavailable(self, state: GameState, *, phase: str,
                                electrical: list[Event]) -> Event:
        """Invalidate a nominal journey at a real coast or safety-brake cut."""
        physical = state.ship.physical_transit
        assert physical is not None and physical.nominal_plan is not None
        state.ship.physical_transit = replace(
            physical, pending_transition="inertia", replan_required=True,
            nominal_plan=replace(physical.nominal_plan, invalidated=True))
        electrical_loss = any(
            item.data.get("cause") == "load_shed"
            and item.source.id in {"engines", "power_core", "energy_distribution"}
            for item in electrical)
        electrical_loss = electrical_loss or any(
            state.ship.systems[key].auto_offline_reason == "load_shed"
            for key in ("engines", "power_core", "energy_distribution")
            if key in state.ship.systems)
        event = self._make_event(
            state, EventType.PROPULSION_LOST, Severity.CRITICAL,
            SourceRef(kind="ship", id=state.ship.ship_id),
            "Required braking unavailable; continuing by inertia; arrival plan invalidated",
            data={"cause": "electrical" if electrical_loss else "operational",
                  "destination_id": physical.original_destination_id, "phase": phase},
        )
        self._record_event(state.events, event)
        return event

    def _recovery_braking_capable(self, state: GameState,
                                 recovery: RecoveryExecution) -> bool:
        """Historical brake magnitude is the provisional verified thrust cap."""
        maximum = recovery.inertial_history.braking_ceiling_m_s2
        requested = abs(recovery.segments[-1].proper_acceleration_m_s2)
        return requested <= maximum and self._physical_propulsion_available(state, "brake")

    def _recovery_wear_at_threshold(self, state: GameState) -> bool:
        """The inclusive 15% brake cannot move into positive immediate wear."""
        engine = state.ship.systems["engines"]
        if engine.health > Balance.ENGINE_EMERGENCY_BRAKE_MIN_HEALTH:
            return False
        snapshot = capture_power_snapshot(
            state, self._compute_p_gen(state), self._compute_load_kw(state))
        return ordinary_wear_rate(
            engine, snapshot.sampled_quality,
            snapshot.brownout and snapshot.brownout_sustained_s
            >= Balance.BROWNOUT_SUSTAINED_AFTER_S,
            internal_radiation_rate(state.ship.radiation_env_rad_per_s,
                                    state.ship.hull_integrity),
            in_transit=True, op_mode=state.ship.op_mode,
            god_active=state.os.god_active) > 0

    def prepare_physical_segment(
        self, state: GameState, segment: MotionSegment, destination_id: str,
        intent: str, *, pricing_speed: float | None = None,
    ) -> PhysicalTransitState:
        """Internal-only, atomic preparation; debit one existing journey tariff per powered leg.

        The receipt covers exactly this immutable segment and destination. A
        continuation, including a second powered leg, needs a fresh preparation.
        Public travel does not call this method in 01B3H-A.
        """
        if intent not in {"accelerate", "brake", "coast"}:
            raise ValueError("unknown physical navigation intent")
        if segment.duration_galactic_s <= 0:
            raise ValueError("physical segment must have positive duration")
        if ((intent == "accelerate" and segment.proper_acceleration_m_s2 <= 0)
                or (intent == "brake" and segment.proper_acceleration_m_s2 >= 0)
                or (intent == "coast" and segment.proper_acceleration_m_s2 != 0)):
            raise ValueError("physical intent disagrees with segment acceleration")
        ship = state.ship
        if ship.in_transit or ship.docked_node_id is not None:
            raise RuntimeError("physical preparation requires undocked nonlegacy transit")
        previous = ship.physical_transit
        origin_id = ship.transit_from or ship.current_node_id
        if previous is None:
            if (segment.start.galactic_s != state.clock.t
                    or segment.start.proper_s != state.clock.ship_elapsed_s
                    or segment.start.distance_m != 0):
                raise ValueError("initial physical segment must start at current clocks and origin")
        else:
            if previous.nominal_braking_substitution is not None:
                raise RuntimeError("safety braking cannot prepare another physical maneuver")
            if previous.inertial_continuation is not None:
                raise RuntimeError("inertial motion cannot prepare another physical maneuver")
            if previous.recovery_execution is not None:
                raise RuntimeError("recovery cannot prepare another physical maneuver")
            if (previous.elapsed_galactic_s != previous.active_segment.duration_galactic_s
                    or previous.motion != segment.start):
                raise RuntimeError("physical continuation must start at the previous endpoint")
            if destination_id != previous.original_destination_id:
                raise RuntimeError("physical continuation must retain the original destination")
            if previous.braking_started and intent == "accelerate":
                raise RuntimeError("physical braking cannot resume acceleration")
        if (state.clock.t != segment.start.galactic_s
                or state.clock.ship_elapsed_s != segment.start.proper_s):
            raise ValueError("physical preparation requires aligned clocks")
        distance_ly = distance_between_nodes_ly(state.world, origin_id, destination_id)
        if distance_ly is None or distance_ly <= 0:
            raise RuntimeError("physical preparation requires known endpoint geometry")
        if not self._physical_propulsion_available(state, intent):
            raise RuntimeError("physical propulsion is unavailable")
        if (intent == "accelerate"
                and ship.systems["engines"].health <= Balance.SYSTEM_HEALTH_CRITICAL):
            raise RuntimeError("physical acceleration requires the unresolved 35% safety transition")
        if intent == "accelerate" and segment.end_beta > ship.maximum_cruise_speed():
            raise RuntimeError("physical acceleration exceeds current engine speed capability")
        receipt = None
        price = 0.0
        if intent != "coast":
            if (pricing_speed not in Balance.ENGINE_SPEED_FUEL_MULTIPLIERS
                    or pricing_speed < max(segment.start.beta, segment.end_beta)):
                raise ValueError("pricing speed must be a supported ceiling for this maneuver")
            price = self.engine_fuel_cost(state, distance_ly, pricing_speed)
            if (not math.isfinite(price) or price <= 0
                    or not math.isfinite(ship.antimatter_capsules)
                    or ship.antimatter_capsules < price):
                raise RuntimeError("physical propulsion requires available prepaid antimatter")
            receipt = PropulsionAuthorization(segment, destination_id, pricing_speed, price)
        elif pricing_speed is not None:
            raise ValueError("coast does not need a propulsion tariff")
        physical = PhysicalTransitState(
            segment, 0.0, destination_id, intent,
            safety_braking=previous.safety_braking if previous else False,
            braking_started=(intent == "brake" or bool(previous and previous.braking_started)),
            replan_required=False, propulsion_authorization=receipt,
        )
        staged = deepcopy(state)
        staged.ship.antimatter_capsules -= price
        staged.ship.transit_from = origin_id
        staged.ship.physical_transit = physical
        self._commit_physical_state(state, staged)
        assert state.ship.physical_transit is not None
        return state.ship.physical_transit

    def prepare_inertial_recovery(
        self, state: GameState, plan: RecoveryPlan | None = None, *,
        proper_deceleration_m_s2: float | None = None,
    ) -> PhysicalTransitState:
        """Install a forward recovery using the original journey's paid authority."""
        physical = state.ship.physical_transit
        if physical is None or physical.inertial_continuation is None:
            raise RuntimeError("recovery requires an interrupted physical brake")
        plan = (plan_inertial_recovery(
            state, proper_deceleration_m_s2=proper_deceleration_m_s2)
            if plan is None else plan)
        if not plan.is_current(state, proper_deceleration_m_s2=proper_deceleration_m_s2):
            raise RuntimeError("recovery plan is stale or its deceleration is unverifiable")
        if plan != plan_inertial_recovery(
                state, proper_deceleration_m_s2=proper_deceleration_m_s2):
            raise RuntimeError("recovery plan no longer matches its physical source")
        if (plan.decision not in {"coast_then_brake", "brake_now", "emergency_brake"}
                or not plan.physical_braking_available
                or not plan.operational_braking_available
                or not plan.segments or plan.start != physical.motion
                or plan.destination_id != physical.original_destination_id
                or not self._physical_propulsion_available(state, "brake")):
            raise RuntimeError("recovery plan does not authorize propulsion")
        braking = plan.braking_segment
        assert braking is not None
        maximum = physical.inertial_continuation.braking_ceiling_m_s2
        if abs(braking.proper_acceleration_m_s2) > maximum:
            raise RuntimeError("recovery deceleration exceeds verified physical capacity")
        history = physical.inertial_continuation
        previous_receipt = history.propulsion_receipt
        if history.nominal_plan is not None:
            pricing_speed = history.nominal_plan.pricing_speed
            paid = history.nominal_plan.capsules_paid
        elif previous_receipt is not None:
            pricing_speed = previous_receipt.pricing_speed
            paid = previous_receipt.capsules_paid
        elif physical.recovery_coast_interruption is not None:
            prior = physical.recovery_coast_interruption.execution.authorization
            pricing_speed, paid = prior.pricing_speed, prior.capsules_paid
        else:
            raise RuntimeError("recovery lost its original paid journey")
        receipt = PropulsionAuthorization(braking, plan.destination_id, pricing_speed, paid)
        recovery = RecoveryExecution(physical.inertial_continuation, plan.segments, receipt)
        staged = deepcopy(state)
        staged.ship.physical_transit = PhysicalTransitState(
            plan.segments[0], 0.0, plan.destination_id,
            "coast" if len(plan.segments) == 2 else "brake",
            braking_started=True, recovery_execution=recovery,
        )
        self._commit_physical_state(state, staged)
        assert state.ship.physical_transit is not None
        return state.ship.physical_transit

    def _resume_inertial_braking(self, state: GameState) -> list[Event]:
        """Resume the paid journey at the first causally resolved capable state."""
        physical = state.ship.physical_transit
        if physical is None or physical.inertial_continuation is None:
            return []
        if not self._physical_propulsion_available(state, "brake"):
            return []
        if self._recovery_wear_at_threshold(state):
            return []
        plan = plan_inertial_recovery(state)
        if plan.decision not in {"coast_then_brake", "brake_now", "emergency_brake"}:
            return []
        self.prepare_inertial_recovery(state, plan)
        event = self._make_event(
            state, EventType.BRAKING_RECOVERED, Severity.WARN,
            SourceRef(kind="ship", id=state.ship.ship_id),
            "Braking recovered automatically; arrival diagnosis revised",
            data={"decision": plan.decision, "destination_id": plan.destination_id,
                  "predicted_stop_m": plan.predicted_stop.distance_m,
                  "conditional": True,
                  "phase": ("coast" if physical.inertial_continuation.interrupted_segment.proper_acceleration_m_s2 == 0
                            else "accelerate" if physical.inertial_continuation.interrupted_segment.proper_acceleration_m_s2 > 0
                            else "brake")},
        )
        self._record_event(state.events, event)
        return [event]

    def _interrupt_recovery(self, state: GameState, cause: str) -> list[Event]:
        physical = state.ship.physical_transit
        assert physical is not None and physical.recovery_execution is not None
        if physical.motion.beta <= 0:
            return []
        spent = replace(physical.recovery_execution, invalidated=True)
        coast = physical.intent == "coast"
        interruption = (RecoveryCoastInterruption(
            spent, physical.elapsed_galactic_s, physical.motion, cause) if coast else None)
        brake_interruption = (None if coast else RecoveryInterruption(
            spent, physical.elapsed_galactic_s, physical.motion, cause))
        lineage = physical.recovery_lineage
        if lineage is not None:
            lineage = lineage.replace_last(replace(
                lineage.recent[-1],
                outcome="interrupted_coast" if coast else "interrupted_brake",
                cut_motion=physical.motion,
                demonstrated_deceleration_m_s2=(None if coast else abs(
                    spent.segments[-1].proper_acceleration_m_s2))))
        state.ship.physical_transit = replace(
            physical, recovery_execution=spent, replan_required=True,
            pending_transition="inertia", recovery_interruption=brake_interruption,
            recovery_coast_interruption=interruption, recovery_lineage=lineage,
            second_repair_evidence=None)
        event = self._make_event(
            state, EventType.PROPULSION_LOST, Severity.CRITICAL,
            SourceRef(kind="ship", id=state.ship.ship_id),
            "Braking propulsion lost; continuing by inertia; arrival plan invalidated",
            data={"cause": cause, "destination_id": physical.original_destination_id})
        self._record_event(state.events, event)
        return [event]

    def _tick_recovery(self, state: GameState, dt: float) -> list[Event]:
        """Cross the paid coast/brake boundary on one private transaction."""
        if not math.isfinite(dt) or dt < 0:
            raise ValueError("physical tick duration must be finite and nonnegative")
        if dt == 0:
            return []
        physical = state.ship.physical_transit
        assert physical is not None and physical.recovery_execution is not None
        recovery = physical.recovery_execution
        if recovery.completed or recovery.invalidated:
            raise RuntimeError("recovery is completed or invalidated")
        final = recovery.segments[-1]
        requested_end = state.clock.t + dt
        final_time = final.start.galactic_s + final.duration_galactic_s
        if abs(requested_end - final_time) <= 16 * math.ulp(max(1.0, final_time)):
            requested_end = final_time
        if (not math.isfinite(requested_end) or requested_end == state.clock.t
                or requested_end > final_time):
            raise RuntimeError("recovery tick exceeds its physical horizon")
        staged = deepcopy(state)
        _, events = self._begin_physical_job_slice(staged)
        core_os = staged.ship.systems.get("core_os")
        electrical = []
        if not (staged.os.terminal_lock or
                (core_os and core_os.state == SystemState.OFFLINE)):
            staged.ship.power.p_gen_kw = self._compute_p_gen(staged)
            electrical = self._integrate_power_interval(staged, 0.0)
        events.extend(electrical)
        for event in events:
            if not any(event is prior for prior in staged.events.recent):
                self._record_event(staged.events, event)
        core_os = staged.ship.systems.get("core_os")
        if core_os and core_os.state == SystemState.OFFLINE:
            events.extend(self._apply_critical_system_consequences(
                staged, 0.0, report_grace_start=False))
            staged.clock.last_dt = 0.0
            self._commit_physical_state(state, staged)
            return events
        survival = self._settle_physical_survival_instant(staged)
        for event in survival:
            self._record_event(staged.events, event)
        events.extend(survival)
        if staged.os.terminal_lock:
            staged.clock.last_dt = 0.0
            self._commit_physical_state(state, staged)
            return events
        physical = staged.ship.physical_transit
        assert physical is not None and physical.recovery_execution is not None
        recovery = physical.recovery_execution
        if not self._recovery_braking_capable(staged, recovery):
            electrical_loss = any(
                event.data.get("cause") == "load_shed"
                and event.source.id in {"engines", "power_core", "energy_distribution"}
                for event in electrical)
            events.extend(self._interrupt_recovery(
                staged, "electrical" if electrical_loss else "operational"))
            events.extend(self._tick_inertial(staged, dt))
            self._commit_physical_state(state, staged)
            return events
        # A paid wait can begin exactly at the inclusive braking threshold.
        # Positive ordinary wear then makes the first loss a zero-time cut.
        if self._recovery_wear_at_threshold(staged):
            events.extend(self._interrupt_recovery(staged, "engine_integrity_15"))
            events.extend(self._tick_inertial(staged, dt))
            self._commit_physical_state(state, staged)
            return events
        remaining = dt
        while remaining > 0:
            active = staged.ship.physical_transit
            assert active is not None and active.recovery_execution is not None
            if (active.intent == "brake"
                    and not self._recovery_braking_capable(staged, active.recovery_execution)):
                events.extend(self._interrupt_recovery(staged, "operational"))
                events.extend(self._tick_inertial(staged, remaining))
                break
            segment = active.active_segment
            available = segment.duration_galactic_s - active.elapsed_galactic_s
            if available <= 0:
                raise RuntimeError("recovery phase cannot advance")
            phase_end = segment.start.galactic_s + segment.duration_galactic_s
            step = available if requested_end >= phase_end else min(remaining, available)
            events.extend(self._tick_physical_segment(staged, step))
            if staged.os.terminal_lock:
                break
            remaining = max(0.0, remaining - step)
            active = staged.ship.physical_transit
            assert active is not None and active.recovery_execution is not None
            if active.recovery_execution.completed:
                remaining = 0.0
            if active.pending_transition is not None:
                if remaining:
                    events.extend(self._tick_inertial(staged, remaining))
                    remaining = 0.0
                break
            if active.elapsed_galactic_s == segment.duration_galactic_s:
                recovery = active.recovery_execution
                if recovery.phase_index == 0 and len(recovery.segments) == 2:
                    brake = recovery.segments[1]
                    if brake.start != active.motion:
                        raise RuntimeError("recovery braking point is discontinuous")
                    if not self._recovery_braking_capable(staged, recovery):
                        events.extend(self._interrupt_recovery(staged, "operational"))
                        if remaining:
                            events.extend(self._tick_inertial(staged, remaining))
                        break
                    staged.ship.physical_transit = replace(
                        active, active_segment=brake, elapsed_galactic_s=0.0,
                        intent="brake", recovery_execution=replace(recovery, phase_index=1))
        staged.clock.last_dt = staged.clock.t - state.clock.t
        self._commit_physical_state(state, staged)
        return events

    @staticmethod
    def _nominal_distance_tolerance(distance_m: float) -> float:
        """Metre-scale arrival tolerance, widened only by binary resolution."""
        return max(1.0, 64 * math.ulp(max(1.0, distance_m)))

    @staticmethod
    def _clear_physical_transit_metadata(ship) -> None:
        ship.physical_transit = None
        ship.in_transit = False
        ship.docked_node_id = None
        ship.arrival_t = 0.0
        ship.transit_start_t = 0.0
        ship.transit_speed_ly_per_year = 0.0
        ship.transit_from = ""
        ship.transit_to = ""
        if ship.transit_prev_op_mode:
            ship.op_mode = ship.transit_prev_op_mode
            ship.op_mode_source = ship.transit_prev_op_mode_source or "manual"
        ship.transit_prev_op_mode = ""
        ship.transit_prev_op_mode_source = ""

    def _finish_physical_transit(self, state: GameState) -> list[Event]:
        """Turn a completed physical brake into an orbit or an empty waypoint."""
        physical = state.ship.physical_transit
        if physical is None or physical.motion.beta != 0 or physical.intent != "brake":
            return []
        if (physical.elapsed_galactic_s != physical.active_segment.duration_galactic_s
                or physical.pending_transition is not None):
            return []
        if (physical.recovery_execution is not None and not physical.recovery_execution.completed
                or physical.nominal_braking_substitution is not None
                and not physical.nominal_braking_substitution.completed
                or physical.nominal_plan is not None
                and physical.nominal_braking_substitution is None
                and not physical.nominal_plan.completed):
            return []
        world, ship = state.world, state.ship
        origin_id = ship.transit_from or ship.current_node_id
        destination_id = physical.original_destination_id
        origin = world.space.nodes.get(origin_id)
        destination = world.space.nodes.get(destination_id)
        route_ly = distance_between_nodes_ly(world, origin_id, destination_id)
        if origin is None or destination is None or route_ly is None or route_ly <= 0:
            raise RuntimeError("physical stop lost its endpoint geometry")
        route_m = light_years_to_metres(route_ly)
        position = world.current_pos_ly  # Written by the physical integrator.
        arrived = abs(physical.motion.distance_m - route_m) <= self._nominal_distance_tolerance(route_m)
        self._clear_physical_transit_metadata(ship)
        events = self._clear_tmp_node(state)
        if arrived:
            ship.current_node_id = destination_id
            world.current_node_id = destination_id
            world.current_pos_ly = (destination.x_ly, destination.y_ly, destination.z_ly)
            if destination.kind != "transit":
                world.visited_nodes.add(destination_id)
                close_window_on_orbit_entry(state, destination_id)
                if destination_id == "HARBOR_12" and not state.meta.prologue_complete:
                    state.meta.prologue_complete = True
            self._drop_initial_unknown_node(state)
            events.append(self._make_event(
                state, EventType.ARRIVED, Severity.INFO,
                SourceRef(kind="ship", id=ship.ship_id),
                f"Arrived at {destination_id}",
                data={"from": origin_id, "to": destination_id,
                      "distance_ly": route_ly},
            ))
            events.extend(ensure_exploration_recovery(state, "arrival"))
        else:
            # The sequence is persistent and does not consume universe RNG.
            seq = world.next_tmp_seq
            tmp_id = f"NAV_PT_{seq:04X}"
            while tmp_id in world.space.nodes:
                seq += 1
                tmp_id = f"NAV_PT_{seq:04X}"
            world.next_tmp_seq = seq + 1
            node = SpaceNode(
                node_id=tmp_id, name="Nav Point", kind="transit",
                radiation_rad_per_s=max(Balance.PROCEDURAL_RAD_MIN,
                                        ship.radiation_env_rad_per_s),
                x_ly=position[0], y_ly=position[1], z_ly=position[2],
            )
            world.space.nodes[tmp_id] = node
            world.current_node_id = tmp_id
            ship.current_node_id = tmp_id
            world.current_pos_ly = position
            world.active_tmp_node_id = tmp_id
            world.active_tmp_from = origin_id if origin_id in world.space.nodes else None
            world.active_tmp_to = destination_id if destination_id in world.space.nodes else None
            world.active_tmp_progress = None  # Physical stops are not voluntary aborts.
            known = world.known_nodes | set(world.known_intel) | world.known_contacts
            for endpoint in (origin_id, destination_id):
                if endpoint in world.space.nodes and endpoint in known:
                    add_known_link(world, tmp_id, endpoint, bidirectional=True)
            events.append(self._make_event(
                state, EventType.PHYSICAL_STOPPED, Severity.WARN,
                SourceRef(kind="ship", id=ship.ship_id),
                "Physical braking stopped outside the destination",
                data={"from": origin_id, "to": destination_id, "tmp_id": tmp_id,
                      "distance_ly": physical.motion.distance_m / light_years_to_metres(1.0)},
            ))
        for event in events:
            if not any(event is previous for previous in state.events.recent):
                self._record_event(state.events, event)
        return events

    def prepare_nominal_physical_travel(
        self, state: GameState, destination_id: str, *,
        target_beta: float | None = None, proper_acceleration_m_s2: float | None = None,
    ) -> PhysicalTransitState:
        """Prepare a known rest-to-rest route and pay its existing tariff once.

        This internal API never invokes public Travel or changes acquired links.
        It reuses segment preparation on a private copy for the sole debit.
        """
        if proper_acceleration_m_s2 is None:
            proper_acceleration_m_s2 = self.NOMINAL_PROPER_ACCELERATION_M_S2
        ship, world = state.ship, state.world
        origin_id = ship.current_node_id
        if (ship.physical_transit is not None or ship.in_transit
                or ship.docked_node_id is not None):
            raise RuntimeError("nominal physical departure requires an idle undocked ship")
        if (not origin_id or origin_id != world.current_node_id
                or destination_id == origin_id
                or destination_id not in (world.known_nodes | set(world.known_intel))
                or destination_id not in world.known_links.get(origin_id, set())):
            raise RuntimeError("nominal physical departure requires a known linked destination")
        origin = world.space.nodes.get(origin_id)
        destination = world.space.nodes.get(destination_id)
        if origin is None or destination is None:
            raise RuntimeError("nominal physical departure requires endpoint geometry")
        if math.dist(world.current_pos_ly, (origin.x_ly, origin.y_ly, origin.z_ly)) > 1e-12:
            raise RuntimeError("nominal physical departure must begin at the origin position")
        distance_ly = distance_between_nodes_ly(world, origin_id, destination_id)
        if distance_ly is None or distance_ly <= 0 or not is_hop_within_cap(world, origin_id, destination_id):
            raise RuntimeError("nominal physical route is invalid or exceeds the hop cap")
        speed = ship.effective_cruise_speed() if target_beta is None else target_beta
        if (speed not in Balance.ENGINE_SPEED_FUEL_MULTIPLIERS
                or speed > ship.maximum_cruise_speed()):
            raise ValueError("nominal physical target speed is unavailable")
        if not self._physical_propulsion_available(state, "accelerate"):
            raise RuntimeError("nominal physical acceleration capacity is unavailable")
        profile = plan_travel(light_years_to_metres(distance_ly), speed,
                              proper_acceleration_m_s2)
        start = MotionState(state.clock.t, 0.0, 0.0, state.clock.ship_elapsed_s)
        first = accelerate_to(start, profile.peak_beta, proper_acceleration_m_s2)
        segments = (first,)
        endpoint = sample_segment(first, first.duration_galactic_s)
        if profile.has_cruise:
            middle = coast_for(endpoint, profile.cruise_galactic_s)
            segments = append_segment(segments, middle)
            endpoint = sample_segment(middle, middle.duration_galactic_s)
        final = brake_to_stop(endpoint, proper_acceleration_m_s2)
        segments = append_segment(segments, final)
        stop = sample_segment(final, final.duration_galactic_s)
        if (stop.beta != 0 or abs(stop.distance_m - profile.distance_m)
                > self._nominal_distance_tolerance(profile.distance_m)):
            raise RuntimeError("nominal physical segments do not close at the destination")
        staged = deepcopy(state)
        staged.ship.transit_from = origin_id
        paid = self.prepare_physical_segment(
            staged, first, destination_id, "accelerate", pricing_speed=speed)
        assert paid.propulsion_authorization is not None
        nominal = NominalTravelState(
            origin_id, destination_id, profile, segments, speed,
            paid.propulsion_authorization.capsules_paid,
        )
        staged.ship.physical_transit = replace(
            paid, propulsion_authorization=None, nominal_plan=nominal)
        self._commit_physical_state(state, staged)
        assert state.ship.physical_transit is not None
        return state.ship.physical_transit

    def _tick_nominal_physical_travel(self, state: GameState, dt: float, *,
                                      _staged: bool = False) -> list[Event]:
        """Resolve phase ends within the caller's transaction or a private copy."""
        if not math.isfinite(dt) or dt < 0:
            raise ValueError("physical tick duration must be finite and nonnegative")
        if dt == 0:
            return []
        physical = state.ship.physical_transit
        assert physical is not None and physical.nominal_plan is not None
        nominal = physical.nominal_plan
        if nominal.completed or nominal.invalidated:
            raise RuntimeError("nominal physical plan is completed or invalidated")
        route_ly = distance_between_nodes_ly(
            state.world, nominal.origin_id, nominal.destination_id)
        if (nominal.origin_id != state.ship.transit_from
                or nominal.destination_id != physical.original_destination_id
                or route_ly is None or route_ly <= 0
                or abs(light_years_to_metres(route_ly) - nominal.profile.distance_m)
                > self._nominal_distance_tolerance(nominal.profile.distance_m)):
            raise RuntimeError("nominal physical plan no longer matches route geometry")
        last = nominal.segments[-1]
        final_time = last.start.galactic_s + last.duration_galactic_s
        requested_end = state.clock.t + dt
        if not math.isfinite(requested_end) or requested_end == state.clock.t:
            raise RuntimeError("nominal physical tick is below clock resolution")
        if requested_end > final_time:
            raise RuntimeError("physical tick exceeds the nominal journey endpoint")
        start_t = state.clock.t
        staged = state if _staged else deepcopy(state)
        events: list[Event] = []
        remaining = dt
        while remaining > 0:
            active = staged.ship.physical_transit
            assert active is not None and active.nominal_plan is not None
            segment = active.active_segment
            available = segment.duration_galactic_s - active.elapsed_galactic_s
            if available <= 0:
                raise RuntimeError("nominal physical phase cannot advance")
            step = min(remaining, available)
            events.extend(self._tick_physical_segment(staged, step, _staged=True))
            if staged.os.terminal_lock:
                break
            remaining = max(0.0, requested_end - staged.clock.t)
            if remaining <= 4 * math.ulp(max(1.0, requested_end)):
                remaining = 0.0
            active = staged.ship.physical_transit
            assert active is not None and active.nominal_plan is not None
            nominal = active.nominal_plan
            if active.pending_transition is not None:
                if remaining > 0:
                    raise RuntimeError("physical transition after engine wear is not yet supported")
                break
            if active.elapsed_galactic_s == segment.duration_galactic_s:
                if nominal.phase_index + 1 < len(nominal.segments):
                    next_index = nominal.phase_index + 1
                    next_segment = nominal.segments[next_index]
                    if next_segment.start != active.motion:
                        raise RuntimeError("nominal physical phase has a discontinuous endpoint")
                    next_intent = ("brake" if next_index == len(nominal.segments) - 1
                                   else "coast")
                    if next_intent == "brake":
                        staged.ship.power.p_gen_kw = self._compute_p_gen(staged)
                        electrical = self._integrate_power_interval(staged, 0.0)
                        for item in electrical:
                            self._record_event(staged.events, item)
                        events.extend(electrical)
                        core_os = staged.ship.systems.get("core_os")
                        if core_os and core_os.state == SystemState.OFFLINE:
                            events.extend(self._apply_critical_system_consequences(
                                staged, 0.0, report_grace_start=False))
                            break
                    if not self._physical_propulsion_available(staged, next_intent):
                        if next_intent != "brake":
                            raise RuntimeError("nominal physical next phase lacks propulsion capacity")
                        events.append(self._paid_brake_unavailable(
                            staged, phase="nominal_brake_start", electrical=electrical))
                        if remaining > 0:
                            events.extend(self._tick_inertial(staged, remaining))
                            remaining = 0.0
                        break
                    staged.ship.physical_transit = replace(
                        active, active_segment=next_segment, elapsed_galactic_s=0.0,
                        intent=next_intent, braking_started=next_intent == "brake",
                        nominal_plan=replace(nominal, phase_index=next_index),
                    )
                else:
                    endpoint = active.motion
                    if (endpoint.beta != 0
                            or abs(endpoint.distance_m - nominal.profile.distance_m)
                            > self._nominal_distance_tolerance(nominal.profile.distance_m)):
                        raise RuntimeError("nominal physical arrival is outside physical tolerance")
                    staged.ship.physical_transit = replace(
                        active, nominal_plan=replace(nominal, completed=True))
        staged.clock.last_dt = (staged.clock.t - start_t
                                if staged.os.terminal_lock else dt)
        if not _staged:
            self._commit_physical_state(state, staged)
        return events

    def _tick_safety_braking(self, state: GameState, dt: float) -> list[Event]:
        """Replace a paid nominal brake and execute a positive interval atomically."""
        if not math.isfinite(dt) or dt < 0:
            raise ValueError("physical tick duration must be finite and nonnegative")
        if dt == 0:
            return []
        staged = deepcopy(state)
        events = self._resolve_pending_safety_brake(staged)
        if staged.os.terminal_lock:
            staged.clock.last_dt = 0.0
            self._commit_physical_state(state, staged)
            return events
        if staged.ship.physical_transit.pending_transition == "inertia":
            events.extend(self._tick_inertial(staged, dt))
        else:
            events.extend(self._tick_physical_segment(staged, dt))
        self._commit_physical_state(state, staged)
        return events

    def _resolve_pending_safety_brake(self, state: GameState) -> list[Event]:
        """Settle zero-time power before the preventive brake can start."""
        physical = state.ship.physical_transit
        assert physical is not None and physical.pending_transition == "safety_brake"
        state.ship.power.p_gen_kw = self._compute_p_gen(state)
        electrical = self._integrate_power_interval(state, 0.0)
        for item in electrical:
            self._record_event(state.events, item)
        core_os = state.ship.systems.get("core_os")
        if core_os and core_os.state == SystemState.OFFLINE:
            electrical.extend(self._apply_critical_system_consequences(
                state, 0.0, report_grace_start=False))
            return electrical
        survival = self._settle_physical_survival_instant(state)
        for event in survival:
            self._record_event(state.events, event)
        electrical.extend(survival)
        if state.os.terminal_lock:
            return electrical
        if not self._physical_propulsion_available(state, "brake"):
            if physical.motion.beta <= 0:
                raise RuntimeError("preventive braking loss has no residual physical motion")
            return [*electrical, self._paid_brake_unavailable(
                state, phase="safety_brake_start", electrical=electrical)]
        self._activate_safety_braking(state)
        return electrical

    def _activate_safety_braking(self, state: GameState) -> None:
        """Change only the internal navigation record at the existing instant."""
        physical = state.ship.physical_transit
        assert physical is not None
        nominal = physical.nominal_plan
        if (physical.pending_transition != "safety_brake" or nominal is None
                or physical.nominal_braking_substitution is not None
                or not nominal.invalidated or nominal.completed
                or not physical.replan_required or physical.braking_started
                or physical.safety_braking or physical.propulsion_authorization is not None
                or physical.active_segment != nominal.segments[nominal.phase_index]
                or nominal.phase_index >= len(nominal.segments) - 1
                or physical.original_destination_id != nominal.destination_id
                or state.ship.transit_from != nominal.origin_id):
            raise RuntimeError("pending safety brake lacks a valid paid nominal journey")
        if not self._physical_propulsion_available(state, "brake"):
            raise RuntimeError("physical safety braking capacity is unavailable")
        start = physical.motion
        braking = brake_to_stop(start, nominal.profile.proper_acceleration_m_s2)
        substitution = NominalBrakingSubstitution(
            nominal, physical.active_segment, physical.elapsed_galactic_s,
            braking, physical.original_destination_id,
        )
        state.ship.physical_transit = replace(
            physical, active_segment=braking, elapsed_galactic_s=0.0,
            intent="brake", safety_braking=True, braking_started=True,
            pending_transition=None, nominal_braking_substitution=substitution,
        )

    def _tick_inertial(self, state: GameState, dt: float) -> list[Event]:
        """Advance inertial motion and ordinary interior jobs in causal order."""
        if not math.isfinite(dt) or dt < 0:
            raise ValueError("physical tick duration must be finite and nonnegative")
        if dt == 0:
            return []
        staged = deepcopy(state)
        if state.clock.t + dt == state.clock.t:
            raise RuntimeError("inertial interval is below galactic clock resolution")
        events: list[Event] = []
        remaining = dt
        while remaining > 0:
            physical = staged.ship.physical_transit
            assert physical is not None
            if (physical.recovery_interruption is not None
                    or physical.recovery_coast_interruption is not None):
                # The paid recovery is history; no spent intent may authorize
                # a new leg. Interior jobs retain their ordinary concurrency.
                physical.__post_init__()
                if (physical.recovery_intent is not None
                        and physical.recovery_intent.status != "used"
                        and not (physical.recovery_intent.job_id is None
                                 and physical.recovery_intent.status in {"pending", "cancelled"})):
                    raise RuntimeError("post-cut inertia cannot activate an unpaid recovery intent")
            interval, activation_events = self._begin_job_interval(
                staged, ordinary_causal=True)
            for event in activation_events:
                if not any(event is prior for prior in staged.events.recent):
                    self._record_event(staged.events, event)
            events.extend(activation_events)
            core_os = staged.ship.systems.get("core_os")
            if core_os and core_os.state == SystemState.OFFLINE:
                self._apply_critical_system_consequences(
                    staged, 0.0, report_grace_start=False)
                break
            due = self._next_job_completion_s(staged, interval)
            if due == 0:
                self._advance_job_timers(staged, interval, 0.0)
                finished_events, _ = self._resolve_job_interval(
                    staged, interval, revalidate_drone_reserve=True,
                    stop_on_core_shutdown=True)
                finished_events.extend(self._update_drone_battery_alerts(staged))
                core_os = staged.ship.systems.get("core_os")
                if core_os and core_os.state == SystemState.OFFLINE:
                    for event in finished_events:
                        if not any(event is prior for prior in staged.events.recent):
                            self._record_event(staged.events, event)
                    events.extend(finished_events)
                    self._apply_critical_system_consequences(
                        staged, 0.0, report_grace_start=False)
                    break
                if any(staged.jobs.jobs[key].status == JobStatus.RUNNING
                       and staged.jobs.jobs[key].eta_s <= 0
                       for key in interval.job_keys):
                    raise RuntimeError("zero-time physical job did not resolve")
                for event in finished_events:
                    if not any(event is prior for prior in staged.events.recent):
                        self._record_event(staged.events, event)
                events.extend(finished_events)
                staged.ship.power.p_gen_kw = self._compute_p_gen(staged)
                electrical = self._integrate_power_interval(staged, 0.0)
                for event in electrical:
                    if not any(event is prior for prior in staged.events.recent):
                        self._record_event(staged.events, event)
                events.extend(electrical)
                core_os = staged.ship.systems.get("core_os")
                if core_os and core_os.state == SystemState.OFFLINE:
                    self._apply_critical_system_consequences(
                        staged, 0.0, report_grace_start=False)
                    break
                survival = self._settle_physical_survival_instant(staged)
                for event in survival:
                    self._record_event(staged.events, event)
                events.extend(survival)
                if staged.os.terminal_lock:
                    break
                events.extend(self._resume_inertial_braking(staged))
                recovery = staged.ship.physical_transit.recovery_execution
                if recovery is not None and not recovery.invalidated:
                    events.extend(self._tick_recovery(staged, remaining))
                    remaining = 0.0
                    break
                continue
            survival = self._settle_physical_survival_instant(staged)
            for event in survival:
                self._record_event(staged.events, event)
            events.extend(survival)
            if staged.os.terminal_lock:
                break
            staged.ship.power.p_gen_kw = self._compute_p_gen(staged)
            electrical = self._integrate_power_interval(staged, 0.0)
            for event in electrical:
                if not any(event is prior for prior in staged.events.recent):
                    self._record_event(staged.events, event)
            events.extend(electrical)
            core_os = staged.ship.systems.get("core_os")
            if core_os and core_os.state == SystemState.OFFLINE:
                self._apply_critical_system_consequences(
                    staged, 0.0, report_grace_start=False)
                break
            resumed = self._resume_inertial_braking(staged)
            if resumed:
                events.extend(resumed)
                events.extend(self._tick_recovery(staged, remaining))
                remaining = 0.0
                break
            step = min(remaining, due if due is not None else math.inf)
            physical = staged.ship.physical_transit
            assert physical is not None
            history = physical.inertial_continuation
            if history is None:
                if physical.pending_transition != "inertia" or not physical.replan_required:
                    raise RuntimeError("inertial motion lacks a causal braking cut")
                physical.__post_init__()
                if physical.motion.beta <= 0:
                    raise RuntimeError("inertial continuation requires residual speed")
                coast = coast_for(physical.motion, step)
                interrupted = physical.recovery_interruption
                coast_interrupted = physical.recovery_coast_interruption
                if coast_interrupted is not None:
                    history = replace(coast_interrupted.execution.inertial_history,
                                      current_segment=coast)
                else:
                    history = InertialContinuation(
                        physical.active_segment, physical.elapsed_galactic_s,
                        physical.original_destination_id, coast,
                        physical.nominal_plan if interrupted is None else None,
                        physical.nominal_braking_substitution if interrupted is None else None,
                        (interrupted.execution.authorization if interrupted is not None
                         else physical.propulsion_authorization),
                    )
                staged.ship.physical_transit = replace(
                    physical, active_segment=coast, elapsed_galactic_s=0.0,
                    intent="coast", safety_braking=False,
                    pending_transition=None, propulsion_authorization=None,
                    nominal_braking_substitution=None, inertial_continuation=history,
                    nominal_plan=history.nominal_plan,
                    recovery_execution=None,
                )
            else:
                physical.__post_init__()
                if physical.elapsed_galactic_s != physical.active_segment.duration_galactic_s:
                    raise RuntimeError("inertial continuation must end its current horizon")
                coast = coast_for(physical.motion, step)
                staged.ship.physical_transit = replace(
                    physical, active_segment=coast, elapsed_galactic_s=0.0,
                    inertial_continuation=replace(history, current_segment=coast),
                )
            events.extend(self._tick_physical_segment(
                staged, step, prepared_job_interval=interval, _staged=True))
            if staged.os.terminal_lock:
                break
            if interval.job_keys:
                finished_events, _ = self._resolve_job_interval(
                    staged, interval, revalidate_drone_reserve=True,
                    stop_on_core_shutdown=True)
                finished_events.extend(self._update_drone_battery_alerts(staged))
                for event in finished_events:
                    if not any(event is prior for prior in staged.events.recent):
                        self._record_event(staged.events, event)
                events.extend(finished_events)
                core_os = staged.ship.systems.get("core_os")
                if core_os and core_os.state == SystemState.OFFLINE:
                    self._apply_critical_system_consequences(
                        staged, 0.0, report_grace_start=False)
                    break
            survival = self._settle_physical_survival_instant(staged)
            for event in survival:
                self._record_event(staged.events, event)
            events.extend(survival)
            if staged.os.terminal_lock:
                break
            from retorno.core.structural_recovery import advance_recovery_plans
            advance_recovery_plans(staged)
            radio = retry_radio_opportunities(staged)
            for event in radio:
                if not any(event is prior for prior in staged.events.recent):
                    self._record_event(staged.events, event)
            events.extend(radio)
            run_lore_scheduler_tick(staged)
            remaining = max(0.0, remaining - step)
            staged.ship.power.p_gen_kw = self._compute_p_gen(staged)
            electrical = self._integrate_power_interval(staged, 0.0)
            for event in electrical:
                if not any(event is prior for prior in staged.events.recent):
                    self._record_event(staged.events, event)
            events.extend(electrical)
            core_os = staged.ship.systems.get("core_os")
            if core_os and core_os.state == SystemState.OFFLINE:
                self._apply_critical_system_consequences(
                    staged, 0.0, report_grace_start=False)
                break
            events.extend(self._resume_inertial_braking(staged))
            recovery = staged.ship.physical_transit.recovery_execution
            if recovery is not None and not recovery.invalidated:
                if remaining:
                    events.extend(self._tick_recovery(staged, remaining))
                remaining = 0.0
        if staged.os.terminal_lock:
            staged.clock.last_dt = staged.clock.t - state.clock.t
        self._commit_physical_state(state, staged)
        return events

    def next_physical_step(self, state: GameState, horizon_s: float) -> float:
        """Return the next forecast cut for a public physical advance.

        The forecast is read-only. ``tick`` remains the authority that executes
        every selected interval and can reject a stale forecast atomically.
        """
        if not math.isfinite(horizon_s) or horizon_s <= 0:
            raise ValueError("physical horizon must be positive and finite")
        physical = state.ship.physical_transit
        if physical is None:
            return horizon_s
        if ((physical.intent == "brake" or
             physical.intent == "accelerate" and physical.nominal_plan is not None)
                and physical.pending_transition is None
                and physical.inertial_continuation is None
                and physical.recovery_execution is None):
            # A zero-time electrical loss invalidates the powered forecast.
            # Forecast the resulting inertia for at most one ordinary tick so
            # hibernation sees the emergency before paying a long coast.
            snapshot = capture_power_snapshot(
                state, self._compute_p_gen(state), self._compute_load_kw(state))
            if (not self._physical_propulsion_available(state, physical.intent)
                    or any(limit.time_s == 0 for limit in power_limits(snapshot))):
                probe = pickle.loads(pickle.dumps(state, protocol=pickle.HIGHEST_PROTOCOL))
                loss = self._braking_power_loss_at_entry(probe)
                if probe.ship.physical_transit is None:
                    return min(horizon_s, 1.0)
                if loss or probe.ship.physical_transit.pending_transition is not None:
                    cap = (min(horizon_s, 1.0)
                           if probe.ship.physical_transit.pending_transition == "inertia"
                           else horizon_s)
                    return self.next_physical_step(probe, cap)
        if (physical.pending_transition is None
                and physical.inertial_continuation is None
                and not state.jobs.active_job_ids
                and (physical.recovery_execution is None
                     or (self._recovery_braking_capable(state, physical.recovery_execution)
                         and not self._recovery_wear_at_threshold(state)))):
            # With no zero-time work or electrical regulation, the productive
            # scheduler's prelude cannot alter the forecast. Read the state
            # directly instead of cloning the whole discovered universe.
            snapshot = capture_power_snapshot(
                state, self._compute_p_gen(state), self._compute_load_kw(state))
            if not any(limit.time_s == 0 for limit in power_limits(snapshot)):
                remaining = (physical.active_segment.duration_galactic_s
                             - physical.elapsed_galactic_s)
                endpoint = physical.active_segment.start.galactic_s + physical.active_segment.duration_galactic_s
                if abs(horizon_s - remaining) <= 16 * math.ulp(max(1.0, endpoint)):
                    horizon_s = remaining
                horizon_s = min(horizon_s, remaining)
                selection = self._physical_limit_selection(state, horizon_s)
                if selection.deferred:
                    raise RuntimeError("Physical segment has an unresolved forecast")
                if selection.advance_galactic_s <= 0:
                    raise RuntimeError("Physical causal forecast cannot advance the clock")
                if (len(selection.causes) == 1
                        and selection.causes[0].limit.kind == "requested_horizon"
                        and 0 <= horizon_s - selection.advance_galactic_s
                        <= 4 * math.ulp(max(1.0, horizon_s))):
                    return horizon_s
                return min(horizon_s, selection.advance_galactic_s)
        if physical.pending_transition == "safety_brake":
            staged = deepcopy(state)
            self._resolve_pending_safety_brake(staged)
            if staged.ship.physical_transit.pending_transition == "inertia":
                return self.next_physical_step(staged, min(horizon_s, 1.0))
            state = staged
            physical = staged.ship.physical_transit
            assert physical is not None
        staged = deepcopy(state)
        if physical.pending_transition == "inertia" or physical.inertial_continuation is not None:
            # Inertia builds a coast segment for each request. Forecast the
            # same segment on a copy so long waits still meet ordinary cuts.
            physical = staged.ship.physical_transit
            assert physical is not None
            coast = coast_for(physical.motion, horizon_s)
            history = physical.inertial_continuation
            if history is None:
                interrupted = physical.recovery_interruption
                coast_interrupted = physical.recovery_coast_interruption
                if coast_interrupted is not None:
                    history = replace(coast_interrupted.execution.inertial_history,
                                      current_segment=coast)
                else:
                    history = InertialContinuation(
                        physical.active_segment, physical.elapsed_galactic_s,
                        physical.original_destination_id, coast,
                        physical.nominal_plan if interrupted is None else None,
                        physical.nominal_braking_substitution if interrupted is None else None,
                        (interrupted.execution.authorization if interrupted is not None
                         else physical.propulsion_authorization),
                    )
                staged.ship.physical_transit = replace(
                    physical, active_segment=coast, elapsed_galactic_s=0.0,
                    intent="coast", safety_braking=False,
                    pending_transition=None, propulsion_authorization=None,
                    nominal_braking_substitution=None, inertial_continuation=history,
                    nominal_plan=history.nominal_plan, recovery_execution=None,
                )
            else:
                staged.ship.physical_transit = replace(
                    physical, active_segment=coast, elapsed_galactic_s=0.0,
                    inertial_continuation=replace(history, current_segment=coast),
                )
        self._begin_physical_job_slice(staged)
        staged.ship.power.p_gen_kw = self._compute_p_gen(staged)
        electrical = self._integrate_power_interval(staged, 0.0)
        physical = staged.ship.physical_transit
        assert physical is not None
        recovery = physical.recovery_execution
        if (recovery is not None and not recovery.invalidated
                and physical.pending_transition is None
                and (not self._recovery_braking_capable(staged, recovery)
                     or self._recovery_wear_at_threshold(staged))):
            electrical_loss = any(
                event.data.get("cause") == "load_shed"
                and event.source.id in {"engines", "power_core", "energy_distribution"}
                for event in electrical)
            cause = ("electrical" if electrical_loss else
                     "engine_integrity_15" if self._recovery_wear_at_threshold(staged)
                     else "operational")
            self._interrupt_recovery(staged, cause)
            return self.next_physical_step(staged, min(horizon_s, 1.0))
        self._resume_inertial_braking(staged)
        state = staged
        physical = state.ship.physical_transit
        assert physical is not None
        segment = physical.active_segment
        remaining = segment.duration_galactic_s - physical.elapsed_galactic_s
        if remaining <= 0:
            raise RuntimeError("physical segment has no remaining time")
        endpoint = segment.start.galactic_s + segment.duration_galactic_s
        if abs(horizon_s - remaining) <= 16 * math.ulp(max(1.0, endpoint)):
            horizon_s = remaining
        horizon_s = min(horizon_s, remaining)
        selection = self._physical_limit_selection(state, horizon_s)
        if selection.deferred:
            raise RuntimeError("Physical segment has an unresolved forecast")
        if selection.advance_galactic_s <= 0:
            raise RuntimeError("Physical causal forecast cannot advance the clock")
        if (len(selection.causes) == 1
                and selection.causes[0].limit.kind == "requested_horizon"
                and 0 <= horizon_s - selection.advance_galactic_s
                <= 4 * math.ulp(max(1.0, horizon_s))):
            return horizon_s
        return min(horizon_s, selection.advance_galactic_s)

    def _begin_physical_job_slice(self, state: GameState) -> tuple[_JobInterval, list[Event]]:
        """Use the productive scheduler to settle due work before motion."""
        events: list[Event] = []
        while True:
            interval, activation = self._begin_job_interval(
                state, ordinary_causal=True)
            events.extend(activation)
            core_os = state.ship.systems.get("core_os")
            if state.os.terminal_lock or (core_os and core_os.state == SystemState.OFFLINE):
                return interval, events
            if self._next_job_completion_s(state, interval) != 0:
                return interval, events
            self._advance_job_timers(state, interval, 0.0)
            finished, resolved = self._resolve_job_interval(
                state, interval, revalidate_drone_reserve=True,
                stop_on_core_shutdown=True)
            events.extend(finished)
            events.extend(self._update_drone_battery_alerts(state))
            core_os = state.ship.systems.get("core_os")
            if core_os and core_os.state == SystemState.OFFLINE:
                return interval, events
            if not resolved:
                raise RuntimeError("zero-time physical job did not resolve")

    def _settle_physical_survival_instant(self, state: GameState) -> list[Event]:
        """Apply the ordinary survival consequence once at this physical instant."""
        grace_reported = any(
            event.t == int(state.clock.t)
            and event.data.get("message_key") == "life_support_offline_grace_started"
            for event in state.events.recent)
        return self._apply_critical_system_consequences(
            state, 0.0, report_grace_start=not grace_reported)

    def _physical_limit_selection(self, state: GameState, horizon_s: float):
        physical = state.ship.physical_transit
        assert physical is not None
        segment = physical.active_segment
        local_now = physical.elapsed_galactic_s
        local_end = min(segment.duration_galactic_s, local_now + horizon_s)
        origin_id = state.ship.transit_from or state.ship.current_node_id
        destination_id = physical.original_destination_id
        origin = state.world.space.nodes.get(origin_id)
        destination = state.world.space.nodes.get(destination_id)
        route_ly = distance_between_nodes_ly(state.world, origin_id, destination_id)
        if origin is None or destination is None or route_ly is None or route_ly <= 0:
            raise RuntimeError("Physical segment requires known route endpoint geometry")
        profile = RadiationProfile(0.0, light_years_to_metres(route_ly),
                                   origin.radiation_rad_per_s, destination.radiation_rad_per_s)
        snapshot = capture_power_snapshot(state, self._compute_p_gen(state), self._compute_load_kw(state))
        electrical = power_limits(snapshot)
        resolved_electrical = frozenset(resolve_electrical_limit(snapshot, limit)
                                        for limit in electrical if limit.time_s == 0)
        electrical = power_limits(snapshot, resolved=resolved_electrical)
        radiological = radiation_limits(
            profile, segment, local_now, state.ship.hull_integrity,
            hibernating=state.ship.is_hibernating, god_active=state.os.god_active)
        resolved_radiological = frozenset(resolve_radiation_limit(
            profile, segment, local_now, state.ship.hull_integrity, limit,
            hibernating=state.ship.is_hibernating, god_active=state.os.god_active)
            for limit in radiological if limit.time_s == 0)
        radiological = radiation_limits(
            profile, segment, local_now, state.ship.hull_integrity,
            hibernating=state.ship.is_hibernating, god_active=state.os.god_active,
            resolved=resolved_radiological)
        health_limits: list[TemporalLimit] = []
        engine_threshold = (Balance.ENGINE_EMERGENCY_BRAKE_MIN_HEALTH
                            if physical.intent == "brake" or physical.recovery_execution is not None
                            else Balance.SYSTEM_HEALTH_CRITICAL)
        sustained = (snapshot.brownout and snapshot.brownout_sustained_s
                     >= Balance.BROWNOUT_SUSTAINED_AFTER_S)
        for key, system in state.ship.systems.items():
            if (state.os.god_active or (system.state_locked and key != "engines")
                    or (system.state == SystemState.OFFLINE and key != "engines"
                        and not (key == "comms" and system.forced_offline))
                    or system.base_decay_per_s <= 0):
                continue
            thresholds = (Balance.SYSTEM_HEALTH_OFFLINE, Balance.SYSTEM_HEALTH_CRITICAL,
                          Balance.SYSTEM_HEALTH_DAMAGED, Balance.SYSTEM_HEALTH_LIMITED)
            if (key == "engines" and physical.recovery_execution is not None
                    and physical.intent == "coast"):
                # A paid recovery may coast through 35%; its next propulsion
                # decision is the inclusive 15% braking capability limit.
                thresholds = tuple(value for value in thresholds
                                   if value != Balance.SYSTEM_HEALTH_CRITICAL)
            threshold = max((value for value in thresholds if value <= system.health), default=None)
            if key == "engines" and engine_threshold <= system.health:
                threshold = max(threshold or 0.0, engine_threshold)
            if threshold is None:
                continue
            if (key == "engines" and physical.intent == "brake"
                    and system.health == Balance.SYSTEM_HEALTH_CRITICAL
                    and threshold == Balance.SYSTEM_HEALTH_CRITICAL):
                # The classifier becomes CRITICAL just below 35%, while paid
                # emergency braking remains available down to 15%.
                continue
            target_health = (math.nextafter(threshold, -math.inf)
                             if system.health == threshold else threshold)
            if target_health < 0:
                continue
            cut = first_integrated_wear_at(
                system, profile, segment, local_now, local_end,
                state.ship.hull_integrity, target_health,
                in_transit=True, op_mode=state.ship.op_mode,
                hibernating=state.ship.is_hibernating,
                quality_proper_s_at=lambda exposure: integrate_quality(
                    snapshot, exposure.proper_s).quality_proper_s,
                brownout_sustained=sustained)
            if cut is not None and cut > local_now:
                health_limits.append(TemporalLimit(
                    "engine_integrity_limit" if key == "engines" and threshold == engine_threshold
                    else "system_health_threshold", "galactic", cut - local_now,
                    system_id=key, validity="integrated_wear_on_current_regime"))
        jobs = tuple(TemporalLimit("job_completion", "galactic", max(0.0, job.eta_s), job_id=key)
                     for key in state.jobs.active_job_ids
                     if (job := state.jobs.jobs.get(key)) is not None
                     and job.status == JobStatus.RUNNING
                     and job.eta_s > 0)
        jobs += tuple(TemporalLimit("job_failure", "galactic", cut, job_id=key)
                      for key in state.jobs.active_job_ids
                      if (job := state.jobs.jobs.get(key)) is not None
                      if (cut := self._next_emergency_failure_s(job)) is not None and cut > 0)
        if Balance.LORE_SCHEDULER_ENABLED:
            lore_at = state.world.lore_placements.next_non_forced_eval_t
            if state.clock.t < lore_at <= state.clock.t + horizon_s:
                jobs += (TemporalLimit("narrative_evaluation", "galactic", lore_at - state.clock.t),)
        distribution = state.ship.systems.get("energy_distribution")
        if (distribution is not None
                and distribution.state in {SystemState.DAMAGED, SystemState.CRITICAL}
                and state.clock.t < Balance.BUS_INSTABILITY_AFTER_S <= state.clock.t + horizon_s):
            jobs += (TemporalLimit("power_bus_alert", "galactic",
                                   Balance.BUS_INSTABILITY_AFTER_S - state.clock.t),)
        life_support = state.ship.systems.get("life_support")
        if (life_support is not None and life_support.state == SystemState.OFFLINE
                and not state.os.terminal_lock):
            grace_remaining = (Balance.LIFE_SUPPORT_CRITICAL_GRACE_S
                               - state.ship.life_support_offline_s)
            if grace_remaining > 0:
                jobs += (TemporalLimit("life_support_grace_expiry", "galactic",
                                       grace_remaining,
                                       validity="life_support_stays_offline"),)
        drone_limits = self._drone_battery_causal_limits(state)
        drone_limits.extend(self._drone_radiation_causal_limits(
            state, profile, segment, local_now, local_end - local_now))
        return select_next_boundary(
            segment, state.clock.t, horizon_s,
            proper_limits=tuple(electrical + radiological),
            job_limits=jobs + tuple(health_limits) + tuple(drone_limits),
            elapsed_segment_s=local_now)

    def _tick_physical_segment(self, state: GameState, dt: float, *,
                               prepared_job_interval: _JobInterval | None = None,
                               _staged: bool = False) -> list[Event]:
        """One causal interval; ``_staged`` requires a caller-owned transaction.

        A public caller selects each causal cut before entering this atomic
        interval. Direct callers retain a private copy and may still request
        an interval beyond a cut.
        """
        if not math.isfinite(dt) or dt < 0:
            raise ValueError("physical tick duration must be finite and nonnegative")
        if dt == 0:
            return []
        target = state
        state = target if _staged else deepcopy(target)
        instant_events: list[Event] = []
        job_interval = prepared_job_interval
        if job_interval is None:
            job_interval, instant_events = self._begin_physical_job_slice(state)
        elif job_interval.state_id != id(state) or not job_interval.causal:
            raise ValueError("physical job interval belongs to another state")
        core_os = state.ship.systems.get("core_os")
        if not (state.os.terminal_lock or
                (core_os and core_os.state == SystemState.OFFLINE)):
            state.ship.power.p_gen_kw = self._compute_p_gen(state)
            instant_events.extend(self._integrate_power_interval(state, 0.0))
            core_os = state.ship.systems.get("core_os")
        if state.os.terminal_lock or (core_os and core_os.state == SystemState.OFFLINE):
            instant_events.extend(self._apply_critical_system_consequences(
                state, 0.0, report_grace_start=False))
            state.clock.last_dt = 0.0
            for event in instant_events:
                if not any(event is prior for prior in state.events.recent):
                    self._record_event(state.events, event)
            if not _staged:
                self._commit_physical_state(target, state)
            return instant_events
        instant_events.extend(self._settle_physical_survival_instant(state))
        if state.os.terminal_lock:
            state.clock.last_dt = 0.0
            for event in instant_events:
                if not any(event is prior for prior in state.events.recent):
                    self._record_event(state.events, event)
            if not _staged:
                self._commit_physical_state(target, state)
            return instant_events
        life_support = state.ship.systems.get("life_support")
        life_support_was_offline = (
            life_support is not None and life_support.state == SystemState.OFFLINE)
        instant_events.extend(retry_radio_opportunities(state))
        repair_start = self._passive_repair_context(state)
        physical = state.ship.physical_transit
        assert physical is not None
        if physical.pending_transition is not None:
            raise RuntimeError("pending physical transition must be resolved before further motion")
        substitution = physical.nominal_braking_substitution
        inertia = physical.inertial_continuation
        recovery = physical.recovery_execution
        if inertia is not None:
            physical.__post_init__()
        if recovery is not None:
            physical.__post_init__()
            if recovery.completed or recovery.invalidated:
                raise RuntimeError("recovery propulsion is no longer active")
        if substitution is not None:
            physical.__post_init__()
            if substitution.completed:
                raise RuntimeError("safety braking is already complete")
        segment = physical.active_segment
        powered = physical.intent != "coast"
        nominal = physical.nominal_plan
        if nominal is not None and (
            (nominal.invalidated and substitution is None and inertia is None) or nominal.completed
            or nominal.origin_id != state.ship.transit_from
            or nominal.destination_id != physical.original_destination_id
            or (substitution is None and inertia is None
                and nominal.segments[nominal.phase_index] != segment)
            or physical.propulsion_authorization is not None
        ):
            raise RuntimeError("Physical phase lacks its nominal plan authorization")
        if ((physical.intent == "coast" and segment.proper_acceleration_m_s2 != 0)
                or (physical.intent == "accelerate" and segment.proper_acceleration_m_s2 <= 0)
                or (physical.intent == "brake" and segment.proper_acceleration_m_s2 >= 0)):
            raise RuntimeError("Physical segment intent and acceleration disagree")
        if powered:
            receipt = (recovery.authorization if recovery is not None
                       else physical.propulsion_authorization)
            if nominal is not None:
                if (nominal.pricing_speed not in Balance.ENGINE_SPEED_FUEL_MULTIPLIERS
                        or nominal.pricing_speed < max(segment.start.beta, segment.end_beta)
                        or nominal.capsules_paid <= 0):
                    raise RuntimeError("Physical propulsion lacks a valid nominal authorization")
            elif (receipt is None or receipt.segment != segment
                  or receipt.destination_id != physical.original_destination_id
                  or receipt.pricing_speed not in Balance.ENGINE_SPEED_FUEL_MULTIPLIERS
                  or receipt.pricing_speed < max(segment.start.beta, segment.end_beta)
                  or receipt.capsules_paid <= 0):
                raise RuntimeError("Physical propulsion lacks a valid segment authorization")
            if not self._physical_propulsion_available(state, physical.intent):
                raise RuntimeError("Physical propulsion capacity is unavailable")
        elif physical.propulsion_authorization is not None:
            raise RuntimeError("Physical coast cannot carry a propulsion authorization")
        if state.ship.in_transit or state.ship.docked_node_id is not None:
            raise RuntimeError("Physical segment requires an undocked, non-legacy transit")
        if (state.ship.systems.get("core_os") is None
                or state.ship.systems.get("life_support") is None):
            raise RuntimeError("Physical segment with critical survival transitions needs causal cuts")
        distribution = state.ship.systems.get("energy_distribution")
        if (distribution is not None
                and distribution.state in {SystemState.DAMAGED, SystemState.CRITICAL}
                and state.clock.t < Balance.BUS_INSTABILITY_AFTER_S < state.clock.t + dt):
            raise RuntimeError("Physical segment crosses an unresolved power-bus alert time")
        now = physical.motion
        if state.clock.t != now.galactic_s or state.clock.ship_elapsed_s != now.proper_s:
            raise ValueError("physical and global clocks are misaligned")
        local_end = physical.elapsed_galactic_s + dt
        if (abs(local_end - segment.duration_galactic_s)
                <= 16 * math.ulp(max(1.0, segment.duration_galactic_s))):
            local_end = segment.duration_galactic_s
            dt = local_end - physical.elapsed_galactic_s
        if local_end > segment.duration_galactic_s or local_end == physical.elapsed_galactic_s:
            raise RuntimeError("Physical segment cannot advance beyond this segment or clock resolution")
        end = sample_segment(segment, local_end)
        proper_dt = proper_time_between_segment(
            segment, physical.elapsed_galactic_s, local_end)
        if proper_dt <= 0 or end.galactic_s == now.galactic_s or end.proper_s == now.proper_s:
            raise RuntimeError("Physical segment is below clock resolution")

        origin_id = state.ship.transit_from or state.ship.current_node_id
        origin = state.world.space.nodes.get(origin_id)
        destination = state.world.space.nodes.get(physical.original_destination_id)
        route_ly = distance_between_nodes_ly(state.world, origin_id, physical.original_destination_id)
        if origin is None or destination is None or route_ly is None or route_ly <= 0:
            raise RuntimeError("Physical segment requires known route endpoint geometry")
        route_m = light_years_to_metres(route_ly)
        profile = RadiationProfile(0.0, route_m, origin.radiation_rad_per_s,
                                   destination.radiation_rad_per_s)
        generation = self._compute_p_gen(state)
        load = self._compute_load_kw(state)
        snapshot = capture_power_snapshot(state, generation, load)
        quality = integrate_quality(snapshot, proper_dt)
        exposure = integrate_segment_radiation(
            profile, segment, physical.elapsed_galactic_s, local_end,
            state.ship.hull_integrity, hibernating=state.ship.is_hibernating,
        )
        # Ordinary wear is integrated over the actual varying radiation field.
        # Reject all health-state transitions before this interval's end.
        wear = {key: integrated_system_wear(system, exposure, quality.quality_proper_s,
                                           in_transit=True, op_mode=state.ship.op_mode,
                                           brownout_sustained=(snapshot.brownout and
                                               snapshot.brownout_sustained_s >= Balance.BROWNOUT_SUSTAINED_AFTER_S),
                                           god_active=state.os.god_active)
                for key, system in state.ship.systems.items()}
        engine_boundary = None
        engine_threshold = None
        recovery_coast = recovery is not None and physical.intent == "coast"
        if (powered or recovery_coast
                or (nominal is not None and physical.intent == "coast" and inertia is None)):
            engine = state.ship.systems["engines"]
            engine_threshold = (Balance.ENGINE_EMERGENCY_BRAKE_MIN_HEALTH
                                if physical.intent == "brake" or recovery_coast
                                else Balance.SYSTEM_HEALTH_CRITICAL)
            target_wear = engine.health - engine_threshold
            if target_wear == 0 and wear["engines"] > 0:
                raise RuntimeError(
                    "Physical nominal travel cannot continue after 35% integrity" if physical.intent != "brake"
                    else "Physical braking cannot continue after 15% integrity")
            if target_wear > 0:
                engine_boundary = first_integrated_wear_at(
                    engine, profile, segment, physical.elapsed_galactic_s, local_end,
                    state.ship.hull_integrity, engine_threshold,
                    in_transit=True, op_mode=state.ship.op_mode,
                    hibernating=state.ship.is_hibernating,
                    quality_proper_s_at=lambda exposure: integrate_quality(snapshot, exposure.proper_s).quality_proper_s,
                )
                if engine_boundary is not None and engine_boundary < local_end:
                    raise RuntimeError("Physical tick extends beyond the 35% or 15% causal boundary")
        selected = self._physical_limit_selection(state, dt)
        # The coordinator adds the horizon to the absolute clock; the physical
        # integrator adds local elapsed time to the segment's start. Those
        # equivalent sums can differ by a few representable clock instants.
        # Use the coordinator's four-ULP tie rule; earlier real causes remain
        # rejected and are still executed at the selected endpoint.
        boundary_tolerance = 4 * math.ulp(max(1.0, abs(end.galactic_s)))
        if selected.deferred or selected.at_galactic_s < end.galactic_s - boundary_tolerance or any(
            cause.at_galactic_s < end.galactic_s - boundary_tolerance
            and cause.limit.kind != "requested_horizon"
            for cause in selected.causes
        ):
            raise RuntimeError("Physical segment interval has an unresolved causal boundary")

        staged = state
        staged.clock.last_dt = dt
        staged.clock.t = end.galactic_s
        staged.clock.ship_elapsed_s = end.proper_s
        staged.clock.bio_elapsed_s += biological_time_interval(proper_dt, staged.ship.is_hibernating)
        pending_transition = ("inertia" if physical.intent == "brake" or recovery_coast
                              else "safety_brake") if engine_boundary is not None else None
        if physical.intent == "brake" and local_end == segment.duration_galactic_s and end.beta == 0:
            pending_transition = None  # A wear cut at rest cannot start inertia.
        stopped_safety_brake = substitution is not None and local_end == segment.duration_galactic_s
        if stopped_safety_brake:
            pending_transition = None  # At beta zero there is no inertial continuation to schedule.
        stopped_recovery = (recovery is not None and physical.intent == "brake"
                            and local_end == segment.duration_galactic_s and end.beta == 0)
        if stopped_recovery:
            pending_transition = None
        lineage = physical.recovery_lineage
        if stopped_recovery and lineage is not None:
            lineage = lineage.replace_last(replace(
                lineage.recent[-1], outcome="completed",
                demonstrated_deceleration_m_s2=abs(
                    recovery.segments[-1].proper_acceleration_m_s2)))
        interrupted_recovery = (recovery is not None and physical.intent == "brake"
                                and pending_transition == "inertia")
        interrupted_coast = recovery_coast and pending_transition == "inertia"
        if lineage is not None and (interrupted_recovery or interrupted_coast):
            lineage = lineage.replace_last(replace(
                lineage.recent[-1],
                outcome="interrupted_brake" if interrupted_recovery else "interrupted_coast",
                cut_motion=end,
                demonstrated_deceleration_m_s2=(
                    abs(recovery.segments[-1].proper_acceleration_m_s2)
                    if interrupted_recovery else None)))
        spent_recovery = (replace(recovery, invalidated=True)
                          if interrupted_recovery or interrupted_coast else recovery)
        interruption = (RecoveryInterruption(spent_recovery, local_end, end)
                        if interrupted_recovery else physical.recovery_interruption)
        coast_interruption = (RecoveryCoastInterruption(spent_recovery, local_end, end)
                              if interrupted_coast else physical.recovery_coast_interruption)
        staged.ship.physical_transit = replace(
            physical, elapsed_galactic_s=local_end,
            replan_required=physical.replan_required or pending_transition is not None,
            pending_transition=pending_transition,
            nominal_plan=(replace(nominal, invalidated=True)
                          if pending_transition is not None and nominal is not None else nominal),
            nominal_braking_substitution=(replace(substitution, completed=True)
                                          if stopped_safety_brake else substitution),
            recovery_execution=(replace(recovery, completed=True)
                                if stopped_recovery else spent_recovery),
            recovery_interruption=interruption,
            recovery_coast_interruption=coast_interruption,
            recovery_lineage=lineage,
            second_repair_evidence=(None if interrupted_recovery or interrupted_coast
                                    else physical.second_repair_evidence),
        )
        fraction = end.distance_m / route_m
        staged.world.current_pos_ly = (
            origin.x_ly + fraction * (destination.x_ly - origin.x_ly),
            origin.y_ly + fraction * (destination.y_ly - origin.y_ly),
            origin.z_ly + fraction * (destination.z_ly - origin.z_ly),
        )
        events: list[Event] = list(instant_events)
        if (pending_transition == "inertia" and engine_boundary is not None
                and (recovery is not None or physical.intent == "brake")):
            events.append(self._make_event(
                staged, EventType.PROPULSION_LOST, Severity.CRITICAL,
                SourceRef(kind="ship", id=staged.ship.ship_id),
                "Braking propulsion lost; continuing by inertia; arrival plan invalidated",
                data={"cause": "engine_integrity_15",
                      "destination_id": physical.original_destination_id,
                      "phase": "safety_brake" if substitution is not None else physical.intent}))
        staged.ship.power.p_gen_kw = generation
        power_events = self._integrate_power_interval(staged, proper_dt)
        events.extend(power_events)
        after = capture_power_snapshot(staged, self._compute_p_gen(staged), self._compute_load_kw(staged))
        for allocation in snapshot.charging.allocations:
            expected_drone = allocation.start_battery + min(
                allocation.remaining, allocation.rate_per_s * proper_dt)
            if not math.isclose(staged.ship.drones[allocation.drone_id].battery,
                                expected_drone, rel_tol=1e-12, abs_tol=1e-12):
                raise RuntimeError("Physical segment electrical forecast changed during execution")
        unexpected = set(invalidation_reasons(snapshot, after, elapsed_proper_s=proper_dt))
        if "battery_energy_changed_unexpectedly" in unexpected:
            # A selected timer cut maps from proper time onto a representable
            # galactic endpoint. The electrical slice may shed at the exact
            # proper timer and price a sub-clock tail under the new load.
            # Recheck that tiny tail against both real power regimes; do not
            # round stored energy or admit an unexplained energy difference.
            timer_s = Balance.POWER_QUALITY_SHED_INTERVAL_S - snapshot.low_q_shed_timer_s
            tail_s = proper_dt - timer_s
            shed_at_endpoint = any(cause.limit.kind == "low_quality_shed_timer"
                                   for cause in selected.causes)
            shed_events = [event for event in power_events
                           if event.data.get("cause") == "load_shed"]
            clock_quantum_s = 4 * max(math.ulp(now.galactic_s), math.ulp(now.proper_s))
            if (shed_at_endpoint and len(shed_events) == 1
                    and 0 <= timer_s <= proper_dt and 0 <= tail_s <= clock_quantum_s
                    and after.generation_kw == snapshot.generation_kw
                    and after.load_kw < snapshot.load_kw):
                expected = battery_energy_after(
                    energy_at(snapshot, timer_s), snapshot.capacity_kwh,
                    snapshot.charge_max_kw, snapshot.discharge_max_kw,
                    snapshot.eta_charge, snapshot.eta_discharge,
                    after.generation_kw, after.load_kw, tail_s,
                    god_active=snapshot.god_active)
                if math.isclose(after.energy_kwh, expected, rel_tol=1e-12, abs_tol=1e-12):
                    unexpected.remove("battery_energy_changed_unexpectedly")
        if unexpected - {"regulation_state_changed", "power_changed", "systems_changed",
                          "charging_changed"}:
            raise RuntimeError("Physical segment electrical forecast changed during execution")
        staged.ship.hull_integrity = exposure.hull_end
        staged.ship.radiation_env_rad_per_s = profile.ambient_at(end.distance_m)
        if state.ship.drones:
            # Productive drone exposure and maintenance use galactic seconds.
            # The physical radiation integral supplies the whole spatial dose.
            self._apply_radiation(staged, dt, exposure.environmental_galactic_rad / dt)
            self._update_drone_maintenance(
                staged, dt, repair_proper_dt=proper_dt, repair_start=repair_start)
            events.extend(self._update_drone_radiation_level_alerts(staged))
            events.extend(self._update_drone_battery_alerts(staged))
        for key, system in staged.ship.systems.items():
            health = (engine_threshold if key == "engines" and engine_boundary is not None
                      else max(0.0, system.health - wear[key]))
            if (wear[key] > 0 and health == system.health
                    and system.health in {
                        Balance.SYSTEM_HEALTH_OFFLINE, Balance.SYSTEM_HEALTH_CRITICAL,
                        Balance.SYSTEM_HEALTH_DAMAGED, Balance.SYSTEM_HEALTH_LIMITED,
                    }
                    and any(cause.limit.system_id == key
                            and cause.limit.kind == "system_health_threshold"
                            and abs(cause.at_galactic_s - end.galactic_s)
                            <= boundary_tolerance for cause in selected.causes)):
                # The causal wear crossing has occurred, but subtracting less
                # than one health ULP can leave a strict classifier pinned on
                # the old side forever. Resolve that exact selected crossing
                # to the next representable health value once.
                health = math.nextafter(system.health, -math.inf)
            if engine_boundary is None or key != "engines":
                thresholds = (Balance.SYSTEM_HEALTH_OFFLINE,
                              Balance.SYSTEM_HEALTH_CRITICAL,
                              Balance.SYSTEM_HEALTH_DAMAGED,
                              Balance.SYSTEM_HEALTH_LIMITED)
                if key == "engines":
                    thresholds += (Balance.ENGINE_EMERGENCY_BRAKE_MIN_HEALTH,)
                for threshold in thresholds:
                    if (system.health > threshold
                            and abs(health - threshold)
                            <= 16 * math.ulp(max(1.0, system.health))):
                        health = threshold
                        break
            system.health = health
            self._apply_health_state(system, staged, events, cause="degradation")
        # Charge the regime that occupied this G interval. Endpoint wear,
        # electrical changes and repairs belong to the next interval.
        if life_support_was_offline:
            staged.ship.life_support_offline_s += dt
        else:
            staged.ship.life_support_offline_s = 0.0
        if job_interval is not None:
            self._advance_job_timers(staged, job_interval, dt)
        core_os = staged.ship.systems.get("core_os")
        if core_os and core_os.state == SystemState.OFFLINE:
            events.extend(self._apply_critical_system_consequences(
                staged, 0.0, report_grace_start=False))
            self._update_alert_timers(staged.events, dt)
            for event in events:
                if not any(event is prior for prior in staged.events.recent):
                    self._record_event(staged.events, event)
            if not _staged:
                self._commit_physical_state(target, staged)
            return events
        if prepared_job_interval is None and job_interval is not None:
            finished, _ = self._resolve_job_interval(
                staged, job_interval, revalidate_drone_reserve=True,
                stop_on_core_shutdown=True)
            events.extend(finished)
            events.extend(self._update_drone_battery_alerts(staged))
            core_os = staged.ship.systems.get("core_os")
            if core_os and core_os.state == SystemState.OFFLINE:
                events.extend(self._apply_critical_system_consequences(
                    staged, 0.0, report_grace_start=False))
                self._update_alert_timers(staged.events, dt)
                for event in events:
                    if not any(event is prior for prior in staged.events.recent):
                        self._record_event(staged.events, event)
                if not _staged:
                    self._commit_physical_state(target, staged)
                return events
        if prepared_job_interval is None:
            events.extend(self._settle_physical_survival_instant(staged))
            if staged.os.terminal_lock:
                self._update_alert_timers(staged.events, dt)
                for event in events:
                    if not any(event is prior for prior in staged.events.recent):
                        self._record_event(staged.events, event)
                if not _staged:
                    self._commit_physical_state(target, staged)
                return events
        if prepared_job_interval is None:
            run_lore_scheduler_tick(staged)
        internal = internal_radiation_rate(staged.ship.radiation_env_rad_per_s,
                                           staged.ship.hull_integrity)
        events.extend(self._update_ship_radiation_level_alerts(
            staged, staged.ship.radiation_env_rad_per_s, internal))
        events.extend(self._update_alerts(staged, after.load_kw, after.generation_kw,
                                          staged.ship.power.power_quality))
        active_after = staged.ship.physical_transit
        assert active_after is not None
        electrical_propulsion_loss = any(
            (event.data.get("cause") == "load_shed"
             and event.source.id in {"engines", "power_core", "energy_distribution"})
            or (event.source.id in {"power_core", "energy_distribution"}
                and event.data.get("to") == "offline")
            for event in events)
        if ((physical.intent == "brake" or
             physical.intent == "accelerate" and nominal is not None)
                and inertia is None
                and end.beta > 0 and active_after.pending_transition is None
                and not self._physical_propulsion_available(staged, physical.intent)):
            if recovery is not None:
                events.extend(self._interrupt_recovery(
                    staged, "electrical" if electrical_propulsion_loss else "operational"))
            elif (physical.intent == "accelerate"
                  and self._physical_propulsion_available(staged, "brake")
                  and active_after.nominal_plan is not None):
                paid = active_after.nominal_plan
                staged.ship.physical_transit = replace(
                    active_after, pending_transition="safety_brake", replan_required=True,
                    nominal_plan=replace(paid, invalidated=True))
            else:
                paid = active_after.nominal_plan
                staged.ship.physical_transit = replace(
                    active_after, pending_transition="inertia", replan_required=True,
                    nominal_plan=replace(paid, invalidated=True) if paid is not None else None,
                )
                events.append(self._make_event(
                    staged, EventType.PROPULSION_LOST, Severity.CRITICAL,
                    SourceRef(kind="ship", id=staged.ship.ship_id),
                    ("Propulsion lost during acceleration; continuing by inertia; arrival plan invalidated"
                     if physical.intent == "accelerate" else
                     "Braking propulsion lost; continuing by inertia; arrival plan invalidated"),
                    data={"cause": "electrical" if electrical_propulsion_loss else "operational",
                          "destination_id": physical.original_destination_id,
                          "phase": "safety_brake" if substitution is not None else physical.intent},
                ))
        if (recovery is not None and physical.intent == "coast" and end.beta > 0
                and active_after.pending_transition is None
                and not self._recovery_braking_capable(staged, recovery)):
            events.extend(self._interrupt_recovery(
                staged, "electrical" if electrical_propulsion_loss else "operational"))
        if inertia is not None and end.beta > 0:
            route_remaining_before = route_m - now.distance_m
            route_remaining_after = route_m - end.distance_m
            stopping_m = braking_profile(
                end.beta, inertia.braking_ceiling_m_s2).distance_m
            diagnostic_resolution_m = 4 * math.ulp(max(route_m, stopping_m))
            if (route_remaining_before + diagnostic_resolution_m >= stopping_m
                    and route_remaining_after < stopping_m - diagnostic_resolution_m):
                interrupted_acceleration = inertia.interrupted_segment.proper_acceleration_m_s2 > 0
                events.append(self._make_event(
                    staged, EventType.BRAKING_DISTANCE_INSUFFICIENT, Severity.CRITICAL,
                    SourceRef(kind="ship", id=staged.ship.ship_id),
                    ("Even immediate braking at the paid maneuver's thrust cannot stop at the destination"
                     if interrupted_acceleration else
                     "Even immediate restoration of the previous braking capability cannot stop at the destination"),
                    data={"destination_id": physical.original_destination_id,
                          "phase": "accelerate" if interrupted_acceleration else "brake"},
                ))
        crossed_destination = now.distance_m < route_m <= end.distance_m
        recovered_overshoot = (recovery is not None and crossed_destination
                               and sample_segment(
                                   recovery.segments[-1],
                                   recovery.segments[-1].duration_galactic_s,
                               ).distance_m > route_m + self._nominal_distance_tolerance(route_m))
        if (crossed_destination and inertia is not None and end.beta > 0) or recovered_overshoot:
            events.append(self._make_event(
                staged, EventType.DESTINATION_OVERSHOT, Severity.CRITICAL,
                SourceRef(kind="ship", id=staged.ship.ship_id),
                ("Destination passed at positive speed; recovered braking continues"
                 if recovered_overshoot else
                 "Destination passed at positive speed; inertial travel continues"),
                data={"destination_id": physical.original_destination_id,
                      "phase": "recovered_brake" if recovered_overshoot else "inertia"},
            ))
        if prepared_job_interval is None:
            from retorno.core.structural_recovery import advance_recovery_plans
            advance_recovery_plans(staged)
            events.extend(retry_radio_opportunities(staged))
        for event in events:
            if not any(event is prior for prior in staged.events.recent):
                self._record_event(staged.events, event)
        self._update_alert_timers(staged.events, dt)
        if not _staged:
            self._commit_physical_state(target, staged)
        return events

    @staticmethod
    def _commit_physical_state(state: GameState, staged: GameState) -> None:
        """Publish a completed transaction without replacing shared state owners.

        The root and its immediate slotted components are stable references for
        GameLoop and consumers. Their fields may take staged values only here.
        """
        owners = tuple((getattr(state, spec.name), getattr(staged, spec.name))
                       for spec in fields(GameState))
        originals = tuple((owner, tuple((spec.name, getattr(owner, spec.name))
                                         for spec in fields(owner)))
                          for owner, _ in owners)
        try:
            for owner, source in owners:
                for spec in fields(owner):
                    setattr(owner, spec.name, getattr(source, spec.name))
        except Exception:
            for owner, values in reversed(originals):
                for name, value in values:
                    setattr(owner, name, value)
            raise

    def _tick_interval(self, state: GameState, dt: float) -> list[Event]:
        """Historical ordinary call order; B2 will select and commit causal legs."""
        if dt <= 0:
            return []
        repair_start = self._passive_repair_context(state)
        moving_dt, moving_dt_ship, dt_ship = self._advance_ordinary_clocks(state, dt)
        events: list[Event] = []
        integrated_transit_power, transit_wear_sample = (
            self._integrate_ordinary_pre_arrival_power(
                state, moving_dt, moving_dt_ship, events))
        arrived_this_tick = self._resolve_ordinary_arrival(state, events)
        self._run_ordinary_pre_power_opportunities(state, dt, arrived_this_tick, events)
        p_load, p_gen, power_quality = self._integrate_ordinary_duration_stage(
            state, dt, moving_dt, moving_dt_ship, dt_ship, integrated_transit_power,
            transit_wear_sample, repair_start, events)
        self._finish_ordinary_outer_call(
            state, dt, p_load, p_gen, power_quality, events)
        return events

    def _advance_ordinary_clocks(
        self, state: GameState, dt: float,
    ) -> tuple[float, float, float]:
        """Advance G/P/B once, using the pre-arrival transit state."""
        # Integrate clocks from the initial transit state, before arrival changes it.
        # Electricity and ordinary ship wear use proper time; other consumers
        # retain their existing galactic interval.
        moving_dt = 0.0
        beta = 0.0
        if state.ship.in_transit:
            moving_dt = min(dt, max(0.0, state.ship.arrival_t - state.clock.t))
            if moving_dt > 0.0:
                beta = (Balance.LOCAL_TRAVEL_SPEED_KM_S / SPEED_OF_LIGHT_KM_S
                        if state.ship.last_travel_is_local
                        else state.ship.transit_speed_ly_per_year)
        moving_dt_ship = proper_time_interval(moving_dt, beta)
        dt_ship = moving_dt_ship + proper_time_interval(dt - moving_dt, 0.0)
        dt_bio = biological_time_interval(dt_ship, state.ship.is_hibernating)

        state.clock.last_dt = dt
        state.clock.t += dt
        state.clock.ship_elapsed_s += dt_ship
        state.clock.bio_elapsed_s += dt_bio

        return moving_dt, moving_dt_ship, dt_ship

    def _integrate_ordinary_pre_arrival_power(
        self, state: GameState, moving_dt: float, moving_dt_ship: float,
        events: list[Event],
    ) -> tuple[bool, tuple | None]:
        """Account in-flight power before arrival; defer its wear to the old stage."""
        # Update effective generation based on power_core state.
        state.ship.power.p_gen_kw = self._compute_p_gen(state)

        # At arrival, first account for the in-flight electrical state. Running
        # the whole tick twice would also run jobs/narrative/radio twice. Instead
        # the electrical integrator supplies both legs; wear retains their samples
        # until its existing update stage.
        integrated_transit_power = moving_dt > 0.0 and state.clock.t >= state.ship.arrival_t
        transit_wear_sample = None
        if integrated_transit_power:
            events.extend(self._enforce_distribution_collapse(state))
            events.extend(self._integrate_power_interval(state, moving_dt_ship))
            # Keep this segment's electrical/operating conditions. Apply wear
            # at its original tick stage, so jobs and electrical integration
            # are not rerun or reordered. Radiation remains a point sample;
            # at arrival the existing interpolation already reaches its endpoint.
            moving_env_rad = self._compute_env_radiation_rad_per_s(state)
            transit_wear_sample = (
                state.ship.power.power_quality,
                (state.ship.power.brownout
                 and state.ship.power.brownout_sustained_s >= Balance.BROWNOUT_SUSTAINED_AFTER_S),
                state.ship.op_mode,
                moving_env_rad,
                self._compute_internal_radiation_rad_per_s(state, moving_env_rad),
            )

        return integrated_transit_power, transit_wear_sample

    def _resolve_ordinary_arrival(
        self, state: GameState, events: list[Event],
    ) -> bool:
        """Apply the legacy arrival transition before jobs and lore."""
        arrived_this_tick = False
        if state.ship.in_transit and state.clock.t >= state.ship.arrival_t:
            arrival_from = state.ship.transit_from
            state.ship.in_transit = False
            state.ship.current_node_id = state.ship.transit_to or state.ship.current_node_id
            state.world.current_node_id = state.ship.current_node_id
            state.ship.docked_node_id = None
            node = state.world.space.nodes.get(state.world.current_node_id)
            if node:
                state.world.current_pos_ly = (node.x_ly, node.y_ly, node.z_ly)
                if node.kind != "transit":
                    state.world.visited_nodes.add(node.node_id)
                    close_window_on_orbit_entry(state, node.node_id)
                    if state.ship.transit_to == node.node_id == "HARBOR_12" and not state.meta.prologue_complete:
                        state.meta.prologue_complete = True
            events.extend(self._clear_tmp_node(state))
            self._drop_initial_unknown_node(state)
            events.append(
                self._make_event(
                    state,
                    EventType.ARRIVED,
                    Severity.INFO,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Arrived at {state.ship.current_node_id}",
                    data={
                        "from": arrival_from,
                        "to": state.ship.transit_to,
                        "distance_ly": state.ship.last_travel_distance_ly,
                    },
                )
            )
            arrived_this_tick = True

        return arrived_this_tick

    def _run_ordinary_pre_power_opportunities(
        self, state: GameState, dt: float, arrived_this_tick: bool,
        events: list[Event],
    ) -> None:
        """Run the historical once-per-outer-call jobs/lore stage."""
        events.extend(self._update_drone_battery_alerts(state))
        events.extend(self._process_jobs(state, dt))
        run_lore_scheduler_tick(state)
        if arrived_this_tick:
            events.extend(ensure_exploration_recovery(state, "arrival"))

    def _integrate_ordinary_duration_stage(
        self, state: GameState, dt: float, moving_dt: float,
        moving_dt_ship: float, dt_ship: float, integrated_transit_power: bool,
        transit_wear_sample: tuple | None, repair_start: _PassiveRepairContext,
        events: list[Event],
    ) -> tuple[float, float, float]:
        """Run power, wear and maintenance in their current post-job order.

        Some callees also settle threshold effects; B2 must audit them before
        invoking this stage per causal leg.
        """
        events.extend(self._enforce_distribution_collapse(state))

        # Electricity's existing arrival segments also supply the wear intervals.
        # Jobs and narrative retain one galactic interval and their call order.
        electrical_dt = dt - moving_dt if integrated_transit_power else dt_ship
        if integrated_transit_power:
            state.ship.power.p_gen_kw = self._compute_p_gen(state)
        events.extend(self._integrate_power_interval(state, electrical_dt))
        p_load = state.ship.power.p_load_kw
        p_gen = state.ship.power.p_gen_kw
        power_quality = state.ship.power.power_quality
        brownout_sustained = (
            state.ship.power.brownout
            and state.ship.power.brownout_sustained_s >= Balance.BROWNOUT_SUSTAINED_AFTER_S
        )
        env_rad = self._compute_env_radiation_rad_per_s(state)
        state.ship.radiation_env_rad_per_s = env_rad
        internal_rad = self._compute_internal_radiation_rad_per_s(state, env_rad)
        events.extend(self._update_ship_radiation_level_alerts(state, env_rad, internal_rad))
        if transit_wear_sample is not None:
            moving_q, moving_brownout, moving_mode, moving_env_rad, moving_internal_rad = transit_wear_sample
            self._apply_hull_degradation(state, moving_dt_ship, moving_env_rad, in_transit=True)
            events.extend(self._apply_degradation(
                state, moving_dt_ship, moving_q, moving_brownout, moving_internal_rad,
                in_transit=True, op_mode=moving_mode,
            ))
        if electrical_dt > 0.0:
            self._apply_hull_degradation(state, electrical_dt, env_rad)
            events.extend(self._apply_degradation(state, electrical_dt, power_quality, brownout_sustained, internal_rad))
        self._apply_radiation(state, dt, env_rad)
        self._update_drone_maintenance(
            state, dt, repair_proper_dt=dt_ship, repair_start=repair_start)
        events.extend(self._update_drone_radiation_level_alerts(state))
        events.extend(self._update_drone_battery_alerts(state))

        return p_load, p_gen, power_quality

    def _integrate_ordinary_causal_duration_stage(
        self, state: GameState, dt: float, dt_ship: float,
        repair_start: _PassiveRepairContext, events: list[Event], *,
        battery_empty_cut: bool, timed_shed_cut: bool,
        health_cut_ids: frozenset[str],
    ) -> tuple[float, float, float, tuple, tuple, tuple]:
        """Price one selected causal leg before its terminal power regulation.

        The productive electricity integrator still owns energy, charging,
        timers and shedding. Its terminal state cannot price preceding wear.
        """
        events.extend(self._enforce_distribution_collapse(state))
        state.ship.power.p_gen_kw = self._compute_p_gen(state)
        snapshot = capture_power_snapshot(
            state, state.ship.power.p_gen_kw, self._compute_load_kw(state))
        profile, segment = self._ordinary_causal_radiation_geometry(
            state, state.clock.t - dt, dt)
        env_rad = profile.end_rad_per_s
        exposure = integrate_segment_radiation(
            profile, segment, 0.0, dt, state.ship.hull_integrity,
            in_transit=state.ship.in_transit,
            hibernating=state.ship.is_hibernating,
            god_active=state.os.god_active)
        if not math.isclose(exposure.proper_s, dt_ship, rel_tol=1e-12, abs_tol=1e-12):
            raise OrdinaryCausalBlocked("ordinary exposure and proper clock disagree")
        quality_integral = integrate_quality(snapshot, exposure.proper_s)
        brownout_sustained = (snapshot.brownout and
            snapshot.brownout_sustained_s >= Balance.BROWNOUT_SUSTAINED_AFTER_S)
        wear = {key: integrated_system_wear(
            system, exposure, quality_integral.quality_proper_s,
            in_transit=state.ship.in_transit, op_mode=state.ship.op_mode,
            brownout_sustained=brownout_sustained, god_active=state.os.god_active)
            for key, system in state.ship.systems.items()}
        before_power = tuple((key, system.state, system.forced_offline)
                             for key, system in state.ship.systems.items())
        events.extend(self._integrate_power_interval(
            state, dt_ship, defer_terminal_shed=timed_shed_cut,
            causal_regulation=True))
        if battery_empty_cut and not snapshot.brownout and state.ship.power.brownout:
            # The productive slice samples brownout after updating energy.
            # A deficit born exactly at the selected empty-battery endpoint
            # has occupied zero seconds of the preceding causal leg.
            state.ship.power.brownout_sustained_s = 0.0
        after_continuous = tuple((key, system.state, system.forced_offline)
                                 for key, system in state.ship.systems.items())
        if before_power != after_continuous:
            raise OrdinaryCausalBlocked("system operating state changed inside an ordinary leg")
        after_snapshot = capture_power_snapshot(
            state, self._compute_p_gen(state), self._compute_load_kw(state))
        if "battery_energy_changed_unexpectedly" in invalidation_reasons(
                snapshot, after_snapshot, elapsed_proper_s=dt_ship):
            raise OrdinaryCausalBlocked("ordinary electrical energy disagrees with its selected interval")
        # Drone maintenance belongs to the pre-transition bay and drone
        # regime. Endpoint health changes and electrical shedding must not
        # withdraw repair or decontamination earned during this interval.
        self._update_drone_maintenance(
            state, dt, repair_proper_dt=dt_ship, repair_start=repair_start)
        self._apply_radiation(state, dt, exposure.environmental_galactic_rad / dt)
        events.extend(self._update_drone_radiation_level_alerts(state))
        state.ship.radiation_env_rad_per_s = env_rad
        state.ship.hull_integrity = exposure.hull_end
        internal_rad = self._compute_internal_radiation_rad_per_s(state, env_rad)
        events.extend(self._update_ship_radiation_level_alerts(state, env_rad, internal_rad))
        if not state.os.god_active:
            for key, system in state.ship.systems.items():
                system.health = max(0.0, system.health - wear[key])
                self._apply_health_state(system, state, events, cause="degradation")
        after_wear = tuple((key, system.state, system.forced_offline)
                           for key, system in state.ship.systems.items())
        if any(before != after and before[0] not in health_cut_ids
               for before, after in zip(after_continuous, after_wear)):
            raise OrdinaryCausalBlocked("system operating state changed inside an ordinary leg")
        if timed_shed_cut or health_cut_ids:
            # Health changes and selected shedding are regulated only after
            # their preceding energy and wear have been accounted for.
            events.extend(self._enforce_distribution_collapse(state))
            state.ship.power.p_gen_kw = self._compute_p_gen(state)
            events.extend(self._integrate_power_interval(
                state, 0.0, causal_regulation=True))
        after_power = tuple((key, system.state, system.forced_offline)
                            for key, system in state.ship.systems.items())
        return (state.ship.power.p_load_kw, state.ship.power.p_gen_kw,
                state.ship.power.power_quality, before_power, after_wear,
                after_power)

    def _finish_ordinary_outer_call(
        self, state: GameState, dt: float, p_load: float, p_gen: float,
        power_quality: float, events: list[Event],
    ) -> None:
        """Run current endpoint checks and once-per-call opportunities."""
        events.extend(self._apply_critical_system_consequences(state, dt))
        events.extend(self._update_alerts(state, p_load, p_gen, power_quality))
        from retorno.core.structural_recovery import advance_recovery_plans
        advance_recovery_plans(state)
        events.extend(retry_radio_opportunities(state))

        for event in events:
            self._record_event(state.events, event)

        self._update_alert_timers(state.events, dt)

    def apply_action(self, state: GameState, action: Action) -> list[Event]:
        if isinstance(action, Status):
            return []

        if isinstance(action, Diag):
            return []

        if state.ship.physical_transit is not None and isinstance(action, (Travel, RouteSolve, Dock, Scan, TravelAbort)):
            event = self._make_event(
                state, EventType.BOOT_BLOCKED, Severity.WARN,
                SourceRef(kind="ship", id=state.ship.ship_id),
                "Navigation blocked: ship already moving",
                data={"message_key": "boot_blocked", "reason": "physical_in_transit"},
            )
            self._record_event(state.events, event)
            return [event]

        physical = state.ship.physical_transit
        if (physical is not None and physical.nominal_plan is not None
                and not physical.nominal_plan.invalidated
                and physical.recovery_execution is None
                and physical.nominal_braking_substitution is None
                and isinstance(action, (Install, CargoAudit, AuthRecover))):
            return [self._power_blocked_event(
                state, "Operation needs physical job coordination not yet available",
                "physical_jobs_unsupported")]

        blocked = self._check_power_action_block(state, action)
        if blocked:
            return [blocked]

        if isinstance(action, EngineSpeed):
            maximum = state.ship.maximum_cruise_speed()
            data = {"target": action.target, "maximum": maximum}
            if state.ship.in_transit or state.ship.physical_transit is not None:
                reason = "engine_speed_in_transit"
            elif action.target is not None and action.target not in Balance.ENGINE_SPEED_FUEL_MULTIPLIERS:
                reason = "engine_speed_invalid"
            elif action.target is not None and action.target > maximum:
                reason = "engine_speed_exceeds_max"
            else:
                state.ship.target_cruise_speed = action.target
                event = self._make_event(
                    state, EventType.ENGINE_SPEED_SET, Severity.INFO,
                    SourceRef(kind="ship_system", id="engines"), "Engine target speed set",
                    data={**data, "target": "max" if action.target is None else str(action.target) + "c"},
                )
                self._record_event(state.events, event)
                return [event]
            return [self._power_blocked_event(state, "Engine speed selection blocked", reason, data)]

        if isinstance(action, Travel):
            if state.ship.in_transit:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    "Travel blocked: ship already in transit",
                    data={"message_key": "boot_blocked", "reason": "in_transit"},
                )
                self._record_event(state.events, event)
                return [event]
            if state.ship.docked_node_id:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    "Travel blocked: ship is docked. Undock before starting travel.",
                    data={"message_key": "boot_blocked", "reason": "ship_docked", "node_id": state.ship.docked_node_id},
                )
                self._record_event(state.events, event)
                return [event]
            target = state.world.space.nodes.get(action.node_id)
            if not target:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=action.node_id),
                    f"Travel blocked: node {action.node_id} not found",
                    data={"message_key": "boot_blocked", "reason": "node_missing", "node_id": action.node_id},
                )
                self._record_event(state.events, event)
                return [event]
            known = state.world.known_nodes if hasattr(state.world, "known_nodes") else state.world.known_contacts
            intel = state.world.known_intel if hasattr(state.world, "known_intel") else {}
            if action.node_id not in known and action.node_id not in intel:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=action.node_id),
                    f"Route solve blocked: unknown contact {action.node_id}",
                    data={"message_key": "boot_blocked", "reason": "unknown_contact", "node_id": action.node_id},
                )
                self._record_event(state.events, event)
                return [event]
            current_id = state.world.current_node_id
            if action.node_id == current_id:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    "Travel blocked: already at destination",
                    data={"message_key": "boot_blocked", "reason": "already_at_target", "node_id": action.node_id},
                )
                self._record_event(state.events, event)
                return [event]
            known = state.world.known_nodes if hasattr(state.world, "known_nodes") else state.world.known_contacts
            intel = state.world.known_intel if hasattr(state.world, "known_intel") else {}
            if action.node_id not in known and action.node_id not in intel:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=action.node_id),
                    f"Travel blocked: unknown destination {action.node_id}",
                    data={"message_key": "boot_blocked", "reason": "unknown_contact", "node_id": action.node_id},
                )
                self._record_event(state.events, event)
                return [event]
            links = state.world.known_links.get(current_id, set()) if hasattr(state.world, "known_links") else set()
            if action.node_id not in links:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=action.node_id),
                    f"Travel blocked: no known route to {action.node_id}",
                    data={"message_key": "boot_blocked", "reason": "no_route", "node_id": action.node_id},
                )
                self._record_event(state.events, event)
                return [event]
            distance_ly = distance_between_nodes_ly(state.world, current_id, action.node_id)
            if distance_ly is None:
                event = self._make_event(
                    state, EventType.BOOT_BLOCKED, Severity.WARN,
                    SourceRef(kind="world", id=current_id),
                    f"Travel blocked: node {current_id} not found",
                    data={"message_key": "boot_blocked", "reason": "node_missing", "node_id": current_id},
                )
                self._record_event(state.events, event)
                return [event]
            if not is_hop_within_cap(state.world, current_id, action.node_id):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=action.node_id),
                    f"Travel blocked: route hop exceeds cap ({distance_ly:.2f}ly > {Balance.MAX_ROUTE_HOP_LY:.1f}ly)",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "hop_cap_exceeded",
                        "node_id": action.node_id,
                        "distance_ly": distance_ly,
                        "max_hop_ly": float(Balance.MAX_ROUTE_HOP_LY),
                    },
                )
                self._record_event(state.events, event)
                return [event]
            is_local = self._is_local_hop(state, current_id, action.node_id, distance_ly)
            speed = state.ship.effective_cruise_speed()
            if (state.ship.engine_operating_state() in {SystemState.OFFLINE, SystemState.CRITICAL}
                    or (not is_local and state.ship.maximum_cruise_speed() <= 0.0)):
                event = self._make_event(
                    state, EventType.BOOT_BLOCKED, Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    "Travel blocked: engines unavailable",
                    data={"message_key": "boot_blocked", "reason": "engines_unavailable"},
                )
                self._record_event(state.events, event)
                return [event]
            if not is_local and speed <= 0.0:
                return [self._power_blocked_event(
                    state, "Travel blocked: selected speed exceeds current capability",
                    "engine_speed_exceeds_max",
                    {"target": state.ship.target_cruise_speed, "maximum": state.ship.maximum_cruise_speed()},
                )]
            # Validate and price before mutating even the local range cache.
            fuel_cost = 0.0 if is_local else self.engine_fuel_cost(state, distance_ly, speed)
            if (not math.isfinite(state.ship.antimatter_capsules)
                    or state.ship.antimatter_capsules < fuel_cost):
                event = self._make_event(
                    state, EventType.BOOT_BLOCKED, Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    "Travel blocked: insufficient antimatter",
                    data={"message_key": "boot_blocked", "reason": "insufficient_antimatter",
                          "fuel_cost": fuel_cost, "fuel_available": state.ship.antimatter_capsules},
                )
                self._record_event(state.events, event)
                return [event]
            if not is_local:
                # The nominal preparator owns both the trajectory and its one debit.
                # Stage the public metadata and profile with it as a single action.
                staged = deepcopy(state)
                try:
                    physical = self.prepare_nominal_physical_travel(staged, action.node_id)
                except (ValueError, RuntimeError) as exc:
                    reason = ("engines_unavailable" if "propulsion" in str(exc) or "acceleration capacity" in str(exc)
                              else "physical_departure_unavailable")
                    return [self._power_blocked_event(state, "Physical departure blocked", reason,
                                                      {"detail": str(exc)})]
                nominal = physical.nominal_plan
                assert nominal is not None
                staged.ship.transit_to = action.node_id
                staged.ship.transit_start_t = staged.clock.t
                staged.ship.last_travel_distance_ly = distance_ly
                staged.ship.last_travel_distance_km = 0.0
                staged.ship.last_travel_is_local = False
                staged.ship.transit_prev_op_mode = staged.ship.op_mode
                staged.ship.transit_prev_op_mode_source = staged.ship.op_mode_source
                events: list[Event] = []
                if not action.no_cruise:
                    staged.ship.op_mode = "CRUISE"
                    staged.ship.op_mode_source = "auto"
                    for sid in ("sensors", "data_core", "drone_bay"):
                        system = staged.ship.systems.get(sid)
                        if system is None:
                            continue
                        old_state = system.state
                        system.forced_offline = True
                        if old_state != SystemState.OFFLINE:
                            system.state = SystemState.OFFLINE
                            if system.service:
                                system.service.is_running = False
                            self._record_event(staged.events, self._make_event(
                                staged, EventType.SYSTEM_STATE_CHANGED, Severity.WARN,
                                SourceRef(kind="ship_system", id=system.system_id),
                                f"Power plan cruise: {sid} -> OFFLINE",
                                data={"from": old_state.value, "to": system.state.value,
                                      "cause": "manual_shed"}))
                    message_key = "travel_profile_auto"
                else:
                    message_key = "travel_profile_manual"
                profile_event = self._make_event(
                    staged, EventType.TRAVEL_PROFILE_SET,
                    Severity.INFO if not action.no_cruise else Severity.WARN,
                    SourceRef(kind="ship", id=staged.ship.ship_id),
                    "Travel profile selected", data={"message_key": message_key})
                self._record_event(staged.events, profile_event)
                events.append(profile_event)
                travel_event = self._make_event(
                    staged, EventType.TRAVEL_STARTED, Severity.INFO,
                    SourceRef(kind="ship", id=staged.ship.ship_id),
                    f"Physical travel started to {action.node_id}",
                    data={"from": current_id, "to": action.node_id,
                          "distance_ly": distance_ly, "physical": True, "local": False,
                          "target_beta": nominal.profile.target_beta,
                          "peak_beta": nominal.profile.peak_beta,
                          "eta_s": nominal.profile.total_galactic_s,
                          "proper_s": nominal.profile.total_proper_s,
                          "eta_years": nominal.profile.total_galactic_s / Balance.YEAR_S,
                          "fuel_cost": nominal.capsules_paid,
                          "fuel_remaining": staged.ship.antimatter_capsules})
                self._record_event(staged.events, travel_event)
                events.append(travel_event)
                # Check the current electrical/spatial regime on an isolated
                # one-second probe before publishing a prepaid departure.
                probe = deepcopy(staged)
                try:
                    probe_horizon = min(1.0, nominal.segments[0].duration_galactic_s)
                    self.tick(probe, self.next_physical_step(probe, probe_horizon))
                except RuntimeError as exc:
                    if str(exc) not in self._EXPECTED_PHYSICAL_LIMIT_REASONS:
                        raise
                    return [self._power_blocked_event(
                        state, "Physical departure blocked by an unsupported causal regime",
                        "physical_departure_unavailable", {"detail": str(exc)})]
                self._commit_physical_state(state, staged)
                return events
            fine_km = state.world.fine_ranges_km.get(action.node_id)
            same_sector = False
            from_node = state.world.space.nodes.get(current_id)
            to_node = state.world.space.nodes.get(action.node_id)
            if from_node and to_node:
                same_sector = sector_id_for_pos(from_node.x_ly, from_node.y_ly, from_node.z_ly) == sector_id_for_pos(
                    to_node.x_ly, to_node.y_ly, to_node.z_ly
                )
                if fine_km is None and same_sector and distance_ly <= Balance.LOCAL_TRAVEL_RADIUS_LY:
                    fine_km = self._compute_fine_range_km(state, current_id, action.node_id)
                    state.world.fine_ranges_km[action.node_id] = fine_km
            if is_local:
                travel_s = fine_km / max(0.1, Balance.LOCAL_TRAVEL_SPEED_KM_S)
                years = travel_s / Balance.YEAR_S if Balance.YEAR_S else 0.0
            else:
                years = distance_ly / speed
                travel_s = years * Balance.YEAR_S
            state.ship.antimatter_capsules -= fuel_cost
            state.ship.in_transit = True
            state.ship.transit_from = current_id
            state.ship.transit_to = action.node_id
            state.ship.arrival_t = state.clock.t + travel_s
            state.ship.transit_start_t = state.clock.t
            state.ship.transit_speed_ly_per_year = 0.0 if is_local else speed
            state.ship.last_travel_distance_ly = distance_ly
            state.ship.last_travel_distance_km = fine_km or 0.0
            state.ship.last_travel_is_local = is_local
            state.ship.transit_prev_op_mode = state.ship.op_mode
            state.ship.transit_prev_op_mode_source = state.ship.op_mode_source
            state.ship.docked_node_id = None
            if hasattr(state.world, "known_nodes"):
                state.world.known_nodes.add(action.node_id)
            state.world.known_contacts.add(action.node_id)
            events: list[Event] = []
            if not action.no_cruise:
                state.ship.op_mode = "CRUISE"
                state.ship.op_mode_source = "auto"
                # Apply the cruise power plan behavior (auto-shed systems).
                targets = ["sensors", "data_core", "drone_bay"]
                for sid in targets:
                    sys = state.ship.systems.get(sid)
                    if not sys:
                        continue
                    old_state = sys.state
                    sys.forced_offline = True
                    if sys.state != SystemState.OFFLINE:
                        sys.state = SystemState.OFFLINE
                        if sys.service:
                            sys.service.is_running = False
                        self._record_event(
                            state.events,
                            self._make_event(
                                state,
                                EventType.SYSTEM_STATE_CHANGED,
                                Severity.WARN,
                                SourceRef(kind="ship_system", id=sys.system_id),
                                f"Power plan cruise: {sys.system_id} -> OFFLINE",
                                data={"from": old_state.value, "to": sys.state.value, "cause": "manual_shed"},
                            ),
                        )
                profile = self._make_event(
                    state,
                    EventType.TRAVEL_PROFILE_SET,
                    Severity.INFO,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    "Travel profile set: CRUISE (auto). Use 'nav --no-cruise <dest>' to override.",
                    data={"message_key": "travel_profile_auto"},
                )
                self._record_event(state.events, profile)
                events.append(profile)
            else:
                warn = self._make_event(
                    state,
                    EventType.TRAVEL_PROFILE_SET,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    "Travel override: CRUISE disabled. Increased wear expected.",
                    data={"message_key": "travel_profile_manual"},
                )
                self._record_event(state.events, warn)
                events.append(warn)
                if state.ship.op_mode != "CRUISE" and years > Balance.TRANSIT_WARN_YEARS:
                    warn2 = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="ship", id=state.ship.ship_id),
                        "Travel initiated in NORMAL mode. Consider CRUISE for long trips.",
                        data={"message_key": "travel_warn", "mode": state.ship.op_mode, "eta_years": years},
                    )
                    self._record_event(state.events, warn2)
                    events.append(warn2)
            event = self._make_event(
                state,
                EventType.TRAVEL_STARTED,
                Severity.INFO,
                SourceRef(kind="ship", id=state.ship.ship_id),
                f"Travel started to {action.node_id} ETA {years:.2f}y",
                data={
                    "from": current_id,
                    "to": action.node_id,
                    "distance_ly": distance_ly,
                    "eta_years": years,
                    "arrival_t": state.ship.arrival_t,
                    "local": is_local,
                    "distance_km": fine_km,
                    "eta_s": travel_s,
                    "speed_ly_per_year": state.ship.transit_speed_ly_per_year,
                    "fuel_cost": fuel_cost,
                    "fuel_remaining": state.ship.antimatter_capsules,
                },
            )
            self._record_event(state.events, event)
            events.append(event)
            return events

        if isinstance(action, TravelAbort):
            if not state.ship.in_transit:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    "Travel abort blocked: not in transit",
                    data={"message_key": "boot_blocked", "reason": "not_in_transit"},
                )
                self._record_event(state.events, event)
                return [event]
            from_id = state.ship.transit_from
            to_id = state.ship.transit_to
            start_t = state.ship.transit_start_t
            end_t = state.ship.arrival_t
            if end_t > start_t:
                progress = self._clamp((state.clock.t - start_t) / (end_t - start_t))
            else:
                progress = 0.0
            from_node = state.world.space.nodes.get(from_id)
            to_node = state.world.space.nodes.get(to_id)
            if from_node and to_node:
                x = from_node.x_ly + (to_node.x_ly - from_node.x_ly) * progress
                y = from_node.y_ly + (to_node.y_ly - from_node.y_ly) * progress
                z = from_node.z_ly + (to_node.z_ly - from_node.z_ly) * progress
            else:
                x, y, z = state.world.current_pos_ly

            transit_env_rad = self._compute_env_radiation_rad_per_s(state)
            cleanup_events = self._clear_tmp_node(state)
            for cleanup_event in cleanup_events:
                self._record_event(state.events, cleanup_event)
            rng = self._rng(state)
            tmp_id = f"NAV_PT_{rng.getrandbits(16):04X}"
            while tmp_id in state.world.space.nodes or tmp_id == from_id:
                tmp_id = f"NAV_PT_{rng.getrandbits(16):04X}"
            tmp_node = SpaceNode(
                node_id=tmp_id,
                name="Nav Point",
                kind="transit",
                radiation_rad_per_s=max(Balance.PROCEDURAL_RAD_MIN, transit_env_rad),
                x_ly=x,
                y_ly=y,
                z_ly=z,
            )
            state.world.space.nodes[tmp_id] = tmp_node
            state.world.current_node_id = tmp_id
            state.ship.current_node_id = tmp_id
            state.world.current_pos_ly = (x, y, z)
            state.world.active_tmp_node_id = tmp_id
            # Repeated aborts replace the old waypoint. Its deleted id remains
            # historical in the event, not an operational endpoint.
            state.world.active_tmp_from = from_id if from_id in state.world.space.nodes else None
            state.world.active_tmp_to = to_id if to_id in state.world.space.nodes else None
            state.world.active_tmp_progress = progress
            state.ship.docked_node_id = None
            if from_id:
                add_known_link(state.world, tmp_id, from_id, bidirectional=True)
            if to_id:
                add_known_link(state.world, tmp_id, to_id, bidirectional=True)
            state.ship.in_transit = False
            state.ship.arrival_t = 0.0
            state.ship.transit_to = ""
            state.ship.transit_from = ""
            state.ship.transit_start_t = 0.0
            if state.ship.transit_prev_op_mode:
                state.ship.op_mode = state.ship.transit_prev_op_mode
                state.ship.op_mode_source = state.ship.transit_prev_op_mode_source or "manual"
            state.ship.transit_prev_op_mode = ""
            state.ship.transit_prev_op_mode_source = ""
            event = self._make_event(
                state,
                EventType.TRAVEL_ABORTED,
                Severity.WARN,
                SourceRef(kind="ship", id=state.ship.ship_id),
                "Travel aborted",
                data={
                    "message_key": "travel_aborted",
                    "from": from_id,
                    "to": to_id,
                    "progress": progress,
                    "tmp_id": tmp_id,
                },
            )
            self._record_event(state.events, event)
            return cleanup_events + [event]

        if isinstance(action, Hibernate):
            return []

        if isinstance(action, PowerPlan):
            events: list[Event] = []
            targets = ["sensors", "data_core", "drone_bay"]
            if action.mode == "cruise":
                state.ship.op_mode = "CRUISE"
                state.ship.op_mode_source = "manual"
                for sid in targets:
                    sys = state.ship.systems.get(sid)
                    if not sys:
                        continue
                    old_state = sys.state
                    sys.forced_offline = True
                    if sys.state != SystemState.OFFLINE:
                        sys.state = SystemState.OFFLINE
                        if sys.service:
                            sys.service.is_running = False
                        events.append(
                            self._make_event(
                                state,
                                EventType.SYSTEM_STATE_CHANGED,
                                Severity.WARN,
                                SourceRef(kind="ship_system", id=sys.system_id),
                                f"Power plan cruise: {sys.system_id} -> OFFLINE",
                                data={"from": old_state.value, "to": sys.state.value, "cause": "manual_shed"},
                            )
                        )
                return events
            if action.mode == "normal":
                state.ship.op_mode = "NORMAL"
                state.ship.op_mode_source = "manual"
                for sid in targets:
                    sys = state.ship.systems.get(sid)
                    if not sys:
                        continue
                    sys.forced_offline = False
                    if sys.auto_offline_reason == "load_shed":
                        sys.auto_offline_reason = None
                for sid in targets:
                    sys = state.ship.systems.get(sid)
                    if not sys:
                        continue
                    self._apply_health_state(sys, state, events, cause="plan_normal")
                return events
            return []

        allowed_in_transit = (
            PowerShed,
            SystemOn,
            PowerPlan,
            Boot,
            DroneDeploy,
            DroneMove,
            DroneRecall,
            DroneReboot,
            Repair,
            SelfTestRepair,
            Install,
            CargoAudit,
            AuthRecover,
            JobCancel,
            RepairAutoMoveDecision,
        )
        if state.ship.operational_in_transit and not isinstance(action, allowed_in_transit):
            event = self._make_event(
                state,
                EventType.BOOT_BLOCKED,
                Severity.WARN,
                SourceRef(kind="ship", id=state.ship.ship_id),
                "Action blocked: ship in transit",
                data={"message_key": "boot_blocked", "reason": "in_transit"},
            )
            self._record_event(state.events, event)
            return [event]

        if isinstance(action, Dock):
            if action.node_id != state.world.current_node_id:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=action.node_id),
                    f"Dock blocked: not at {action.node_id}",
                    data={"message_key": "boot_blocked", "reason": "not_at_node", "node_id": action.node_id},
                )
                self._record_event(state.events, event)
                return [event]
            node = state.world.space.nodes.get(action.node_id)
            if not node:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=action.node_id),
                    f"Dock blocked: node {action.node_id} not found",
                    data={"message_key": "boot_blocked", "reason": "node_missing", "node_id": action.node_id},
                )
                self._record_event(state.events, event)
                return [event]
            if node.kind == "origin":
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=action.node_id),
                    f"Dock blocked: docking not allowed at {action.node_id}",
                    data={"message_key": "boot_blocked", "reason": "dock_not_allowed", "node_id": action.node_id},
                )
                self._record_event(state.events, event)
                return [event]
            known = state.world.known_nodes if hasattr(state.world, "known_nodes") else state.world.known_contacts
            intel = state.world.known_intel if hasattr(state.world, "known_intel") else {}
            if action.node_id != state.world.current_node_id and action.node_id not in known and action.node_id not in intel:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=action.node_id),
                    f"Dock blocked: unknown contact {action.node_id}",
                    data={"message_key": "boot_blocked", "reason": "unknown_contact", "node_id": action.node_id},
                )
                self._record_event(state.events, event)
                return [event]
            events = self._enqueue_job(
                state,
                JobType.DOCK,
                TargetRef(kind="world_node", id=action.node_id),
                owner_id=None,
                eta_s=Balance.DOCK_TIME_S,
                params={"node_id": action.node_id},
            )
            return events

        if isinstance(action, Undock):
            if state.ship.operational_in_transit:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    "Undock blocked: ship in transit",
                    data={"message_key": "boot_blocked", "reason": "in_transit"},
                )
                self._record_event(state.events, event)
                return [event]
            if state.ship.docked_node_id != state.world.current_node_id:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Undock blocked: not docked at {state.world.current_node_id}",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "not_docked",
                        "node_id": state.world.current_node_id,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            node_id = state.world.current_node_id
            return self._enqueue_job(
                state,
                JobType.UNDOCK,
                TargetRef(kind="world_node", id=node_id),
                owner_id=None,
                eta_s=Balance.UNDOCK_TIME_S,
                params={"node_id": node_id},
            )

        if isinstance(action, Install):
            modules = load_modules()
            mod = modules.get(action.module_id)
            if not mod:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Install blocked: unknown module {action.module_id}",
                    data={"message_key": "boot_blocked", "reason": "module_unknown", "module_id": action.module_id},
                )
                self._record_event(state.events, event)
                return [event]
            scope = str(mod.get("scope", "ship"))

            # Ship-module legacy installation flow (compatible behavior).
            if scope == "ship":
                drone = state.ship.drones.get(action.drone_id)
                if not drone:
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="drone", id=action.drone_id),
                        f"Install blocked: drone {action.drone_id} not found",
                        data={"message_key": "boot_blocked", "reason": "drone_missing", "drone_id": action.drone_id},
                    )
                    self._record_event(state.events, event)
                    return [event]
                if drone.status != DroneStatus.DEPLOYED:
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="drone", id=drone.drone_id),
                        f"Install blocked: {drone.drone_id} not deployed",
                        data={"message_key": "boot_blocked", "reason": "drone_not_deployed", "drone_id": drone.drone_id},
                    )
                    self._record_event(state.events, event)
                    return [event]
                if drone.location.kind != "ship_sector":
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="drone", id=drone.drone_id),
                        f"Install blocked: {drone.drone_id} not on ship",
                        data={"message_key": "boot_blocked", "reason": "not_on_ship", "drone_id": drone.drone_id},
                    )
                    self._record_event(state.events, event)
                    return [event]
                if not self._drone_has_min_battery(state, drone, Balance.DRONE_MIN_BATTERY_FOR_TASK):
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="drone", id=drone.drone_id),
                        f"Install blocked: {drone.drone_id} battery too low",
                        data={
                            "message_key": "boot_blocked",
                            "reason": "drone_low_battery",
                            "drone_id": drone.drone_id,
                            "battery": drone.battery,
                            "threshold": Balance.DRONE_MIN_BATTERY_FOR_TASK,
                        },
                    )
                    self._record_event(state.events, event)
                    return [event]
                bay_state = self._drone_bay_state(state)
                if bay_state == SystemState.OFFLINE:
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="ship_system", id="drone_bay"),
                        "Action blocked: drone bay offline; module installation requires bay support",
                        data={"message_key": "boot_blocked", "reason": "drone_bay_install_offline"},
                    )
                    self._record_event(state.events, event)
                    return [event]
                if action.module_id not in state.ship.cargo_modules:
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="ship", id=state.ship.ship_id),
                        f"Install blocked: module {action.module_id} not in inventory",
                        data={"message_key": "boot_blocked", "reason": "module_missing", "module_id": action.module_id},
                    )
                    self._record_event(state.events, event)
                    return [event]
                scrap_cost = int(mod.get("scrap_cost", 0))
                if state.ship.cargo_scrap < scrap_cost:
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="ship", id=state.ship.ship_id),
                        f"Install blocked: insufficient scrap ({state.ship.cargo_scrap}/{scrap_cost})",
                        data={
                            "message_key": "boot_blocked",
                            "reason": "scrap_insufficient",
                            "module_id": action.module_id,
                            "scrap_cost": scrap_cost,
                        },
                    )
                    self._record_event(state.events, event)
                    return [event]
                pre_events: list[Event] = []
                support_warning = self._emit_drone_bay_support_warning(state, action)
                if support_warning:
                    self._record_event(state.events, support_warning)
                    pre_events.append(support_warning)
                eta = Balance.INSTALL_TIME_S * self._drone_bay_eta_mult(state)
                return pre_events + self._enqueue_job(
                    state,
                    JobType.INSTALL_MODULE,
                    TargetRef(kind="ship", id=state.ship.ship_id),
                    owner_id=action.drone_id,
                    eta_s=eta,
                    params={
                        "module_id": action.module_id,
                        "scrap_cost": scrap_cost,
                        "drone_id": action.drone_id,
                        "bay_state_at_start": bay_state.value if bay_state else "",
                    },
                )

            if scope != "drone":
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Install blocked: unsupported module scope for {action.module_id}",
                    data={"message_key": "boot_blocked", "reason": "module_scope_mismatch", "module_id": action.module_id},
                )
                self._record_event(state.events, event)
                return [event]

            target_drone = state.ship.drones.get(action.drone_id)
            if not target_drone:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=action.drone_id),
                    f"Install blocked: drone {action.drone_id} not found",
                    data={"message_key": "boot_blocked", "reason": "drone_missing", "drone_id": action.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if action.module_id not in state.ship.cargo_modules:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Install blocked: module {action.module_id} not in inventory",
                    data={"message_key": "boot_blocked", "reason": "module_missing", "module_id": action.module_id},
                )
                self._record_event(state.events, event)
                return [event]
            if target_drone.status != DroneStatus.DOCKED:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=target_drone.drone_id),
                    f"Install blocked: {target_drone.drone_id} is not docked in drone bay",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_not_in_bay",
                        "drone_id": target_drone.drone_id,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            if (
                target_drone.location.kind != "ship_sector"
                or canonical_ship_sector_id(target_drone.location.id) != self._drone_bay_sector_id(state)
            ):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=target_drone.drone_id),
                    f"Install blocked: {target_drone.drone_id} is not in DRN-BAY",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_not_in_bay",
                        "drone_id": target_drone.drone_id,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            bay_state = self._drone_bay_state(state)
            if bay_state == SystemState.OFFLINE:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="drone_bay"),
                    "Action blocked: drone bay offline; module installation requires bay support",
                    data={"message_key": "boot_blocked", "reason": "drone_bay_install_offline"},
                )
                self._record_event(state.events, event)
                return [event]
            if bay_state != SystemState.NOMINAL:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="drone_bay"),
                    "Install blocked: drone bay must be NOMINAL for drone module operations",
                    data={"message_key": "boot_blocked", "reason": "drone_bay_not_nominal"},
                )
                self._record_event(state.events, event)
                return [event]
            distribution = state.ship.systems.get("energy_distribution")
            if not state.os.god_active and distribution and distribution.state == SystemState.OFFLINE:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="energy_distribution"),
                    "Install blocked: energy_distribution is offline",
                    data={"message_key": "boot_blocked", "reason": "energy_distribution_offline"},
                )
                self._record_event(state.events, event)
                return [event]
            scrap_cost = int(mod.get("scrap_cost", 0))
            if state.ship.cargo_scrap < scrap_cost:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Install blocked: insufficient scrap ({state.ship.cargo_scrap}/{scrap_cost})",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "scrap_insufficient",
                        "module_id": action.module_id,
                        "scrap_cost": scrap_cost,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            slot_cost = int(mod.get("slot_cost", 1) or 1)
            used_slots = self._drone_slots_used(target_drone, modules)
            if used_slots + slot_cost > max(0, int(target_drone.module_slots_max)):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=target_drone.drone_id),
                    (
                        f"Install blocked: {target_drone.drone_id} has no free module slots "
                        f"({used_slots}/{target_drone.module_slots_max})"
                    ),
                    data={
                        "message_key": "boot_blocked",
                        "reason": "module_slots_full",
                        "drone_id": target_drone.drone_id,
                        "slots_used": used_slots,
                        "slots_max": int(target_drone.module_slots_max),
                        "slot_cost": slot_cost,
                        "module_id": action.module_id,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            return self._enqueue_job(
                state,
                JobType.DRONE_INSTALL_MODULE,
                TargetRef(kind="drone", id=target_drone.drone_id),
                owner_id=None,
                eta_s=Balance.DRONE_INSTALL_TIME_S,
                params={
                    "module_id": action.module_id,
                    "target_drone_id": target_drone.drone_id,
                    "scrap_cost": scrap_cost,
                    "slot_cost": slot_cost,
                },
            )

        if isinstance(action, DroneUninstall):
            modules = load_modules()
            mod = modules.get(action.module_id)
            if not mod:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Uninstall blocked: unknown module {action.module_id}",
                    data={"message_key": "boot_blocked", "reason": "module_unknown", "module_id": action.module_id},
                )
                self._record_event(state.events, event)
                return [event]
            scope = str(mod.get("scope", "ship"))

            # Ship-module uninstall flow (compatible with legacy ship install behavior).
            if scope == "ship":
                drone = state.ship.drones.get(action.drone_id)
                if not drone:
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="drone", id=action.drone_id),
                        f"Uninstall blocked: drone {action.drone_id} not found",
                        data={"message_key": "boot_blocked", "reason": "drone_missing", "drone_id": action.drone_id},
                    )
                    self._record_event(state.events, event)
                    return [event]
                if drone.status != DroneStatus.DEPLOYED:
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="drone", id=drone.drone_id),
                        f"Uninstall blocked: {drone.drone_id} not deployed",
                        data={"message_key": "boot_blocked", "reason": "drone_not_deployed", "drone_id": drone.drone_id},
                    )
                    self._record_event(state.events, event)
                    return [event]
                if drone.location.kind != "ship_sector":
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="drone", id=drone.drone_id),
                        f"Uninstall blocked: {drone.drone_id} not on ship",
                        data={"message_key": "boot_blocked", "reason": "not_on_ship", "drone_id": drone.drone_id},
                    )
                    self._record_event(state.events, event)
                    return [event]
                if not self._drone_has_min_battery(state, drone, Balance.DRONE_MIN_BATTERY_FOR_TASK):
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="drone", id=drone.drone_id),
                        f"Uninstall blocked: {drone.drone_id} battery too low",
                        data={
                            "message_key": "boot_blocked",
                            "reason": "drone_low_battery",
                            "drone_id": drone.drone_id,
                            "battery": drone.battery,
                            "threshold": Balance.DRONE_MIN_BATTERY_FOR_TASK,
                        },
                    )
                    self._record_event(state.events, event)
                    return [event]
                bay_state = self._drone_bay_state(state)
                if bay_state == SystemState.OFFLINE:
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="ship_system", id="drone_bay"),
                        "Action blocked: drone bay offline; module uninstallation requires bay support",
                        data={"message_key": "boot_blocked", "reason": "drone_bay_install_offline"},
                    )
                    self._record_event(state.events, event)
                    return [event]
                if action.module_id not in state.ship.installed_modules:
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="ship", id=state.ship.ship_id),
                        f"Uninstall blocked: module {action.module_id} is not installed on ship",
                        data={"message_key": "boot_blocked", "reason": "module_not_installed", "module_id": action.module_id},
                    )
                    self._record_event(state.events, event)
                    return [event]
                pre_events: list[Event] = []
                support_warning = self._emit_drone_bay_support_warning(state, action)
                if support_warning:
                    self._record_event(state.events, support_warning)
                    pre_events.append(support_warning)
                eta = Balance.UNINSTALL_TIME_S * self._drone_bay_eta_mult(state)
                return pre_events + self._enqueue_job(
                    state,
                    JobType.UNINSTALL_MODULE,
                    TargetRef(kind="ship", id=state.ship.ship_id),
                    owner_id=action.drone_id,
                    eta_s=eta,
                    params={
                        "module_id": action.module_id,
                        "drone_id": action.drone_id,
                        "bay_state_at_start": bay_state.value if bay_state else "",
                    },
                )

            if scope != "drone":
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Uninstall blocked: module {action.module_id} is not a drone module",
                    data={"message_key": "boot_blocked", "reason": "module_scope_mismatch", "module_id": action.module_id},
                )
                self._record_event(state.events, event)
                return [event]
            target_drone = state.ship.drones.get(action.drone_id)
            if not target_drone:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=action.drone_id),
                    f"Uninstall blocked: drone {action.drone_id} not found",
                    data={"message_key": "boot_blocked", "reason": "drone_missing", "drone_id": action.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if target_drone.status != DroneStatus.DOCKED:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=target_drone.drone_id),
                    f"Uninstall blocked: {target_drone.drone_id} is not docked in drone bay",
                    data={"message_key": "boot_blocked", "reason": "drone_not_in_bay", "drone_id": target_drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if (
                target_drone.location.kind != "ship_sector"
                or canonical_ship_sector_id(target_drone.location.id) != self._drone_bay_sector_id(state)
            ):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=target_drone.drone_id),
                    f"Uninstall blocked: {target_drone.drone_id} is not in DRN-BAY",
                    data={"message_key": "boot_blocked", "reason": "drone_not_in_bay", "drone_id": target_drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            bay_state = self._drone_bay_state(state)
            if bay_state == SystemState.OFFLINE:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="drone_bay"),
                    "Action blocked: drone bay offline; module uninstallation requires bay support",
                    data={"message_key": "boot_blocked", "reason": "drone_bay_install_offline"},
                )
                self._record_event(state.events, event)
                return [event]
            if bay_state != SystemState.NOMINAL:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="drone_bay"),
                    "Uninstall blocked: drone bay must be NOMINAL for drone module operations",
                    data={"message_key": "boot_blocked", "reason": "drone_bay_not_nominal"},
                )
                self._record_event(state.events, event)
                return [event]
            distribution = state.ship.systems.get("energy_distribution")
            if not state.os.god_active and distribution and distribution.state == SystemState.OFFLINE:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="energy_distribution"),
                    "Uninstall blocked: energy_distribution is offline",
                    data={"message_key": "boot_blocked", "reason": "energy_distribution_offline"},
                )
                self._record_event(state.events, event)
                return [event]
            if action.module_id not in list(target_drone.installed_modules or []):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=target_drone.drone_id),
                    f"Uninstall blocked: {target_drone.drone_id} does not have module {action.module_id}",
                    data={"message_key": "boot_blocked", "reason": "drone_module_not_installed", "module_id": action.module_id},
                )
                self._record_event(state.events, event)
                return [event]
            return self._enqueue_job(
                state,
                JobType.DRONE_UNINSTALL_MODULE,
                TargetRef(kind="drone", id=target_drone.drone_id),
                owner_id=None,
                eta_s=Balance.DRONE_UNINSTALL_TIME_S,
                params={
                    "module_id": action.module_id,
                    "target_drone_id": target_drone.drone_id,
                },
            )

        if isinstance(action, CargoAudit):
            system = state.ship.systems.get("data_core")
            if not system:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="data_core"),
                    "Cargo audit blocked: data_core missing",
                    data={"message_key": "boot_blocked", "reason": "cargo_audit_blocked"},
                )
                self._record_event(state.events, event)
                return [event]
            if system.forced_offline or system.state == SystemState.OFFLINE:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    "Cargo audit blocked: data_core offline. Try: power on data_core",
                    data={"message_key": "boot_blocked", "reason": "cargo_audit_blocked"},
                )
                self._record_event(state.events, event)
                return [event]
            if not system.service or system.service.service_name != "datad":
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    "Cargo audit blocked: datad not installed",
                    data={"message_key": "boot_blocked", "reason": "cargo_audit_blocked"},
                )
                self._record_event(state.events, event)
                return [event]
            if not system.service.is_running:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    "Cargo audit blocked: datad not running. Try: boot datad",
                    data={"message_key": "boot_blocked", "reason": "cargo_audit_blocked"},
                )
                self._record_event(state.events, event)
                return [event]
            if self._state_rank(system.state) < self._state_rank(SystemState.LIMITED):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    "Cargo audit blocked: data_core degraded (requires >= limited).",
                    data={"message_key": "boot_blocked", "reason": "cargo_audit_blocked"},
                )
                self._record_event(state.events, event)
                return [event]
            return self._enqueue_job(
                state,
                JobType.CARGO_AUDIT,
                TargetRef(kind="ship", id=state.ship.ship_id),
                owner_id=None,
                eta_s=Balance.CARGO_AUDIT_TIME_S,
                params={},
            )

        if isinstance(action, AuthRecover):
            level = action.level.upper()
            if level in state.os.auth_levels:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.INFO,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"{level} already available",
                    data={"message_key": "boot_blocked", "reason": "auth_already_available"},
                )
                self._record_event(state.events, event)
                return [event]
            system = state.ship.systems.get("data_core")
            if not system:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="data_core"),
                    "Auth recover blocked: data_core missing",
                    data={"message_key": "boot_blocked", "reason": "auth_recover_blocked"},
                )
                self._record_event(state.events, event)
                return [event]
            if system.forced_offline or system.state == SystemState.OFFLINE:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    "Auth recover blocked: data_core offline",
                    data={"message_key": "boot_blocked", "reason": "auth_recover_blocked"},
                )
                self._record_event(state.events, event)
                return [event]
            if not system.service or system.service.service_name != "datad":
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    "Auth recover blocked: datad not installed",
                    data={"message_key": "boot_blocked", "reason": "auth_recover_blocked"},
                )
                self._record_event(state.events, event)
                return [event]
            if not system.service.is_running:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    "Auth recover blocked: datad not running. Try: boot datad",
                    data={"message_key": "boot_blocked", "reason": "auth_recover_blocked"},
                )
                self._record_event(state.events, event)
                return [event]
            if self._state_rank(system.state) < self._state_rank(SystemState.LIMITED):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    "Auth recover blocked: data_core degraded (requires >= limited).",
                    data={"message_key": "boot_blocked", "reason": "auth_recover_blocked"},
                )
                self._record_event(state.events, event)
                return [event]
            if level == "MED":
                eta_s = Balance.AUTH_RECOVER_MED_TIME_S
                power_kw = Balance.AUTH_RECOVER_MED_POWER_KW
            elif level == "ENG":
                eta_s = Balance.AUTH_RECOVER_ENG_TIME_S
                power_kw = Balance.AUTH_RECOVER_ENG_POWER_KW
            elif level == "OPS":
                eta_s = Balance.AUTH_RECOVER_OPS_TIME_S
                power_kw = Balance.AUTH_RECOVER_OPS_POWER_KW
            elif level == "SEC":
                eta_s = Balance.AUTH_RECOVER_SEC_TIME_S
                power_kw = Balance.AUTH_RECOVER_SEC_POWER_KW
            else:
                eta_s = Balance.AUTH_RECOVER_MED_TIME_S
                power_kw = Balance.AUTH_RECOVER_MED_POWER_KW
            return self._enqueue_job(
                state,
                JobType.RECOVER_AUTH,
                TargetRef(kind="auth", id=level),
                owner_id=None,
                eta_s=eta_s,
                params={"level": level},
                power_draw_kw=power_kw,
            )

        if isinstance(action, JobCancel):
            job_key = self._resolve_job_key(state.jobs, action.job_id)
            job = state.jobs.jobs.get(job_key) if job_key else None
            if not job:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Job cancel blocked: job {action.job_id} not found",
                    data={"message_key": "boot_blocked", "reason": "job_missing", "job_id": action.job_id},
                )
                self._record_event(state.events, event)
                return [event]
            if job.status in {JobStatus.COMPLETED, JobStatus.CANCELLED, JobStatus.FAILED}:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Job cancel blocked: job {action.job_id} already {job.status.value}",
                    data={"message_key": "boot_blocked", "reason": "job_not_active", "job_id": action.job_id},
                )
                self._record_event(state.events, event)
                return [event]
            job = self._finalize_job(state.jobs, job, JobStatus.CANCELLED)
            event = self._make_job_outcome_event(
                state,
                job,
                EventType.JOB_FAILED,
                Severity.INFO,
                SourceRef(kind="ship", id=state.ship.ship_id),
                f"Job cancelled: {job.job_id}",
                data={
                    "job_type": job.job_type.value,
                    "message_key": "job_cancelled",
                },
            )
            self._record_event(state.events, event)
            return [event]

        if isinstance(action, RepairAutoMoveDecision):
            job_key = self._resolve_job_key(state.jobs, action.job_id)
            job = state.jobs.jobs.get(job_key) if job_key else None
            if not job:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Repair decision blocked: job {action.job_id} not found",
                    data={"message_key": "boot_blocked", "reason": "job_missing", "job_id": action.job_id},
                )
                self._record_event(state.events, event)
                return [event]
            if job.status in {JobStatus.COMPLETED, JobStatus.CANCELLED, JobStatus.FAILED}:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Repair decision blocked: job {action.job_id} already {job.status.value}",
                    data={"message_key": "boot_blocked", "reason": "job_not_active", "job_id": action.job_id},
                )
                self._record_event(state.events, event)
                return [event]
            if job.job_type != JobType.REPAIR_SYSTEM or not bool(job.params.get("awaiting_auto_move_confirmation")):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Repair decision blocked: job {action.job_id} not waiting for auto-move confirmation",
                    data={"message_key": "boot_blocked", "reason": "job_not_active", "job_id": action.job_id},
                )
                self._record_event(state.events, event)
                return [event]

            drone_id = str(job.params.get("drone_id", "") or "")
            system_id = str(job.target.id if job.target else job.params.get("system_id", "") or "")
            target_system = state.ship.systems.get(system_id) if system_id else None
            target_system_max_health = (
                self._system_health_max_effective(target_system)
                if target_system is not None
                else 1.0
            )
            required_kind = str(job.params.get("required_operator_location_kind", "ship_sector") or "ship_sector")
            inferred_required_id = canonical_ship_sector_id(target_system.sector_id) if target_system else ""
            required_id = str(job.params.get("required_operator_location_id", inferred_required_id) or "")
            drone = state.ship.drones.get(drone_id) if drone_id else None
            drone_sector_id = (
                canonical_ship_sector_id(drone.location.id)
                if drone and drone.location.kind == "ship_sector"
                else str(getattr(getattr(drone, "location", None), "id", "?"))
            )
            if target_system and target_system.health >= target_system_max_health:
                scrap_refunded = self._refund_reserved_repair_scrap(state, job)
                job.params.pop("awaiting_auto_move_confirmation", None)
                job.params.pop("defer_auto_move_confirmation", None)
                self._finalize_job(state.jobs, job, JobStatus.CANCELLED)
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.INFO,
                    SourceRef(kind="ship_system", id=system_id or ""),
                    f"Repair skipped: {system_id or '?'} already at full integrity",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "already_nominal",
                        "system_id": system_id or "",
                        "scrap_refunded": scrap_refunded,
                    },
                )
                self._record_event(state.events, event)
                return [event]

            if not action.auto_move:
                job.params.pop("awaiting_auto_move_confirmation", None)
                job.params.pop("defer_auto_move_confirmation", None)
                self._finalize_job(state.jobs, job, JobStatus.CANCELLED)
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system_id or ""),
                    f"Repair blocked: target system {system_id or '?'} not at operator location",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "system_target_not_co_located",
                        "system_id": system_id or "",
                        "drone_id": drone_id,
                        "drone_sector_id": drone_sector_id,
                        "target_sector_id": required_id,
                    },
                )
                self._record_event(state.events, event)
                return [event]

            if not drone or drone.status != DroneStatus.DEPLOYED or required_kind != "ship_sector":
                job.params.pop("awaiting_auto_move_confirmation", None)
                job.params.pop("defer_auto_move_confirmation", None)
                self._finalize_job(state.jobs, job, JobStatus.FAILED)
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system_id or ""),
                    f"Repair blocked: target system {system_id or '?'} not at operator location",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "system_target_not_co_located",
                        "system_id": system_id or "",
                        "drone_id": drone_id,
                        "drone_sector_id": drone_sector_id,
                        "target_sector_id": required_id,
                    },
                )
                self._record_event(state.events, event)
                return [event]

            if not self._drone_has_min_integrity(state, drone, Balance.DRONE_MOVE_MIN_INTEGRITY):
                job.params.pop("awaiting_auto_move_confirmation", None)
                job.params.pop("defer_auto_move_confirmation", None)
                self._finalize_job(state.jobs, job, JobStatus.FAILED)
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Drone move blocked: {drone.drone_id} integrity too low",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_too_damaged",
                        "drone_id": drone.drone_id,
                        "integrity": drone.integrity,
                    },
                )
                self._record_event(state.events, event)
                return [event]

            if not self._drone_has_min_battery(state, drone, Balance.DRONE_MIN_BATTERY_FOR_TASK):
                job.params.pop("awaiting_auto_move_confirmation", None)
                job.params.pop("defer_auto_move_confirmation", None)
                self._finalize_job(state.jobs, job, JobStatus.FAILED)
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Move blocked: {drone.drone_id} battery too low",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_low_battery",
                        "drone_id": drone.drone_id,
                        "battery": drone.battery,
                        "threshold": Balance.DRONE_MIN_BATTERY_FOR_TASK,
                    },
                )
                self._record_event(state.events, event)
                return [event]

            move_target, move_blocked = self._resolve_drone_move_target_ref(state, drone, required_id)
            if move_blocked is not None or move_target is None:
                job.params.pop("awaiting_auto_move_confirmation", None)
                job.params.pop("defer_auto_move_confirmation", None)
                self._finalize_job(state.jobs, job, JobStatus.FAILED)
                blocked_event = move_blocked or self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system_id or ""),
                    f"Repair blocked: target system {system_id or '?'} not at operator location",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "system_target_not_co_located",
                        "system_id": system_id or "",
                        "drone_id": drone_id,
                        "drone_sector_id": drone_sector_id,
                        "target_sector_id": required_id,
                    },
                )
                self._record_event(state.events, blocked_event)
                return [blocked_event]

            insert_index = (
                state.jobs.active_job_ids.index(job_key)
                if job_key in state.jobs.active_job_ids
                else len(state.jobs.active_job_ids)
            )
            job.params.pop("awaiting_auto_move_confirmation", None)
            job.params.pop("defer_auto_move_confirmation", None)
            job.status = JobStatus.QUEUED
            move_events = self._enqueue_drone_move_job(state, drone, move_target)
            move_job_key = str(move_events[0].data.get("job_key", "") or "") if move_events else ""
            if move_job_key and move_job_key in state.jobs.active_job_ids:
                state.jobs.active_job_ids.remove(move_job_key)
                insert_index = min(insert_index, len(state.jobs.active_job_ids))
                state.jobs.active_job_ids.insert(insert_index, move_job_key)
            return move_events

        if isinstance(action, Scan):
            blocked = self._scan_blocked_event(state)
            if blocked is not None:
                self._record_event(state.events, blocked)
                return [blocked]
            origin_node_id = state.world.current_node_id
            return self._enqueue_job(
                state,
                JobType.SCAN,
                TargetRef(kind="world_node", id=origin_node_id),
                owner_id=None,
                eta_s=float(Balance.SCAN_TIME_S),
                params={"origin_node_id": origin_node_id},
            )

        if isinstance(action, RouteSolve):
            current_id = state.world.current_node_id
            if action.node_id in reachable_from(state.world, current_id):
                fine_km = self._maybe_set_fine_range(state, current_id, action.node_id)
                if fine_km is not None:
                    event = self._make_event(
                        state,
                        EventType.JOB_COMPLETED,
                        Severity.INFO,
                        SourceRef(kind="world", id=action.node_id),
                        f"Route refined: fine range fixed for {action.node_id}",
                        data={
                            "job_id": "-",
                            "job_type": "route_refine",
                            "node_id": action.node_id,
                            "distance_km": fine_km,
                            "message_key": "route_refined",
                        },
                    )
                    self._record_event(state.events, event)
                    return [event]
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.INFO,
                    SourceRef(kind="world", id=action.node_id),
                    f"Route solve skipped: already known route to {action.node_id}",
                    data={"message_key": "boot_blocked", "reason": "route_known", "node_id": action.node_id},
                )
                self._record_event(state.events, event)
                return [event]
            system = state.ship.systems.get("sensors")
            if not system or self._state_rank(system.state) < self._state_rank(SystemState.LIMITED):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="sensors"),
                    "Route solve blocked: sensors offline",
                    data={"message_key": "boot_blocked", "reason": "sensors_offline"},
                )
                self._record_event(state.events, event)
                return [event]
            if not system.service or system.service.service_name != "sensord" or not system.service.is_running:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="sensors"),
                    "Route solve blocked: sensord not running",
                    data={"message_key": "boot_blocked", "reason": "sensord_not_running"},
                )
                self._record_event(state.events, event)
                return [event]
            target = state.world.space.nodes.get(action.node_id)
            if not target:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=action.node_id),
                    f"Route solve blocked: node {action.node_id} not found",
                    data={"message_key": "boot_blocked", "reason": "node_missing", "node_id": action.node_id},
                )
                self._record_event(state.events, event)
                return [event]
            current_id = state.world.current_node_id
            current = state.world.space.nodes.get(current_id)
            if not current:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=current_id),
                    f"Route solve blocked: current node {current_id} not found",
                    data={"message_key": "boot_blocked", "reason": "node_missing", "node_id": current_id},
                )
                self._record_event(state.events, event)
                return [event]
            distance_ly = self._distance_between_nodes(state, current_id, action.node_id)
            if distance_ly > float(Balance.MAX_ROUTE_HOP_LY):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=action.node_id),
                    f"Route solve blocked: hop exceeds cap ({distance_ly:.2f}ly > {Balance.MAX_ROUTE_HOP_LY:.1f}ly)",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "hop_cap_exceeded",
                        "node_id": action.node_id,
                        "distance_ly": distance_ly,
                        "max_hop_ly": float(Balance.MAX_ROUTE_HOP_LY),
                    },
                )
                self._record_event(state.events, event)
                return [event]
            if distance_ly > state.ship.sensors_range_ly:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=action.node_id),
                    f"Route solve blocked: target out of sensor range ({distance_ly:.2f}ly)",
                    data={"message_key": "boot_blocked", "reason": "out_of_range", "node_id": action.node_id},
                )
                self._record_event(state.events, event)
                return [event]
            t = distance_ly / state.ship.sensors_range_ly if state.ship.sensors_range_ly > 0 else 1.0
            t = max(0.0, min(1.0, t))
            eta = Balance.ROUTE_SOLVE_MIN_S + (Balance.ROUTE_SOLVE_MAX_S - Balance.ROUTE_SOLVE_MIN_S) * t
            return self._enqueue_job(
                state,
                JobType.ROUTE_SOLVE,
                TargetRef(kind="world_node", id=action.node_id),
                owner_id=None,
                eta_s=eta,
                params={"node_id": action.node_id, "from_id": current_id, "distance_ly": distance_ly},
            )

        if isinstance(action, PowerShed):
            system = state.ship.systems.get(action.system_id)
            if not system:
                return []
            if (state.ship.physical_transit is not None
                    and action.system_id in {"core_os", "life_support"}
                    and system.state != SystemState.OFFLINE):
                event = self._make_event(
                    state, EventType.BOOT_BLOCKED, Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    f"Critical system shutdown blocked during physical transit: {system.system_id}",
                    data={"message_key": "boot_blocked",
                          "reason": "physical_critical_shutdown_blocked",
                          "system_id": system.system_id},
                )
                self._record_event(state.events, event)
                return [event]
            if system.service:
                system.service.is_running = False
            if system.forced_offline:
                return []
            if system.state != SystemState.OFFLINE:
                old_state = system.state
                system.state = SystemState.OFFLINE
                system.forced_offline = True
                event = self._make_event(
                    state,
                    EventType.SYSTEM_STATE_CHANGED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    f"Manual power shed: {system.system_id} -> OFFLINE",
                    data={"from": old_state.value, "to": system.state.value, "cause": "manual_shed"},
                )
                self._record_event(state.events, event)
                return [event]
            system.forced_offline = True
            return []

        if isinstance(action, SystemOn):
            system = state.ship.systems.get(action.system_id)
            if not system:
                return []
            if (system.health <= Balance.SYSTEM_HEALTH_MIN_ON or (
                system.system_id == "comms" and system.health < Balance.SYSTEM_HEALTH_DAMAGED
            )):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    f"System on blocked: {system.system_id} too damaged",
                    data={"message_key": "boot_blocked", "reason": "system_too_damaged"},
                )
                self._record_event(state.events, event)
                return [event]
            effective_deps = self._system_dependencies_for_gating(system)
            if self._dependencies_blocked(state.ship.systems, effective_deps, unlimited_power=state.os.god_active):
                dep_detail = self._first_unmet_dependency(state.ship.systems, effective_deps, unlimited_power=state.os.god_active)
                dep_target, dep_required, dep_current = dep_detail if dep_detail else ("?", "?", "?")
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    f"System on blocked: {system.system_id} requires {dep_target}>={dep_required} (current={dep_current})",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "deps_unmet",
                        "service": system.system_id,
                        "dep_target": dep_target,
                        "dep_required": dep_required,
                        "dep_current": dep_current,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            if system.forced_offline or system.state == SystemState.OFFLINE:
                system.forced_offline = False
                if system.auto_offline_reason == "load_shed":
                    system.auto_offline_reason = None
                events: list[Event] = []
                self._apply_health_state(system, state, events, cause="manual_restore")
                for event in events:
                    self._record_event(state.events, event)
                restored = self._make_event(
                    state,
                    EventType.SYSTEM_POWER_RESTORED,
                    Severity.INFO,
                    SourceRef(kind="ship_system", id=system.system_id),
                    f"Manual power restored: {system.system_id}",
                    data={
                        "from": SystemState.OFFLINE.value,
                        "to": system.state.value,
                        "cause": "manual_restore",
                        "health": system.health,
                        "message_key": "system_power_restored",
                    },
                )
                self._record_event(state.events, restored)
                events.append(restored)
                return events
            return []

        if isinstance(action, DroneDeploy):
            drone = state.ship.drones.get(action.drone_id)
            if not drone:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=action.drone_id),
                    f"Drone deploy blocked: drone {action.drone_id} not found",
                    data={"message_key": "boot_blocked", "reason": "drone_missing", "drone_id": action.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if drone.status == DroneStatus.DEPLOYED:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Drone deploy blocked: {drone.drone_id} already deployed",
                    data={"message_key": "boot_blocked", "reason": "drone_already_deployed", "drone_id": drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if drone.status == DroneStatus.DISABLED:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Drone deploy blocked: {drone.drone_id} disabled",
                    data={"message_key": "boot_blocked", "reason": "drone_disabled", "drone_id": drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if not self._drone_has_min_integrity(state, drone, Balance.DRONE_DEPLOY_MIN_INTEGRITY):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Drone deploy blocked: {drone.drone_id} integrity too low",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_too_damaged",
                        "drone_id": drone.drone_id,
                        "integrity": drone.integrity,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            if drone.status != DroneStatus.DOCKED:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Drone deploy blocked: {drone.drone_id} not docked",
                    data={"message_key": "boot_blocked", "reason": "drone_not_docked", "drone_id": drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            requested_target_id = str(action.sector_id if action.sector_id is not None else self._drone_bay_sector_id(state))
            canonical_target_id = canonical_ship_sector_id(requested_target_id)
            target_kind = "ship_sector"
            target_id = canonical_target_id
            if action.sector_id is not None and requested_target_id in state.world.space.nodes:
                if state.ship.docked_node_id != requested_target_id:
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="world", id=requested_target_id),
                        f"Drone deploy blocked: ship not docked at {requested_target_id}",
                        data={"message_key": "boot_blocked", "reason": "not_docked", "node_id": requested_target_id},
                    )
                    self._record_event(state.events, event)
                    return [event]
                target_kind = "world_node"
                target_id = requested_target_id
            elif canonical_target_id not in state.ship.sectors:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Drone deploy blocked: ship sector {requested_target_id} not found",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "ship_sector_missing",
                        "sector_id": requested_target_id,
                        "hint_key": "deploy_target_hint",
                    },
                )
                self._record_event(state.events, event)
                return [event]
            drone_bay = state.ship.systems.get("drone_bay")
            distribution = state.ship.systems.get("energy_distribution")
            emergency_maintenance_bypass = bool(
                action.emergency and distribution and distribution.state == SystemState.OFFLINE
            )
            if (
                not action.emergency
                and (not drone_bay or drone_bay.state == SystemState.OFFLINE or drone_bay.forced_offline)
            ):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="drone_bay"),
                    "Drone deploy blocked: drone bay offline",
                    data={"message_key": "boot_blocked", "reason": "drone_bay_offline"},
                )
                self._record_event(state.events, event)
                return [event]
            bay_state = self._drone_bay_state(state)
            if bay_state == SystemState.OFFLINE and not action.emergency:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="drone_bay"),
                    "Action blocked: drone bay offline; use 'drone deploy!' for emergency launch",
                    data={"message_key": "boot_blocked", "reason": "drone_bay_deploy_offline"},
                )
                self._record_event(state.events, event)
                return [event]

            pre_events: list[Event] = []
            support_warning = self._emit_drone_bay_support_warning(state, action)
            if support_warning:
                self._record_event(state.events, support_warning)
                pre_events.append(support_warning)

            profile = self._drone_profile(state, drone)
            eta = Balance.DEPLOY_TIME_S * self._drone_bay_eta_mult(state) * profile.deploy_time_mult_effective
            params = {
                "drone_id": action.drone_id,
                "bay_state_at_start": bay_state.value if bay_state else "",
            }
            if emergency_maintenance_bypass:
                warn = self._make_event(
                    state,
                    EventType.ACTION_WARNING,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="energy_distribution"),
                    "Emergency maintenance bypass active: deploying emergency drone while energy_distribution remains offline",
                    data={"message_key": "emergency_maintenance_bypass", "drone_id": action.drone_id},
                )
                self._record_event(state.events, warn)
                deploy_events = self._enqueue_job(
                    state,
                    JobType.DEPLOY_DRONE,
                    TargetRef(kind=target_kind, id=target_id),
                    owner_id=action.drone_id,
                    eta_s=eta,
                    params={
                        **params,
                        "emergency": True,
                        "maintenance_bypass": True,
                    },
                    risk=RiskProfile(
                        p_glitch_per_s=Balance.EMERGENCY_DEPLOY_P_GLITCH_PER_S,
                        p_fail_per_s=Balance.EMERGENCY_DEPLOY_P_FAIL_PER_S,
                    ),
                )
                return pre_events + [warn] + deploy_events

            if action.emergency:
                return pre_events + self._enqueue_job(
                    state,
                    JobType.DEPLOY_DRONE,
                    TargetRef(kind=target_kind, id=target_id),
                    owner_id=action.drone_id,
                    eta_s=eta,
                    params={**params, "emergency": True},
                    risk=RiskProfile(
                        p_glitch_per_s=Balance.EMERGENCY_DEPLOY_P_GLITCH_PER_S,
                        p_fail_per_s=Balance.EMERGENCY_DEPLOY_P_FAIL_PER_S,
                    ),
                )

            return pre_events + self._enqueue_job(
                state,
                JobType.DEPLOY_DRONE,
                TargetRef(kind=target_kind, id=target_id),
                owner_id=action.drone_id,
                eta_s=eta,
                params=params,
            )

        if isinstance(action, DroneMove):
            drone = state.ship.drones.get(action.drone_id)
            if not drone:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=action.drone_id),
                    f"Drone move blocked: drone {action.drone_id} not found",
                    data={"message_key": "boot_blocked", "reason": "drone_missing", "drone_id": action.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if drone.status != DroneStatus.DEPLOYED:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Drone move blocked: {drone.drone_id} not deployed",
                    data={"message_key": "boot_blocked", "reason": "drone_not_deployed", "drone_id": drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if not self._drone_has_min_integrity(state, drone, Balance.DRONE_MOVE_MIN_INTEGRITY):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Drone move blocked: {drone.drone_id} integrity too low",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_too_damaged",
                        "drone_id": drone.drone_id,
                        "integrity": drone.integrity,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            move_target, blocked_event = self._resolve_drone_move_target_ref(state, drone, str(action.target_id))
            if blocked_event is not None:
                self._record_event(state.events, blocked_event)
                return [blocked_event]
            if move_target is None:
                return []
            if drone.location.kind == move_target.kind and drone.location.id == move_target.id:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Drone move blocked: {drone.drone_id} already at {move_target.id}",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_already_at_target",
                        "drone_id": drone.drone_id,
                        "target_id": move_target.id,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            if self._has_active_drone_move_to_target(state, drone.drone_id, move_target):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Drone move blocked: {drone.drone_id} already has an active move to {move_target.id}",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_move_already_queued",
                        "drone_id": drone.drone_id,
                        "target_id": move_target.id,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            if not self._drone_has_min_battery(state, drone, Balance.DRONE_MIN_BATTERY_FOR_TASK):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Move blocked: {drone.drone_id} battery too low",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_low_battery",
                        "drone_id": drone.drone_id,
                        "battery": drone.battery,
                        "threshold": Balance.DRONE_MIN_BATTERY_FOR_TASK,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            return self._enqueue_drone_move_job(state, drone, move_target)

        if isinstance(action, DroneReboot):
            drone = state.ship.drones.get(action.drone_id)
            if not drone:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=action.drone_id),
                    f"Reboot blocked: drone {action.drone_id} not found",
                    data={"message_key": "boot_blocked", "reason": "drone_missing", "drone_id": action.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if drone.status != DroneStatus.DISABLED:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Reboot blocked: drone {drone.drone_id} not disabled",
                    data={"message_key": "boot_blocked", "reason": "drone_not_disabled", "drone_id": drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            pre_events: list[Event] = []
            support_warning = self._emit_drone_bay_support_warning(state, action)
            if support_warning:
                self._record_event(state.events, support_warning)
                pre_events.append(support_warning)
            bay_state = self._drone_bay_state(state)
            eta = Balance.REBOOT_TIME_S * self._drone_bay_eta_mult(state)
            return pre_events + self._enqueue_job(
                state,
                JobType.REBOOT_DRONE,
                TargetRef(kind="drone", id=drone.drone_id),
                owner_id=drone.drone_id,
                eta_s=eta,
                params={"drone_id": drone.drone_id, "bay_state_at_start": bay_state.value if bay_state else ""},
            )

        if isinstance(action, DroneRecall):
            if action.all_drones or action.drone_id is None:
                return self._apply_recall_all(state, emergency=action.emergency)
            if action.emergency:
                return self._apply_emergency_recall_single(state, action, action.drone_id)
            return self._apply_recall_single(state, action, action.drone_id)

        if isinstance(action, Repair):
            drone = state.ship.drones.get(action.drone_id)
            defer_auto_move_confirmation = False
            if not drone:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=action.drone_id),
                    f"Repair blocked: drone {action.drone_id} not found",
                    data={"message_key": "boot_blocked", "reason": "drone_missing", "drone_id": action.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if drone.status != DroneStatus.DEPLOYED:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Repair blocked: {drone.drone_id} not deployed",
                    data={"message_key": "boot_blocked", "reason": "drone_not_deployed", "drone_id": drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if not self._drone_has_min_battery(state, drone, Balance.DRONE_MIN_BATTERY_FOR_TASK):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Repair blocked: {drone.drone_id} battery too low",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_low_battery",
                        "drone_id": drone.drone_id,
                        "battery": drone.battery,
                        "threshold": Balance.DRONE_MIN_BATTERY_FOR_TASK,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            target_drone = state.ship.drones.get(action.system_id)
            if target_drone:
                if target_drone.drone_id == drone.drone_id:
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="drone", id=drone.drone_id),
                        f"Repair blocked: {drone.drone_id} cannot repair itself",
                        data={"message_key": "boot_blocked", "reason": "invalid_target", "drone_id": drone.drone_id},
                    )
                    self._record_event(state.events, event)
                    return [event]
                if (
                    drone.location.kind != target_drone.location.kind
                    or drone.location.id != target_drone.location.id
                ):
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="drone", id=target_drone.drone_id),
                        f"Repair blocked: target drone {target_drone.drone_id} not at operator location",
                        data={
                            "message_key": "boot_blocked",
                            "reason": "drone_target_not_co_located",
                            "drone_id": target_drone.drone_id,
                        },
                    )
                    self._record_event(state.events, event)
                    return [event]
                target_profile = self._drone_profile(state, target_drone)
                if target_drone.integrity >= target_profile.integrity_max_effective:
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.INFO,
                        SourceRef(kind="drone", id=target_drone.drone_id),
                        f"Repair skipped: {target_drone.drone_id} already at full integrity",
                        data={"message_key": "boot_blocked", "reason": "already_nominal", "drone_id": target_drone.drone_id},
                    )
                    self._record_event(state.events, event)
                    return [event]
                repair_amount = self._effective_repair_amount(
                    target_drone.integrity,
                    target_profile.integrity_max_effective,
                    Balance.ACTIVE_REPAIR_DRONE_AMOUNT,
                )
                profile = self._drone_profile(state, drone)
                repair_scrap = self._repair_scrap_cost(
                    repair_amount,
                    Balance.REPAIR_SCRAP_PER_HEALTH,
                    profile.repair_scrap_cost_mult_effective,
                )
                if state.ship.cargo_scrap < repair_scrap:
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="ship", id=state.ship.ship_id),
                        f"Repair blocked: insufficient scrap ({state.ship.cargo_scrap}/{repair_scrap})",
                        data={
                            "message_key": "boot_blocked",
                            "reason": "scrap_insufficient_repair",
                            "scrap_cost": repair_scrap,
                        },
                    )
                    self._record_event(state.events, event)
                    return [event]
                state.ship.cargo_scrap = max(0, state.ship.cargo_scrap - repair_scrap)
                state.ship.manifest_dirty = True
                profile = self._drone_profile(state, drone)
                return self._enqueue_job(
                    state,
                    JobType.REPAIR_DRONE,
                    TargetRef(kind="drone", id=target_drone.drone_id),
                    owner_id=action.drone_id,
                    eta_s=Balance.REPAIR_TIME_S * profile.repair_time_mult_effective,
                    params={
                        "drone_id": action.drone_id,
                        "target_drone_id": target_drone.drone_id,
                        "repair_amount": repair_amount,
                        "repair_scrap": repair_scrap,
                        "repair_fail_p_mult": profile.repair_fail_p_mult_effective,
                        "repair_scrap_cost_mult": profile.repair_scrap_cost_mult_effective,
                    },
                )

            target_system = state.ship.systems.get(action.system_id)
            if not target_system:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=action.system_id),
                    f"Repair blocked: system {action.system_id} not found",
                    data={"message_key": "boot_blocked", "reason": "system_missing", "system_id": action.system_id},
                )
                self._record_event(state.events, event)
                return [event]
            target_system_max_health = self._system_health_max_effective(target_system)
            if target_system.health >= target_system_max_health:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.INFO,
                    SourceRef(kind="ship_system", id=target_system.system_id),
                    f"Repair skipped: {target_system.system_id} already at full integrity",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "already_nominal",
                        "system_id": target_system.system_id,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            target_sector_id = canonical_ship_sector_id(target_system.sector_id)
            drone_sector_id = (
                canonical_ship_sector_id(drone.location.id)
                if drone.location.kind == "ship_sector"
                else str(drone.location.id)
            )
            if drone.location.kind != "ship_sector" or drone_sector_id != target_sector_id:
                if action.auto_move and drone.location.kind == "ship_sector":
                    if not self._drone_has_min_integrity(state, drone, Balance.DRONE_MOVE_MIN_INTEGRITY):
                        event = self._make_event(
                            state,
                            EventType.BOOT_BLOCKED,
                            Severity.WARN,
                            SourceRef(kind="drone", id=drone.drone_id),
                            f"Drone move blocked: {drone.drone_id} integrity too low",
                            data={
                                "message_key": "boot_blocked",
                                "reason": "drone_too_damaged",
                                "drone_id": drone.drone_id,
                                "integrity": drone.integrity,
                            },
                        )
                        self._record_event(state.events, event)
                        return [event]
                    move_target, move_blocked = self._resolve_drone_move_target_ref(state, drone, target_sector_id)
                    if move_blocked is not None:
                        self._record_event(state.events, move_blocked)
                        return [move_blocked]
                    if move_target is not None:
                        pre_events: list[Event] = []
                        if is_critical_power_state(state):
                            if is_critical_system_id(target_system.system_id):
                                info = self._make_event(
                                    state,
                                    EventType.ACTION_WARNING,
                                    Severity.INFO,
                                    SourceRef(kind="ship_system", id=target_system.system_id),
                                    "Emergency recovery override: critical repair authorized",
                                    data={
                                        "message_key": "critical_repair_override",
                                        "system_id": target_system.system_id,
                                        "drone_id": action.drone_id,
                                    },
                                )
                                self._record_event(state.events, info)
                                pre_events.append(info)
                            else:
                                warn = self._make_event(
                                    state,
                                    EventType.ACTION_WARNING,
                                    Severity.WARN,
                                    SourceRef(kind="ship_system", id=target_system.system_id),
                                    "Warning: repairing non-critical systems during critical power state may worsen survival odds",
                                    data={
                                        "message_key": "noncritical_repair_warning",
                                        "system_id": target_system.system_id,
                                        "drone_id": action.drone_id,
                                    },
                                )
                                self._record_event(state.events, warn)
                                pre_events.append(warn)

                        repair_amount = self._effective_repair_amount(
                            target_system.health,
                            target_system_max_health,
                            Balance.ACTIVE_REPAIR_SYSTEM_AMOUNT,
                        )
                        profile = self._drone_profile(state, drone)
                        repair_scrap = self._repair_scrap_cost(
                            repair_amount,
                            Balance.REPAIR_SCRAP_PER_HEALTH,
                            profile.repair_scrap_cost_mult_effective,
                        )
                        if state.ship.cargo_scrap < repair_scrap:
                            event = self._make_event(
                                state,
                                EventType.BOOT_BLOCKED,
                                Severity.WARN,
                                SourceRef(kind="ship", id=state.ship.ship_id),
                                f"Repair blocked: insufficient scrap ({state.ship.cargo_scrap}/{repair_scrap})",
                                data={
                                    "message_key": "boot_blocked",
                                    "reason": "scrap_insufficient_repair",
                                    "scrap_cost": repair_scrap,
                                },
                            )
                            self._record_event(state.events, event)
                            return pre_events + [event]
                        state.ship.cargo_scrap = max(0, state.ship.cargo_scrap - repair_scrap)
                        state.ship.manifest_dirty = True
                        params = {
                            "drone_id": action.drone_id,
                            "repair_amount": repair_amount,
                            "repair_scrap": repair_scrap,
                            "repair_fail_p_mult": profile.repair_fail_p_mult_effective,
                            "repair_scrap_cost_mult": profile.repair_scrap_cost_mult_effective,
                            "required_operator_location_kind": move_target.kind,
                            "required_operator_location_id": move_target.id,
                        }
                        move_events = self._enqueue_drone_move_job(state, drone, move_target)
                        repair_events = self._enqueue_job(
                            state,
                            JobType.REPAIR_SYSTEM,
                            TargetRef(kind="ship_system", id=action.system_id),
                            owner_id=action.drone_id,
                            eta_s=Balance.REPAIR_TIME_S * profile.repair_time_mult_effective,
                            params=params,
                        )
                        return pre_events + move_events + repair_events
                if self._has_active_jobs_for_owner(state, action.drone_id):
                    defer_auto_move_confirmation = True
                else:
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="ship_system", id=target_system.system_id),
                        f"Repair blocked: target system {target_system.system_id} not at operator location",
                        data={
                            "message_key": "boot_blocked",
                            "reason": "system_target_not_co_located",
                            "system_id": target_system.system_id,
                            "drone_id": drone.drone_id,
                            "drone_sector_id": drone_sector_id,
                            "target_sector_id": target_sector_id,
                        },
                    )
                    self._record_event(state.events, event)
                    return [event]

            pre_events: list[Event] = []
            if is_critical_power_state(state):
                if is_critical_system_id(target_system.system_id):
                    info = self._make_event(
                        state,
                        EventType.ACTION_WARNING,
                        Severity.INFO,
                        SourceRef(kind="ship_system", id=target_system.system_id),
                        "Emergency recovery override: critical repair authorized",
                        data={
                            "message_key": "critical_repair_override",
                            "system_id": target_system.system_id,
                            "drone_id": action.drone_id,
                        },
                    )
                    self._record_event(state.events, info)
                    pre_events.append(info)
                else:
                    warn = self._make_event(
                        state,
                        EventType.ACTION_WARNING,
                        Severity.WARN,
                        SourceRef(kind="ship_system", id=target_system.system_id),
                        "Warning: repairing non-critical systems during critical power state may worsen survival odds",
                        data={
                            "message_key": "noncritical_repair_warning",
                            "system_id": target_system.system_id,
                            "drone_id": action.drone_id,
                        },
                    )
                    self._record_event(state.events, warn)
                    pre_events.append(warn)

            repair_amount = self._effective_repair_amount(
                target_system.health,
                target_system_max_health,
                Balance.ACTIVE_REPAIR_SYSTEM_AMOUNT,
            )
            profile = self._drone_profile(state, drone)
            repair_scrap = self._repair_scrap_cost(
                repair_amount,
                Balance.REPAIR_SCRAP_PER_HEALTH,
                profile.repair_scrap_cost_mult_effective,
            )
            if state.ship.cargo_scrap < repair_scrap:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Repair blocked: insufficient scrap ({state.ship.cargo_scrap}/{repair_scrap})",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "scrap_insufficient_repair",
                        "scrap_cost": repair_scrap,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            state.ship.cargo_scrap = max(0, state.ship.cargo_scrap - repair_scrap)
            state.ship.manifest_dirty = True
            params = {
                "drone_id": action.drone_id,
                "repair_amount": repair_amount,
                "repair_scrap": repair_scrap,
                "repair_fail_p_mult": profile.repair_fail_p_mult_effective,
                "repair_scrap_cost_mult": profile.repair_scrap_cost_mult_effective,
                "required_operator_location_kind": "ship_sector",
                "required_operator_location_id": target_sector_id,
            }
            if defer_auto_move_confirmation:
                params["defer_auto_move_confirmation"] = True
            profile = self._drone_profile(state, drone)
            return pre_events + self._enqueue_job(
                state,
                JobType.REPAIR_SYSTEM,
                TargetRef(kind="ship_system", id=action.system_id),
                owner_id=action.drone_id,
                eta_s=Balance.REPAIR_TIME_S * profile.repair_time_mult_effective,
                params=params,
            )

        if isinstance(action, SelfTestRepair):
            system = state.ship.systems.get(action.system_id)
            if not system:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=action.system_id),
                    f"Repair blocked: system {action.system_id} not found",
                    data={"message_key": "boot_blocked", "reason": "system_missing", "system_id": action.system_id},
                )
                self._record_event(state.events, event)
                return [event]
            system_max_health = self._system_health_max_effective(system)
            if system.health >= system_max_health:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.INFO,
                    SourceRef(kind="ship_system", id=system.system_id),
                    f"Repair skipped: {system.system_id} already at full integrity",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "already_nominal",
                        "system_id": system.system_id,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            if not self._has_unlock(state, "selftest_repair"):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    "Repair blocked: self-test rig not installed",
                    data={"message_key": "boot_blocked", "reason": "selftest_not_available"},
                )
                self._record_event(state.events, event)
                return [event]
            repair_amount = self._effective_repair_amount(
                system.health,
                system_max_health,
                Balance.SELFTEST_REPAIR_AMOUNT,
            )
            repair_scrap = self._repair_scrap_cost(
                repair_amount,
                Balance.SELFTEST_REPAIR_SCRAP_PER_HEALTH,
            )
            if state.ship.cargo_scrap < repair_scrap:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Repair blocked: insufficient scrap ({state.ship.cargo_scrap}/{repair_scrap})",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "scrap_insufficient_repair",
                        "scrap_cost": repair_scrap,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            state.ship.cargo_scrap = max(0, state.ship.cargo_scrap - repair_scrap)
            state.ship.manifest_dirty = True
            return self._enqueue_job(
                state,
                JobType.SELFTEST_REPAIR,
                TargetRef(kind="ship_system", id=action.system_id),
                owner_id=None,
                eta_s=Balance.SELFTEST_REPAIR_TIME_S,
                params={
                    "system_id": action.system_id,
                    "repair_amount": repair_amount,
                    "repair_scrap": repair_scrap,
                },
            )

        if isinstance(action, DroneSurvey):
            drone = state.ship.drones.get(action.drone_id)
            if not drone:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=action.drone_id),
                    f"Survey blocked: drone {action.drone_id} not found",
                    data={"message_key": "boot_blocked", "reason": "drone_missing", "drone_id": action.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if drone.status != DroneStatus.DEPLOYED:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Survey blocked: {drone.drone_id} not deployed",
                    data={"message_key": "boot_blocked", "reason": "drone_not_deployed", "drone_id": drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if not self._drone_has_min_battery(state, drone, Balance.DRONE_MIN_BATTERY_FOR_TASK):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Survey blocked: {drone.drone_id} battery too low",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_low_battery",
                        "drone_id": drone.drone_id,
                        "battery": drone.battery,
                        "threshold": Balance.DRONE_MIN_BATTERY_FOR_TASK,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            node_id = action.node_id or self._drone_world_node(drone)
            if not node_id:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Survey blocked: {drone.drone_id} not at a node",
                    data={"message_key": "boot_blocked", "reason": "not_docked", "drone_id": drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            node = state.world.space.nodes.get(node_id)
            if not node:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=node_id),
                    f"Survey blocked: node {node_id} not found",
                    data={"message_key": "boot_blocked", "reason": "node_missing", "node_id": node_id},
                )
                self._record_event(state.events, event)
                return [event]
            if drone.location.kind != "world_node" or drone.location.id != node_id:
                loc = f"{drone.location.kind}:{drone.location.id}"
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Survey blocked: {drone.drone_id} not at node {node_id} (current {loc})",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_not_at_node",
                        "node_id": node_id,
                        "drone_loc": loc,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            if state.ship.docked_node_id != node_id:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=node_id),
                    f"Survey blocked: ship not docked at {node_id}",
                    data={"message_key": "boot_blocked", "reason": "ship_not_docked", "node_id": node_id},
                )
                self._record_event(state.events, event)
                return [event]
            profile = self._drone_profile(state, drone)
            return self._enqueue_job(
                state,
                JobType.SURVEY_DRONE,
                TargetRef(kind="world_node", id=node_id),
                owner_id=action.drone_id,
                eta_s=Balance.DRONE_SURVEY_TIME_S * profile.survey_time_mult_effective,
                params={"node_id": node_id, "drone_id": action.drone_id},
            )

        if isinstance(action, SalvageDrone):
            drone = state.ship.drones.get(action.drone_id)
            if not drone:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=action.drone_id),
                    f"Salvage blocked: drone {action.drone_id} not found",
                    data={"message_key": "boot_blocked", "reason": "drone_missing", "drone_id": action.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if drone.status != DroneStatus.DEPLOYED:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Salvage blocked: {drone.drone_id} not deployed",
                    data={"message_key": "boot_blocked", "reason": "drone_not_deployed", "drone_id": drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if not self._drone_has_min_battery(state, drone, Balance.DRONE_MIN_BATTERY_FOR_TASK):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Salvage blocked: {drone.drone_id} battery too low",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_low_battery",
                        "drone_id": drone.drone_id,
                        "battery": drone.battery,
                        "threshold": Balance.DRONE_MIN_BATTERY_FOR_TASK,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            node_id = action.node_id or self._drone_world_node(drone)
            if not node_id:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Salvage blocked: {drone.drone_id} not at a node",
                    data={"message_key": "boot_blocked", "reason": "not_docked", "drone_id": drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            node = state.world.space.nodes.get(node_id)
            if not node:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=node_id),
                    f"Salvage blocked: node {node_id} not found",
                    data={"message_key": "boot_blocked", "reason": "node_missing", "node_id": node_id},
                )
                self._record_event(state.events, event)
                return [event]
            if drone.location.kind != "world_node" or drone.location.id != node_id:
                loc = f"{drone.location.kind}:{drone.location.id}"
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Salvage blocked: {drone.drone_id} not at node {node_id} (current {loc})",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_not_at_node",
                        "node_id": node_id,
                        "drone_loc": loc,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            if state.ship.docked_node_id != node_id:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=node_id),
                    f"Salvage blocked: ship not docked at {node_id}",
                    data={"message_key": "boot_blocked", "reason": "ship_not_docked", "node_id": node_id},
                )
                self._record_event(state.events, event)
                return [event]
            if node.recoverable_drones_count <= 0:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=node_id),
                    "No recoverable drones available",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "recoverable_drones_empty",
                        "node_id": node_id,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            available = int(node.recoverable_drones_count)
            eta = Balance.DRONE_SALVAGE_DRONE_BASE_TIME_S + Balance.DRONE_SALVAGE_DRONE_PER_UNIT_S * available
            return self._enqueue_job(
                state,
                JobType.SALVAGE_DRONE,
                TargetRef(kind="world_node", id=node_id),
                owner_id=action.drone_id,
                eta_s=eta,
                params={
                    "node_id": node_id,
                    "drone_id": action.drone_id,
                    "available_at_enqueue": available,
                },
            )

        if isinstance(action, SalvageScrap):
            drone = state.ship.drones.get(action.drone_id)
            if not drone:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=action.drone_id),
                    f"Salvage blocked: drone {action.drone_id} not found",
                    data={"message_key": "boot_blocked", "reason": "drone_missing", "drone_id": action.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if drone.status != DroneStatus.DEPLOYED:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Salvage blocked: {drone.drone_id} not deployed",
                    data={"message_key": "boot_blocked", "reason": "drone_not_deployed", "drone_id": drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if not self._drone_has_min_battery(state, drone, Balance.DRONE_MIN_BATTERY_FOR_TASK):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Salvage blocked: {drone.drone_id} battery too low",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_low_battery",
                        "drone_id": drone.drone_id,
                        "battery": drone.battery,
                        "threshold": Balance.DRONE_MIN_BATTERY_FOR_TASK,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            node_id = action.node_id or self._drone_world_node(drone)
            if not node_id:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Salvage blocked: {drone.drone_id} not at a node",
                    data={"message_key": "boot_blocked", "reason": "not_docked", "drone_id": drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            node = state.world.space.nodes.get(node_id)
            if not node:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=node_id),
                    f"Salvage blocked: node {node_id} not found",
                    data={"message_key": "boot_blocked", "reason": "node_missing", "node_id": node_id},
                )
                self._record_event(state.events, event)
                return [event]
            if drone.location.kind != "world_node" or drone.location.id != node_id:
                loc = f"{drone.location.kind}:{drone.location.id}"
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Salvage blocked: {drone.drone_id} not at node {node_id} (current {loc})",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_not_at_node",
                        "node_id": node_id,
                        "drone_loc": loc,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            if state.ship.docked_node_id != node_id:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=node_id),
                    f"Salvage blocked: ship not docked at {node_id}",
                    data={"message_key": "boot_blocked", "reason": "ship_not_docked", "node_id": node_id},
                )
                self._record_event(state.events, event)
                return [event]
            if action.amount <= 0:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=node_id),
                    "Salvage blocked: amount must be > 0",
                    data={"message_key": "boot_blocked", "reason": "invalid_amount", "node_id": node_id},
                )
                self._record_event(state.events, event)
                return [event]
            effective = min(action.amount, node.salvage_scrap_available)
            if effective <= 0:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=node_id),
                    "No scrap available",
                    data={"message_key": "boot_blocked", "reason": "scrap_empty", "node_id": node_id},
                )
                self._record_event(state.events, event)
                return [event]
            profile = self._drone_profile(state, drone)
            cargo_capacity = max(0.001, float(profile.cargo_capacity_effective))
            eta = Balance.DRONE_SALVAGE_SCRAP_BASE_LOAD_TIME_S * (float(effective) / cargo_capacity)
            eta = max(1.0, eta)
            return self._enqueue_job(
                state,
                JobType.SALVAGE_SCRAP,
                TargetRef(kind="world_node", id=node_id),
                owner_id=action.drone_id,
                eta_s=eta,
                params={
                    "node_id": node_id,
                    "requested": action.amount,
                    "effective": effective,
                    "available": node.salvage_scrap_available,
                    "drone_id": action.drone_id,
                    "cargo_capacity_effective": cargo_capacity,
                },
            )

        if isinstance(action, SalvageModule):
            drone = state.ship.drones.get(action.drone_id)
            if not drone:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=action.drone_id),
                    f"Salvage blocked: drone {action.drone_id} not found",
                    data={"message_key": "boot_blocked", "reason": "drone_missing", "drone_id": action.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if drone.status != DroneStatus.DEPLOYED:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Salvage blocked: {drone.drone_id} not deployed",
                    data={"message_key": "boot_blocked", "reason": "drone_not_deployed", "drone_id": drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if not self._drone_has_min_battery(state, drone, Balance.DRONE_MIN_BATTERY_FOR_TASK):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Salvage blocked: {drone.drone_id} battery too low",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_low_battery",
                        "drone_id": drone.drone_id,
                        "battery": drone.battery,
                        "threshold": Balance.DRONE_MIN_BATTERY_FOR_TASK,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            node_id = action.node_id or self._drone_world_node(drone)
            if not node_id:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Salvage blocked: {drone.drone_id} not at a node",
                    data={"message_key": "boot_blocked", "reason": "not_docked", "drone_id": drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            node = state.world.space.nodes.get(node_id)
            if not node:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=node_id),
                    f"Salvage blocked: node {node_id} not found",
                    data={"message_key": "boot_blocked", "reason": "node_missing", "node_id": node_id},
                )
                self._record_event(state.events, event)
                return [event]
            if drone.location.kind != "world_node" or drone.location.id != node_id:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Salvage blocked: {drone.drone_id} not at node {node_id}",
                    data={"message_key": "boot_blocked", "reason": "not_docked", "node_id": node_id},
                )
                self._record_event(state.events, event)
                return [event]
            if state.ship.docked_node_id != node_id:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=node_id),
                    f"Salvage blocked: ship not docked at {node_id}",
                    data={"message_key": "boot_blocked", "reason": "not_docked", "node_id": node_id},
                )
                self._record_event(state.events, event)
                return [event]
            eta = Balance.SALVAGE_MODULE_TIME_S
            return self._enqueue_job(
                state,
                JobType.SALVAGE_MODULE,
                TargetRef(kind="world_node", id=node_id),
                owner_id=action.drone_id,
                eta_s=eta,
                params={"node_id": node_id, "drone_id": action.drone_id},
            )

        if isinstance(action, SalvageData):
            drone = state.ship.drones.get(action.drone_id)
            if not drone:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=action.drone_id),
                    f"Salvage blocked: drone {action.drone_id} not found",
                    data={"message_key": "boot_blocked", "reason": "drone_missing", "drone_id": action.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if drone.status != DroneStatus.DEPLOYED:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Salvage blocked: {drone.drone_id} not deployed",
                    data={"message_key": "boot_blocked", "reason": "drone_not_deployed", "drone_id": drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            if not self._drone_has_min_battery(state, drone, Balance.DRONE_MIN_BATTERY_FOR_TASK):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Salvage blocked: {drone.drone_id} battery too low",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_low_battery",
                        "drone_id": drone.drone_id,
                        "battery": drone.battery,
                        "threshold": Balance.DRONE_MIN_BATTERY_FOR_TASK,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            node_id = action.node_id or self._drone_world_node(drone)
            if not node_id:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Salvage blocked: {drone.drone_id} not at a node",
                    data={"message_key": "boot_blocked", "reason": "not_docked", "drone_id": drone.drone_id},
                )
                self._record_event(state.events, event)
                return [event]
            node = state.world.space.nodes.get(node_id)
            if not node:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=node_id),
                    f"Salvage blocked: node {node_id} not found",
                    data={"message_key": "boot_blocked", "reason": "node_missing", "node_id": node_id},
                )
                self._record_event(state.events, event)
                return [event]
            if "salvage_data" not in information_capabilities(node.kind):
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=node_id),
                    f"Salvage blocked: node {node_id} has no data interfaces",
                    data={"message_key": "boot_blocked", "reason": "node_invalid", "node_id": node_id},
                )
                self._record_event(state.events, event)
                return [event]
            if drone.location.kind != "world_node" or drone.location.id != node_id:
                loc = f"{drone.location.kind}:{drone.location.id}"
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Salvage blocked: {drone.drone_id} not at node {node_id} (current {loc})",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "drone_not_at_node",
                        "node_id": node_id,
                        "drone_loc": loc,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            if state.ship.docked_node_id != node_id:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=node_id),
                    f"Salvage blocked: ship not docked at {node_id}",
                    data={"message_key": "boot_blocked", "reason": "ship_not_docked", "node_id": node_id},
                )
                self._record_event(state.events, event)
                return [event]
            eta = Balance.SALVAGE_DATA_TIME_S
            return self._enqueue_job(
                state,
                JobType.SALVAGE_DATA,
                TargetRef(kind="world_node", id=node_id),
                owner_id=action.drone_id,
                eta_s=eta,
                params={"node_id": node_id, "drone_id": action.drone_id},
            )

        if isinstance(action, Boot):
            service_name = action.service_name
            if service_name == "sensors":
                service_name = "sensord"
            system = self._find_system_by_service(state.ship.systems.values(), service_name)
            if not system or not system.service or not system.service.is_installed:
                available_list = self._available_services(state)
                available = ", ".join(available_list)
                suggestion = self._suggest_service(service_name, available_list)
                suffix = f" Did you mean '{suggestion}'?" if suggestion else ""
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Unknown service '{action.service_name}'. Available: {available}.{suffix}",
                    data={
                        "message_key": "boot_blocked",
                        "reason": "service_missing",
                        "service": action.service_name,
                        "available": available,
                        "suggestion": suggestion or "",
                    },
                )
                self._record_event(state.events, event)
                return [event]
            if system.service.is_running:
                event = self._make_event(
                    state,
                    EventType.SERVICE_ALREADY_RUNNING,
                    Severity.INFO,
                    SourceRef(kind="ship_system", id=system.system_id),
                    f"Service already running: {service_name}",
                    data={
                        "message_key": "service_already_running",
                        "service": service_name,
                        "system_id": system.system_id,
                    },
                )
                self._record_event(state.events, event)
                return [event]
            if self._dependencies_blocked(state.ship.systems, system.dependencies, unlimited_power=state.os.god_active):
                dep_detail = self._first_unmet_dependency(state.ship.systems, system.dependencies, unlimited_power=state.os.god_active)
                if dep_detail:
                    dep_target, dep_required, dep_current = dep_detail
                    msg = (
                        f"Boot blocked: {service_name} requires {dep_target}>={dep_required} "
                        f"(current={dep_current})"
                    )
                    data = {
                        "message_key": "boot_blocked",
                        "reason": "deps_unmet",
                        "service": service_name,
                        "dep_target": dep_target,
                        "dep_required": dep_required,
                        "dep_current": dep_current,
                    }
                else:
                    msg = f"Boot blocked: unmet dependencies for {service_name}"
                    data = {
                        "message_key": "boot_blocked",
                        "reason": "deps_unmet",
                        "service": service_name,
                        "dep_target": "unknown",
                        "dep_required": "unknown",
                        "dep_current": "unknown",
                    }
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    msg,
                    data=data,
                )
                self._record_event(state.events, event)
                return [event]

            if self._boot_owner_unavailable(system):
                event = self._make_event(
                    state, EventType.BOOT_BLOCKED, Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    f"Boot blocked: {service_name} owner unavailable",
                    data={"message_key": "boot_blocked", "reason": "service_owner_unavailable", "service": service_name},
                )
                self._record_event(state.events, event)
                return [event]

            return self._enqueue_job(
                state,
                JobType.BOOT_SERVICE,
                TargetRef(kind="service", id=service_name),
                owner_id=None,
                eta_s=system.service.boot_time_s,
                params={"system_id": system.system_id},
            )

        return []

    def _process_jobs(self, state: GameState, dt: float) -> list[Event]:
        """Historical per-job order, composed from the causal scheduler steps.

        Unlike an interval batch, each job is resolved before the next job is
        prepared. This preserves the public scheduler's observable ordering.
        """
        events: list[Event] = []
        jobs_state = state.jobs
        completed: list[str] = []
        context = self._job_activation_context(state)
        for job_id in list(jobs_state.active_job_ids):
            disposition, prepared_events = self._prepare_job_at_boundary(state, job_id, context)
            events.extend(prepared_events)
            if disposition == "terminal":
                completed.append(job_id)
                continue
            if disposition != "run":
                continue
            interval = _JobInterval(id(state), (job_id,), causal=False)
            self._advance_job_timers(state, interval, dt)
            finished_events, finished = self._resolve_job_interval(state, interval, remove_terminal=False)
            events.extend(finished_events)
            if job_id in finished:
                completed.append(job_id)
        for job_id in completed:
            if job_id in jobs_state.active_job_ids:
                jobs_state.active_job_ids.remove(job_id)
        return events

    def _job_activation_context(self, state: GameState) -> _JobActivationContext:
        context = _JobActivationContext()
        for job_id in list(state.jobs.active_job_ids):
            job = state.jobs.jobs.get(job_id)
            if not job or job.status != JobStatus.RUNNING:
                continue
            if job.owner_id:
                context.running_owners.add(job.owner_id)
            if job.job_type == JobType.ROUTE_SOLVE:
                context.route_solve_running = True
        return context

    def _prepare_job_at_boundary(
        self, state: GameState, job_id: str, context: _JobActivationContext, *,
        ordinary_causal: bool = False,
    ) -> tuple[str, list[Event]]:
        """Apply productive activation, reserve and interruption checks once.

        Returns run, skip or terminal. A skipped job may be awaiting owner or
        confirmation; only run jobs belong in the following interval slice.
        """
        job = state.jobs.jobs.get(job_id)
        if not job or job.status in (JobStatus.COMPLETED, JobStatus.CANCELLED, JobStatus.FAILED):
            return "terminal", []
        if ordinary_causal:
            interrupted = self._interrupt_disabled_drone_job(state, job)
            if interrupted is not None:
                return "terminal", [interrupted]
        if job.status == JobStatus.QUEUED:
            if job.owner_id and job.owner_id in context.running_owners:
                return "skip", []
            if job.job_type == JobType.ROUTE_SOLVE and context.route_solve_running:
                return "skip", []
        required = self._drone_task_reserve_requirement(state, job)
        if required is not None:
            events = self._cancel_drone_task_for_return(state, job)
            events.append(self._drone_reserve_block_event(state, job.owner_id, required))
            events.extend(self._enqueue_drone_autorecall(state, state.ship.drones[job.owner_id]))
            return "skip", events
        if job.status == JobStatus.QUEUED:
            job.status = JobStatus.RUNNING
            if job.owner_id:
                context.running_owners.add(job.owner_id)
            if job.job_type == JobType.ROUTE_SOLVE:
                context.route_solve_running = True
        interrupted = self._check_job_interruption(state, job)
        if interrupted is not None:
            if str(interrupted.data.get("reason", "")) == "repair_auto_move_confirmation_required":
                return "skip", [interrupted]
            job.status = JobStatus.FAILED
            return "terminal", [interrupted]
        if bool(job.params.get("awaiting_auto_move_confirmation")):
            return "skip", []
        self._ensure_emergency_hazard_threshold(state, job)
        return "run", []

    @staticmethod
    def _emergency_hazard_rate(job: Job) -> float:
        p = max(0.0, min(1.0, job.risk.p_fail_per_s))
        if not math.isfinite(job.risk.p_fail_per_s):
            raise ValueError("emergency failure probability must be finite")
        return math.inf if p == 1.0 else -math.log1p(-p)

    def _ensure_emergency_hazard_threshold(self, state: GameState, job: Job) -> None:
        if (job.params.get("emergency") and job.status == JobStatus.RUNNING
                and job.eta_s > 0 and self._emergency_hazard_rate(job) > 0
                and job.emergency_hazard_threshold is None):
            # Keep the job's draw independent of the enclosing tick's endpoint.
            # The ordinary scheduler still prepares at that endpoint until B2.
            job.emergency_hazard_threshold = self._emergency_threshold_for_job(state, job)

    @staticmethod
    def _emergency_threshold_for_job(state: GameState, job: Job) -> float:
        seed = f"{state.meta.rng_seed}:emergency:{job.internal_id or job.job_id}"
        return -math.log1p(-random.Random(seed).random())

    def _next_emergency_failure_s(self, job: Job) -> float | None:
        """Read-only remaining G exposure until a running job's failure cut."""
        if (job.status != JobStatus.RUNNING or not job.params.get("emergency")
                or job.params.get("awaiting_auto_move_confirmation")
                or job.eta_s <= 0 or job.emergency_hazard_threshold is None):
            return None
        rate = self._emergency_hazard_rate(job)
        if rate == 0.0:
            return None
        remaining = job.emergency_hazard_threshold - job.emergency_hazard_accumulated
        if remaining <= 0:
            return 0.0
        if rate == math.inf:
            return 0.0
        at = remaining / rate
        # Compare the actual durations before any clock-resolution handling.
        # The causal coordinator rejects positive cuts that cannot advance G.
        return at if at <= job.eta_s else None

    def _begin_job_interval(
        self, state: GameState, *, ordinary_causal: bool = False,
    ) -> tuple[_JobInterval, list[Event]]:
        """Activate eligible jobs at this instant, without advancing ETA or RNG.

        A future causal consumer must record returned events, integrate the
        preceding interval, then advance and resolve this one-use slice.
        Calling this again after resolution reevaluates newly unblocked queues.
        """
        events: list[Event] = []
        if ordinary_causal:
            # Remove disabled operators before computing owner occupancy, so
            # a queued recovery reboot can start at this same instant.
            for job_id in list(state.jobs.active_job_ids):
                job = state.jobs.jobs.get(job_id)
                if job is not None:
                    interrupted = self._interrupt_disabled_drone_job(state, job)
                    if interrupted is not None:
                        events.append(interrupted)
        context = self._job_activation_context(state)
        running: list[str] = []
        terminal: list[str] = []
        for job_id in list(state.jobs.active_job_ids):
            disposition, prepared_events = self._prepare_job_at_boundary(
                state, job_id, context, ordinary_causal=ordinary_causal)
            events.extend(prepared_events)
            if disposition == "run":
                running.append(job_id)
            elif disposition == "terminal":
                terminal.append(job_id)
        for job_id in terminal:
            if job_id in state.jobs.active_job_ids:
                state.jobs.active_job_ids.remove(job_id)
        return _JobInterval(id(state), tuple(running), causal=True), events

    def _next_job_completion_s(self, state: GameState, interval: _JobInterval) -> float | None:
        """Earliest current RUNNING completion or emergency failure cut.

        Read-only conditional candidate: interruptions may prevent either
        outcome. Unrelated jobs count because they may unblock queued work.
        """
        if interval.state_id != id(state) or interval.dt_s is not None or interval.resolved:
            raise ValueError("job interval is stale or belongs to another state")
        raw_etas = [state.jobs.jobs[key].eta_s for key in interval.job_keys]
        if any(not math.isfinite(eta) for eta in raw_etas):
            raise ValueError("job ETA must be finite")
        etas = [max(0.0, eta) for eta in raw_etas]
        failures = [cut for key in interval.job_keys
                    if (cut := self._next_emergency_failure_s(
                        state.jobs.jobs[key])) is not None]
        return min(etas + failures) if etas or failures else None

    def _ordinary_causal_radiation_geometry(
        self, state: GameState, start_t: float, duration: float,
    ) -> tuple[RadiationProfile, MotionSegment]:
        """Use the same local coast and ambient endpoints for forecast and debit."""
        if state.ship.in_transit and state.ship.arrival_t > state.ship.transit_start_t:
            nodes = state.world.space.nodes
            origin = nodes.get(state.ship.transit_from)
            destination = nodes.get(state.ship.transit_to)
            if origin is not None and destination is not None:
                first = max(0.0, float(origin.radiation_rad_per_s))
                last = max(0.0, float(destination.radiation_rad_per_s))
                def at(clock: float) -> float:
                    fraction = self._clamp((clock - state.ship.transit_start_t) /
                                           (state.ship.arrival_t - state.ship.transit_start_t))
                    return max(0.0, first + (last - first) * fraction)
                start_rad, end_rad = at(start_t), at(start_t + duration)
            else:
                start_rad = end_rad = self._compute_env_radiation_rad_per_s(state)
        else:
            start_rad = end_rad = self._compute_env_radiation_rad_per_s(state)
        beta = (Balance.LOCAL_TRAVEL_SPEED_KM_S / SPEED_OF_LIGHT_KM_S
                if state.ship.in_transit and state.ship.last_travel_is_local
                else state.ship.transit_speed_ly_per_year if state.ship.in_transit
                else 0.0)
        segment = coast_for(MotionState(0.0, 0.0, beta, 0.0), duration)
        distance = sample_segment(segment, duration).distance_m
        if state.ship.in_transit and start_rad != end_rad and distance == 0.0:
            raise OrdinaryCausalBlocked("varying legacy radiation has no physical interval")
        profile = RadiationProfile(0.0, distance if distance > 0.0 else 1.0,
                                   start_rad, end_rad)
        return profile, segment

    def _drone_battery_causal_limits(self, state: GameState) -> list[TemporalLimit]:
        """Shared G-time deployed-drone cuts for ordinary and physical motion."""
        limits: list[TemporalLimit] = []
        if state.os.god_active:
            return limits
        rate = Balance.DRONE_BATTERY_IDLE_DRAIN_DEPLOYED_PER_S
        if rate <= 0.0:
            return limits
        for drone_id in sorted(state.ship.drones):
            drone = state.ship.drones[drone_id]
            if drone.status != DroneStatus.DEPLOYED:
                continue
            low = (self._drone_profile(state, drone).battery_max_effective
                   * Balance.DRONE_LOW_BATTERY_THRESHOLD)
            if not drone.low_battery_warned and drone.battery > low:
                limits.append(TemporalLimit(
                    f"drone_low_battery:{drone_id}", "galactic",
                    (drone.battery - low) / rate,
                    validity="deployed_idle_drain"))
            if drone.battery > 0.0:
                limits.append(TemporalLimit(
                    f"drone_battery_empty:{drone_id}", "galactic",
                    drone.battery / rate, validity="deployed_idle_drain"))
            if (drone.autorecall_enabled
                    and not self._drone_has_active_job(
                        state, drone_id, JobType.RECALL_DRONE)):
                reserve = self._drone_return_reserve(state, drone) + 1e-12
                if drone.battery > reserve:
                    limits.append(TemporalLimit(
                        f"drone_return_reserve:{drone_id}", "galactic",
                        (drone.battery - reserve) / rate,
                        validity="fixed_idle_drain_and_return_reserve"))
        return limits

    def _drone_radiation_causal_limits(
        self, state: GameState, profile: RadiationProfile,
        segment: MotionSegment, start_s: float, duration_s: float,
    ) -> list[TemporalLimit]:
        """Shared drone dose, bay decon and integrity cuts on a motion leg."""
        limits: list[TemporalLimit] = []
        if duration_s <= 0.0 or not state.ship.drones:
            return limits
        def exposure_at(elapsed: float) -> float:
            return integrate_segment_radiation(
                profile, segment, start_s, start_s + elapsed,
                state.ship.hull_integrity, in_transit=(state.ship.in_transit
                    or state.ship.physical_transit is not None),
                hibernating=state.ship.is_hibernating,
                god_active=state.os.god_active).environmental_galactic_rad
        dose_over_leg = exposure_at(duration_s)
        decon_rate = float(self._drone_bay_support_snapshot(state)["decon_rate"])
        for drone_id in sorted(state.ship.drones):
            drone = state.ship.drones[drone_id]
            if drone.status == DroneStatus.DOCKED:
                if decon_rate > 0.0:
                    for threshold in (0.0, Balance.RAD_LEVEL_DRONE_DOSE_ELEVATED,
                                      Balance.RAD_LEVEL_DRONE_DOSE_HIGH,
                                      Balance.RAD_LEVEL_DRONE_DOSE_EXTREME):
                        target = (math.nextafter(threshold, -math.inf)
                                  if threshold > 0 else threshold)
                        if 0.0 <= target < drone.dose_rad:
                            limits.append(TemporalLimit(
                                f"drone_decon:{drone_id}", "galactic",
                                (drone.dose_rad - target) / decon_rate,
                                validity="bay_decontamination"))
                continue
            if not state.os.god_active and drone.shield_factor > 0.0 and dose_over_leg > 0.0:
                for threshold in sorted({Balance.DRONE_RAD_DOSE_WARN,
                                         Balance.DRONE_RAD_DOSE_HIGH,
                                         Balance.DRONE_RAD_DOSE_CRITICAL,
                                         Balance.RAD_LEVEL_DRONE_DOSE_ELEVATED,
                                         Balance.RAD_LEVEL_DRONE_DOSE_HIGH,
                                         Balance.RAD_LEVEL_DRONE_DOSE_EXTREME}):
                    needed = (threshold - drone.dose_rad) / drone.shield_factor
                    if not 0.0 < needed <= dose_over_leg:
                        continue
                    low, high = 0.0, duration_s
                    for _ in range(60):
                        middle = (low + high) / 2.0
                        if exposure_at(middle) >= needed:
                            high = middle
                        else:
                            low = middle
                    limits.append(TemporalLimit(
                        f"drone_dose:{drone_id}", "galactic", high,
                        validity="integrated_environmental_dose"))
            if not state.os.god_active and Balance.DRONE_BASE_DECAY_PER_S > 0.0:
                decay = (Balance.DRONE_BASE_DECAY_PER_S
                         * self._drone_rad_decay_mult(drone.dose_rad))
                if drone.integrity > 0.0:
                    limits.append(TemporalLimit(
                        f"drone_integrity:{drone_id}", "galactic",
                        drone.integrity / decay,
                        validity="current_dose_decay_band"))
                maximum = max(0.000001, float(
                    self._drone_profile(state, drone).integrity_max_effective))
                recall_minimum = Balance.DRONE_RECALL_MIN_INTEGRITY * maximum
                for _ in range(8):
                    if recall_minimum / maximum >= Balance.DRONE_RECALL_MIN_INTEGRITY:
                        break
                    recall_minimum = math.nextafter(recall_minimum, math.inf)
                else:
                    raise OrdinaryCausalBlocked("drone recall integrity gate is not representable")
                for _ in range(8):
                    prior = math.nextafter(recall_minimum, -math.inf)
                    if prior / maximum < Balance.DRONE_RECALL_MIN_INTEGRITY:
                        break
                    recall_minimum = prior
                else:
                    raise OrdinaryCausalBlocked("drone recall integrity gate is not representable")
                below_recall = math.nextafter(recall_minimum, -math.inf)
                if drone.integrity > below_recall:
                    limits.append(TemporalLimit(
                        f"drone_recall_integrity:{drone_id}", "galactic",
                        (drone.integrity - below_recall) / decay,
                        validity="effective_integrity_recall_gate"))
        return limits

    def _select_ordinary_boundary(
        self, state: GameState, horizon_s: float, interval: _JobInterval, *,
        resolved_electrical: frozenset = frozenset(),
        seen_zero_selections: tuple = (),
        coordinate_opportunities: bool = False,
    ):
        """Read-only cut for a prepared ordinary candidate, not a productive tick.

        The caller owns job preparation and zero-time resolution in its future
        transaction. This forecast never activates a queue or draws risk.
        """
        if state.ship.physical_transit is not None:
            raise ValueError("ordinary selector requires rest or legacy transit")
        if (interval.state_id != id(state) or not interval.causal
                or interval.dt_s is not None or interval.resolved):
            raise ValueError("ordinary selector requires a current prepared job interval")
        if state.ship.in_transit and state.ship.arrival_t > state.clock.t:
            beta = (Balance.LOCAL_TRAVEL_SPEED_KM_S / SPEED_OF_LIGHT_KM_S
                    if state.ship.last_travel_is_local
                    else state.ship.transit_speed_ly_per_year)
        else:
            beta = 0.0
        proper_rate = proper_time_interval(1.0, beta)
        limits: list[TemporalLimit] = []
        if coordinate_opportunities:
            if Balance.LORE_SCHEDULER_ENABLED:
                lore_at = state.world.lore_placements.next_non_forced_eval_t
                if state.clock.t < lore_at <= state.clock.t + horizon_s:
                    limits.append(TemporalLimit(
                        "narrative_evaluation", "galactic", lore_at - state.clock.t,
                        validity="scheduled_non_forced_evaluation"))
            limits.extend(self._ordinary_radio_window_limits(state, horizon_s))
        if state.ship.in_transit:
            limits.append(TemporalLimit(
                "local_arrival", "galactic",
                max(0.0, state.ship.arrival_t - state.clock.t),
                validity="legacy_arrival_t"))
        life_support = state.ship.systems.get("life_support")
        if (life_support is not None and life_support.state == SystemState.OFFLINE
                and not state.os.terminal_lock):
            limits.append(TemporalLimit(
                "life_support_grace_expiry", "galactic",
                max(0.0, Balance.LIFE_SUPPORT_CRITICAL_GRACE_S
                    - state.ship.life_support_offline_s),
                validity="life_support_stays_offline"))
        snapshot = capture_power_snapshot(
            state, self._compute_p_gen(state), self._compute_load_kw(state))
        limits.extend(power_limits(snapshot, resolved=resolved_electrical))
        distribution = state.ship.systems.get("energy_distribution")
        if (distribution and distribution.state in {SystemState.DAMAGED, SystemState.CRITICAL}
                and state.clock.t < Balance.BUS_INSTABILITY_AFTER_S
                <= state.clock.t + horizon_s):
            limits.append(TemporalLimit(
                "power_bus_instability", "galactic",
                Balance.BUS_INSTABILITY_AFTER_S - state.clock.t,
                validity="damaged_distribution_at_absolute_g_time"))
        # Alert comparisons use strict lower bounds. Select the first
        # representable instant on the new side, including descending cuts.
        rate = battery_rate_kwh_per_proper_s(snapshot)
        if rate and snapshot.capacity_kwh > 0:
            def first_change(predicate):
                initial = predicate(0.0)
                if predicate(horizon_s * proper_rate) == initial:
                    return None
                first_clock_step = math.nextafter(state.clock.t, math.inf) - state.clock.t
                if first_clock_step <= horizon_s and predicate(first_clock_step * proper_rate) != initial:
                    return first_clock_step
                lo, hi = min(first_clock_step, horizon_s), horizon_s
                for _ in range(80):
                    mid = lo + (hi - lo) / 2.0
                    if mid == lo or mid == hi:
                        break
                    if predicate(mid * proper_rate) == initial:
                        lo = mid
                    else:
                        hi = mid
                return hi
            for name, threshold in (("alert_soc_10", .10), ("alert_soc_25", .25)):
                cut = first_change(lambda p, threshold=threshold:
                                   energy_at(snapshot, p) / snapshot.capacity_kwh < threshold)
                if cut is not None and cut > 0:
                    limits.append(TemporalLimit(name, "galactic", cut,
                                                validity="alert_soc_classification"))
            for name, threshold in (("alert_quality_low", Balance.LOW_POWER_QUALITY_THRESHOLD),
                                    ("alert_quality_critical", Balance.POWER_QUALITY_COLLAPSE_THRESHOLD)):
                cut = first_change(lambda p, threshold=threshold:
                                   quality_at(snapshot, p) < threshold)
                if cut is not None and cut > 0:
                    limits.append(TemporalLimit(name, "galactic", cut,
                                                validity="alert_quality_classification"))
        limits.extend(self._drone_battery_causal_limits(state))
        for key in interval.job_keys:
            job = state.jobs.jobs[key]
            if job.status != JobStatus.RUNNING:
                raise ValueError("prepared job changed status before ordinary forecast")
            failure = self._next_emergency_failure_s(job)
            if failure is not None:
                limits.append(TemporalLimit("job_failure", "galactic", failure,
                                            job_id=key, validity="running_emergency_exposure"))
            limits.append(TemporalLimit("job_completion", "galactic",
                                        max(0.0, job.eta_s), job_id=key,
                                        validity="running_if_uninterrupted"))
        preliminary = select_duration_boundary(
            state.clock.t, state.clock.ship_elapsed_s, horizon_s, tuple(limits),
            proper_per_galactic_s=proper_rate,
            seen_zero_selections=seen_zero_selections)
        if preliminary.advance_galactic_s == 0.0:
            return preliminary
        duration = preliminary.advance_galactic_s
        profile, segment = self._ordinary_causal_radiation_geometry(
            state, state.clock.t, duration)
        limits.extend(self._drone_radiation_causal_limits(
            state, profile, segment, 0.0, duration))
        radiological = radiation_limits(
            profile, segment, 0.0, state.ship.hull_integrity,
            in_transit=state.ship.in_transit,
            hibernating=state.ship.is_hibernating, god_active=state.os.god_active)
        # Zero classification checks describe the current snapshot. Alerts are
        # already sampled here; only positive changes require a duration cut.
        limits.extend(limit for limit in radiological
                      if limit.time_s is None or limit.time_s > 0.0)
        # A descending equality still belongs to the upper level. The shared
        # radiation limits also serve physical travel; select the effective
        # alert change locally without changing those physical boundaries.
        def first_radiation_level_change(level_at):
            initial = level_at(0.0)
            rank = {"low": 0, "elevated": 1, "high": 2, "extreme": 3}
            if rank[level_at(duration)] >= rank[initial]:
                return None
            first_clock_step = math.nextafter(state.clock.t, math.inf) - state.clock.t
            if first_clock_step > duration:
                raise OrdinaryCausalBlocked("radiation level change is below galactic clock resolution")
            if level_at(first_clock_step) != initial:
                return first_clock_step
            lo, hi = first_clock_step, duration
            for _ in range(80):
                mid = lo + (hi - lo) / 2.0
                if mid == lo or mid == hi:
                    break
                if level_at(mid) == initial:
                    lo = mid
                else:
                    hi = mid
            return hi
        env_level_at = lambda t: self._env_radiation_level(
            profile.ambient_at(sample_segment(segment, t).distance_m))
        env_change = first_radiation_level_change(env_level_at)
        if env_change is not None and env_change > 0.0:
            limits.append(TemporalLimit("alert_ambient_level", "galactic", env_change,
                                        validity="effective_ambient_level"))
        def internal_level_at(t):
            exposure = integrate_segment_radiation(
                profile, segment, 0.0, t, state.ship.hull_integrity,
                in_transit=state.ship.in_transit,
                hibernating=state.ship.is_hibernating,
                god_active=state.os.god_active)
            env = profile.ambient_at(sample_segment(segment, t).distance_m)
            return self._internal_radiation_level(
                internal_radiation_rate(env, exposure.hull_end))
        internal_change = first_radiation_level_change(internal_level_at)
        if internal_change is not None and internal_change > 0.0:
            limits.append(TemporalLimit("alert_internal_level", "galactic", internal_change,
                                        validity="effective_internal_level"))
        sustained = (snapshot.brownout and snapshot.brownout_sustained_s
                     >= Balance.BROWNOUT_SUSTAINED_AFTER_S)
        for key, system in state.ship.systems.items():
            if (state.os.god_active or (system.state_locked and key != "engines")
                    or (system.forced_offline and key != "comms")
                    or (system.state == SystemState.OFFLINE and key != "engines"
                        and not (key == "comms" and system.forced_offline))
                    or system.base_decay_per_s <= 0):
                continue
            thresholds = (Balance.SYSTEM_HEALTH_OFFLINE,
                          Balance.SYSTEM_HEALTH_CRITICAL,
                          Balance.SYSTEM_HEALTH_DAMAGED,
                          Balance.SYSTEM_HEALTH_LIMITED)
            threshold = max((value for value in thresholds
                             if value <= system.health), default=None)
            if threshold is None:
                continue
            # Positive bands change state only below equality. Search their
            # first representable lower health directly, including when the
            # initial health is above the band, so an equality-only cut cannot
            # strand the next positive interval below absolute clock resolution.
            target = (math.nextafter(threshold, -math.inf)
                      if threshold > 0 else threshold)
            cut = first_integrated_wear_at(
                system, profile, segment, 0.0, duration,
                state.ship.hull_integrity, target,
                in_transit=state.ship.in_transit, op_mode=state.ship.op_mode,
                hibernating=state.ship.is_hibernating,
                quality_proper_s_at=lambda exposure: integrate_quality(
                    snapshot, exposure.proper_s).quality_proper_s,
                brownout_sustained=sustained,
                in_transit_exposure=state.ship.in_transit)
            if cut is not None and cut > 0.0:
                limits.append(TemporalLimit(
                    "system_health_threshold", "galactic", cut, system_id=key,
                    validity="integrated_wear_on_current_electrical_regime"))
        # A strict band at exact equality can require positive wear smaller
        # than either absolute clock can represent. Only the earliest actual
        # cut may be projected to an instant; distinct nearby cuts retain
        # their local order and all other resolution checks remain in force.
        positive = tuple((limit, limit.time_s if limit.domain == "galactic"
                          else limit.time_s / proper_rate)
                         for limit in limits if limit.time_s is not None
                         and limit.time_s <= horizon_s * (proper_rate if limit.domain == "proper" else 1.0))
        first = min((duration for _, duration in positive), default=horizon_s)
        first_limits = tuple(limit for limit, duration in positive if duration == first)
        strict_bands = (Balance.SYSTEM_HEALTH_CRITICAL, Balance.SYSTEM_HEALTH_DAMAGED,
                        Balance.SYSTEM_HEALTH_LIMITED)
        if (0.0 < first <= _INSTANT_STRICT_HEALTH_MAX_LEAD_G_S
                and first_limits
                and not any(limit.time_s is None for limit in limits)
                and (state.clock.t + first == state.clock.t
                     or state.clock.ship_elapsed_s + first * proper_rate
                     == state.clock.ship_elapsed_s)
                and all(limit.kind == "system_health_threshold"
                        and limit.system_id in state.ship.systems
                        and state.ship.systems[limit.system_id].health in strict_bands
                        for limit in first_limits)):
            # Settle one tied health cause, then reforecast the others under
            # any electrical or operational change it caused.
            selected = {first_limits[0]}
            limits = [replace(limit, time_s=0.0,
                              validity="bounded_instant_strict_health")
                      if limit in selected else limit for limit in limits]
        return select_duration_boundary(
            state.clock.t, state.clock.ship_elapsed_s, horizon_s, tuple(limits),
            proper_per_galactic_s=proper_rate,
            seen_zero_selections=seen_zero_selections)

    @staticmethod
    def _ordinary_radio_window_limits(state: GameState, horizon_s: float) -> tuple[TemporalLimit, ...]:
        """Known pending emission starts at fixed ordinary receiver position."""
        if not any(op.status == "pending" and op.emitter and op.emission
                   for op in state.world.radio_opportunities.values()):
            return ()
        if radio_block_reason(state):
            return ()
        now = state.clock.t
        limits = []
        for key in sorted(state.world.radio_opportunities):
            opportunity = state.world.radio_opportunities[key]
            if opportunity.status != "pending" or not opportunity.emitter or not opportunity.emission:
                continue
            # Only the temporal gate may make this known emission relevant
            # later at the same receiver position. Spatial, docking, content
            # and operating gates must already admit it.
            if radio_block_reason(state, opportunity) != "signal_not_arrived":
                continue
            metrics = radio_link_metrics(state, opportunity.emitter, opportunity.emission)
            start = metrics["arrival_start_t"]
            end = metrics["arrival_end_t"]
            if now < start <= now + horizon_s and (end is None or start < end):
                limits.append(TemporalLimit(
                    f"radio_window_start:{key}", "galactic", start - now,
                    validity="known_pending_emission"))
        return tuple(limits)

    @staticmethod
    def _ordinary_radio_probe_signature(state: GameState) -> tuple:
        """Effective admission for each known pending emission, not just time."""
        return tuple((key, radio_block_reason(state, opportunity))
                     for key, opportunity in sorted(state.world.radio_opportunities.items())
                     if opportunity.status == "pending" and opportunity.emitter and opportunity.emission)

    def _capture_ordinary_known_radio(
        self, state: GameState, previous_signature: tuple | None,
    ) -> tuple[tuple, list[Event], bool]:
        """Retry changed admissions to a finite closure; keep discovery outer-driven."""
        previous = dict(previous_signature or ())
        events: list[Event] = []
        attempted: set[str] = set()
        max_attempts = 8 + 4 * len(state.world.radio_opportunities)
        while True:
            current = dict(self._ordinary_radio_probe_signature(state))
            eligible = next((key for key, reason in current.items()
                             if reason is None and key not in attempted
                             and (previous_signature is None or previous.get(key, object()) != reason)), None)
            if eligible is None:
                break
            if len(attempted) >= max_attempts:
                raise OrdinaryCausalBlocked("known radio opportunities did not settle")
            attempted.add(eligible)
            event = capture_radio_opportunity(state, state.world.radio_opportunities[eligible])
            if event is not None:
                events.append(event)
        return self._ordinary_radio_probe_signature(state), events, bool(attempted)

    def _settle_ordinary_causal_instant(
        self, state: GameState, horizon_s: float,
        *, coordinate_opportunities: bool = False,
    ) -> tuple[_JobInterval, BoundarySelection, list[Event]]:
        """Prepare one candidate and close zero cuts before a positive leg.

        Arrival is settled before work at an exact tie. Regulation is rerun
        only after a state change; mathematical zero limits are bound to the
        resulting electrical snapshot. The caller must discard a blocked
        candidate because this method intentionally has no commit protocol.
        """
        events: list[Event] = []
        attempts = 0
        max_attempts = 8 + 4 * (len(state.jobs.active_job_ids)
                                + len(state.ship.systems) + len(state.ship.drones))
        while attempts < max_attempts:
            attempts += 1
            core_os = state.ship.systems.get("core_os")
            if state.os.terminal_lock or (core_os and core_os.state == SystemState.OFFLINE):
                events.extend(self._apply_critical_system_consequences(
                    state, 0.0, report_grace_start=False))
                return _JobInterval(id(state), (), True), select_duration_boundary(
                    state.clock.t, state.clock.ship_elapsed_s, 0.0, ()), events
            if state.ship.in_transit and state.ship.arrival_t <= state.clock.t:
                if not self._resolve_ordinary_arrival(state, events):
                    raise OrdinaryCausalBlocked("ordinary arrival did not resolve")
                if not coordinate_opportunities:
                    events.extend(ensure_exploration_recovery(state, "arrival"))
            events.extend(self._update_drone_battery_alerts(state))

            interval, prepared = self._begin_job_interval(
                state, ordinary_causal=True)
            events.extend(prepared)
            core_os = state.ship.systems.get("core_os")
            if core_os and core_os.state == SystemState.OFFLINE:
                events.extend(self._apply_critical_system_consequences(
                    state, 0.0, report_grace_start=False))
                return interval, select_duration_boundary(
                    state.clock.t, state.clock.ship_elapsed_s, 0.0, ()), events
            if self._next_job_completion_s(state, interval) == 0.0:
                self._advance_job_timers(state, interval, 0.0)
                finished, resolved = self._resolve_job_interval(
                    state, interval, revalidate_drone_reserve=True)
                events.extend(finished)
                if not resolved:
                    raise OrdinaryCausalBlocked("zero-time job did not resolve")
                continue

            life_support = state.ship.systems.get("life_support")
            core_os = state.ship.systems.get("core_os")
            if ((core_os and core_os.state == SystemState.OFFLINE)
                    or (life_support and life_support.state == SystemState.OFFLINE
                        and state.ship.life_support_offline_s
                        >= Balance.LIFE_SUPPORT_CRITICAL_GRACE_S)):
                events.extend(self._apply_critical_system_consequences(
                    state, 0.0, report_grace_start=False))
                if state.os.terminal_lock:
                    return interval, select_duration_boundary(
                        state.clock.t, state.clock.ship_elapsed_s, 0.0, ()), events

            systems_before = tuple((key, system.state, system.forced_offline)
                                   for key, system in state.ship.systems.items())
            events.extend(self._enforce_distribution_collapse(state))
            state.ship.power.p_gen_kw = self._compute_p_gen(state)
            events.extend(self._integrate_power_interval(
                state, 0.0, causal_regulation=True))
            events.extend(self._update_alerts(
                state, state.ship.power.p_load_kw, state.ship.power.p_gen_kw,
                state.ship.power.power_quality))
            systems_after = tuple((key, system.state, system.forced_offline)
                                  for key, system in state.ship.systems.items())
            if systems_before != systems_after:
                continue  # Revalidate jobs after electrical regulation.

            snapshot = capture_power_snapshot(
                state, self._compute_p_gen(state), self._compute_load_kw(state))
            zero_limits = tuple(limit for limit in power_limits(snapshot)
                                if limit.time_s == 0.0)
            shed_candidates = tuple(system for system in state.ship.systems.values()
                                    if not system.forced_offline
                                    and system.state != SystemState.OFFLINE)
            if any(
                limit.kind in {"low_quality_timer_reset", "brownout_timer_reset"}
                or (limit.kind in {"power_capacity_regulation", "low_soc_regulation"}
                    and any(system.priority != 1 for system in shed_candidates))
                or (limit.kind in {"quality_collapse_regulation", "low_quality_shed_timer"}
                    and any(self._is_noncritical_system(system)
                            for system in shed_candidates))
                for limit in zero_limits
            ):
                raise OrdinaryCausalBlocked("unresolved instantaneous electrical regulation")
            resolved = frozenset(resolve_electrical_limit(snapshot, limit)
                                 for limit in zero_limits)
            selection = self._select_ordinary_boundary(
                state, horizon_s, interval, resolved_electrical=resolved,
                coordinate_opportunities=coordinate_opportunities)
            if selection.advance_galactic_s > 0.0 or not selection.requires_reevaluation:
                return interval, selection, events
            instant_health = tuple(cause.limit for cause in selection.causes
                                   if cause.limit.validity == "bounded_instant_strict_health")
            if instant_health:
                for limit in instant_health:
                    system = state.ship.systems[limit.system_id]
                    old_state = system.state
                    system.health = math.nextafter(system.health, -math.inf)
                    self._apply_health_state(system, state, events, cause="degradation")
                    if system.state == old_state:
                        raise OrdinaryCausalBlocked(
                            "instant health cut did not change operating state")
                continue  # Rebuild work, electrical and causal forecasts.
            if any(cause.limit.kind.startswith("drone_return_reserve:")
                   for cause in selection.causes):
                before = tuple((key, drone.status, drone.autorecall_block_reason)
                               for key, drone in state.ship.drones.items())
                active_before = tuple(state.jobs.active_job_ids)
                events.extend(self._update_drone_battery_alerts(state))
                after = tuple((key, drone.status, drone.autorecall_block_reason)
                              for key, drone in state.ship.drones.items())
                if before != after or tuple(state.jobs.active_job_ids) != active_before:
                    continue
            raise OrdinaryCausalBlocked("unresolved instantaneous ordinary boundary")
        raise OrdinaryCausalBlocked("ordinary zero-time settlement did not progress")

    def _advance_ordinary_causal_candidate(
        self, state: GameState, horizon_s: float, *,
        opportunities: _OrdinaryOpportunityState | None = None,
        requested_endpoint: float | None = None,
    ) -> _OrdinaryCausalLeg:
        """Integrate one B2B leg on a caller-owned, disposable candidate.

        This is not called by ``tick`` or ``GameLoop``. No copy or rollback is
        performed here. B2C will own the transaction and outer-call effects.
        """
        if (not math.isfinite(horizon_s) or horizon_s < 0.0
                or state.ship.physical_transit is not None):
            raise ValueError("ordinary candidate requires a finite horizon and no physical transit")
        coordinated = opportunities is not None
        events: list[Event] = []
        grace_reported = any(
            event.t == state.clock.t
            and event.data.get("message_key") == "life_support_offline_grace_started"
            for event in state.events.recent)

        def settle_survival(seconds: float) -> None:
            nonlocal grace_reported
            new_events = self._apply_critical_system_consequences(
                state, seconds, report_grace_start=not grace_reported)
            events.extend(new_events)
            grace_reported |= bool(new_events)

        # Core shutdown settles before work. At an already due grace expiry,
        # zero-time work may restore life support before the terminal check.
        # The grace clock retains the productive galactic-time base.
        life_support = state.ship.systems.get("life_support")
        if not (life_support and life_support.state == SystemState.OFFLINE
                and state.ship.life_support_offline_s
                >= Balance.LIFE_SUPPORT_CRITICAL_GRACE_S):
            settle_survival(0.0)
        if state.os.terminal_lock:
            selection = select_duration_boundary(
                state.clock.t, state.clock.ship_elapsed_s, 0.0, ())
            return _OrdinaryCausalLeg(selection, tuple(events), opportunities)
        if coordinated:
            lore_at = state.world.lore_placements.next_non_forced_eval_t
            if (Balance.LORE_SCHEDULER_ENABLED and lore_at <= state.clock.t
                    and lore_at != opportunities.last_lore_deadline):
                # Instant jobs precede the due narrative evaluation. The
                # periodic opportunity is distinct from forced outer-call work.
                _, instant_selection, instant = self._settle_ordinary_causal_instant(
                    state, 0.0, coordinate_opportunities=True)
                events.extend(instant)
                settle_survival(0.0)
                if state.os.terminal_lock:
                    return _OrdinaryCausalLeg(
                        instant_selection, tuple(events), opportunities)
                run_lore_scheduler_tick(state, evaluate_forced=False)
                opportunities = replace(opportunities, last_lore_deadline=lore_at)
                if any(event.type == EventType.ARRIVED for event in instant):
                    events.extend(ensure_exploration_recovery(state, "arrival"))
        interval, selection, prepared = self._settle_ordinary_causal_instant(
            state, horizon_s, coordinate_opportunities=coordinated)
        events.extend(prepared)
        # A zero-time job may turn a critical system off or restore it.
        settle_survival(0.0)
        if state.os.terminal_lock:
            selection = select_duration_boundary(
                state.clock.t, state.clock.ship_elapsed_s, 0.0, ())
            return _OrdinaryCausalLeg(selection, tuple(events), opportunities)
        if coordinated:
            if any(event.type == EventType.ARRIVED for event in prepared):
                events.extend(ensure_exploration_recovery(state, "arrival"))
            signature, radio_events, radio_attempted = self._capture_ordinary_known_radio(
                state, opportunities.last_radio_probe)
            opportunities = replace(opportunities, last_radio_probe=signature)
            events.extend(radio_events)
            if radio_attempted or any(event.type == EventType.ARRIVED for event in prepared):
                interval, selection, prepared = self._settle_ordinary_causal_instant(
                    state, horizon_s, coordinate_opportunities=True)
                events.extend(prepared)
                settle_survival(0.0)
                if state.os.terminal_lock:
                    return _OrdinaryCausalLeg(selection, tuple(events), opportunities)
        dt = selection.advance_galactic_s
        if dt == 0.0:
            for event in events:
                if not any(existing.event_id == event.event_id for existing in state.events.recent):
                    self._record_event(state.events, event)
            return _OrdinaryCausalLeg(selection, tuple(events), opportunities)
        if selection.deferred:
            raise OrdinaryCausalBlocked("ordinary forecast has a deferred causal limit")
        if any(state.ship.systems.get(key) is None for key in ("core_os", "life_support")):
            raise OrdinaryCausalBlocked("critical survival system is missing")
        if not coordinated:
            lore_at = state.world.lore_placements.next_non_forced_eval_t
            if Balance.LORE_SCHEDULER_ENABLED and lore_at <= selection.at_galactic_s:
                raise OrdinaryCausalBlocked("scheduled narrative opportunity needs an outer cut")
        if (not coordinated and
                (any(op.status == "pending" for op in state.world.radio_opportunities.values())
                 or state.world.recovery_plans)):
            raise OrdinaryCausalBlocked("radio or recovery opportunity needs outer coordination")
        repair_start = self._passive_repair_context(state)
        radio_monitored = coordinated and any(
            op.status == "pending" and op.emitter and op.emission
            for op in state.world.radio_opportunities.values())
        radio_reason_before = radio_block_reason(state) if radio_monitored else None
        hull_before = state.ship.hull_integrity
        life_support_was_offline = (
            state.ship.systems["life_support"].state == SystemState.OFFLINE)
        drone_status_before = {key: drone.status for key, drone in state.ship.drones.items()}
        systems_before = tuple((key, system.state, system.forced_offline)
                               for key, system in state.ship.systems.items())
        _, _, dt_ship = self._advance_ordinary_clocks(state, dt)
        if state.clock.t != selection.at_galactic_s or state.clock.ship_elapsed_s != selection.accumulated_proper_s:
            raise OrdinaryCausalBlocked("ordinary clocks disagree with the selected cut")
        health_cut_ids = frozenset(cause.limit.system_id for cause in selection.causes
                                   if cause.limit.kind == "system_health_threshold"
                                   and cause.limit.system_id is not None)
        hull_cut = any(cause.limit.kind == "hull_integrity_zero"
                       for cause in selection.causes)
        p_load, p_gen, quality, before_power, after_wear, after_power = (
            self._integrate_ordinary_causal_duration_stage(
                state, dt, dt_ship, repair_start, events,
                battery_empty_cut=any(cause.limit.kind == "battery_empty"
                                      for cause in selection.causes),
                timed_shed_cut=any(cause.limit.kind == "low_quality_shed_timer"
                                   for cause in selection.causes),
                health_cut_ids=health_cut_ids))
        systems_after = tuple((key, system.state, system.forced_offline)
                              for key, system in state.ship.systems.items())
        timed_shed_cut = any(cause.limit.kind == "low_quality_shed_timer"
                              for cause in selection.causes)
        power_changes = [(before, after) for before, after in zip(after_wear, after_power)
                         if before != after]
        expected_regulation = (timed_shed_cut or bool(health_cut_ids))
        if (systems_before != before_power or systems_after != after_power
                or len(before_power) != len(after_power)
                or (power_changes and not (
                    expected_regulation
                    and (bool(health_cut_ids) or len(power_changes) == 1)
                    and all(before[0] == after[0]
                            and after[1] == SystemState.OFFLINE and after[2]
                            and state.ship.systems[after[0]].auto_offline_reason
                            in {"load_shed", "energy_distribution_offline"}
                            for before, after in power_changes)))):
            raise OrdinaryCausalBlocked("system operating state changed inside an ordinary leg")
        electrical_cut = any(cause.limit.kind in {
            "low_quality_shed_timer", "quality_025", "quality_040", "quality_055",
            "battery_empty", "soc_10_percent", "soc_50_percent", "battery_full",
            "brownout_sustained", "drone_charge_soc_floor", "drone_battery_full",
        } for cause in selection.causes)
        if (radio_monitored and radio_block_reason(state) != radio_reason_before
                and not (electrical_cut or health_cut_ids)):
            raise OrdinaryCausalBlocked("radio receiver regime changed inside an ordinary leg")
        if hull_before > 0.0 and state.ship.hull_integrity == 0.0 and not hull_cut:
            raise OrdinaryCausalBlocked("hull floor needs an ordinary causal cut")
        if any(state.ship.drones[key].status != status
               for key, status in drone_status_before.items()):
            raise OrdinaryCausalBlocked("drone state changed inside an ordinary leg")
        # Debit only the life-support regime that occupied this leg. Work at
        # the endpoint may restore it before the terminal consequence settles.
        if life_support_was_offline:
            state.ship.life_support_offline_s += dt
        else:
            state.ship.life_support_offline_s = 0.0
        # Charge the regime that occupied the leg before endpoint changes
        # clear old alerts or create new ones.
        self._update_alert_timers(state.events, dt)
        # ETA and emergency exposure belong to the completed interval even if
        # core shutdown prevents every discrete job outcome at its endpoint.
        self._advance_job_timers(state, interval, dt)
        if state.ship.systems["core_os"].state == SystemState.OFFLINE:
            settle_survival(0.0)
            for event in events:
                if not any(existing.event_id == event.event_id for existing in state.events.recent):
                    self._record_event(state.events, event)
            return _OrdinaryCausalLeg(selection, tuple(events), opportunities)
        if (state.ship.in_transit and state.clock.t >= state.ship.arrival_t
                and not any(cause.limit.kind == "local_arrival" for cause in selection.causes)):
            raise OrdinaryCausalBlocked("local duration did not reach the arrival cut")
        arrived = any(cause.limit.kind == "local_arrival" for cause in selection.causes)
        if arrived:
            if not self._resolve_ordinary_arrival(state, events):
                raise OrdinaryCausalBlocked("selected ordinary arrival did not resolve")
            if not coordinated:
                events.extend(ensure_exploration_recovery(state, "arrival"))
        # Arrival precedes work at an exact tie. Battery notices may disable
        # a drone or enqueue its return, and therefore precede job effects.
        events.extend(self._update_drone_battery_alerts(state))
        disabled = {key for key, before in drone_status_before.items()
                    if before == DroneStatus.DEPLOYED
                    and state.ship.drones[key].status == DroneStatus.DISABLED}
        if disabled and not all(any(
                cause.limit.kind == f"drone_battery_empty:{key}"
                for cause in selection.causes) for key in disabled):
            raise OrdinaryCausalBlocked("drone disabled without an ordinary battery cut")
        finished, _ = self._resolve_job_interval(
            state, interval, revalidate_drone_reserve=True)
        events.extend(finished)
        # Activate newly unblocked queues and close zero-ETA successors at the
        # same instant. Their duration and risk start only on the next leg.
        core_os = state.ship.systems.get("core_os")
        if core_os and core_os.state == SystemState.OFFLINE:
            terminal_events = []
            settle_survival(0.0)
        else:
            _, _, terminal_events = self._settle_ordinary_causal_instant(
                state, 0.0, coordinate_opportunities=coordinated)
            events.extend(terminal_events)
            settle_survival(0.0)
        if not state.os.terminal_lock:
            events.extend(self._update_alerts(
                state, state.ship.power.p_load_kw, state.ship.power.p_gen_kw,
                state.ship.power.power_quality))
        closes_arithmetic_tail = False
        if coordinated and not state.os.terminal_lock:
            final_leg = dt == horizon_s
            deadline = state.world.lore_placements.next_non_forced_eval_t
            due_lore = (Balance.LORE_SCHEDULER_ENABLED
                        and deadline <= state.clock.t
                        and deadline != opportunities.last_lore_deadline)
            if due_lore:
                run_lore_scheduler_tick(state, evaluate_forced=final_leg)
                opportunities = replace(opportunities, last_lore_deadline=deadline)
            elif final_leg:
                run_lore_scheduler_tick(state, evaluate_non_forced=False)
            if arrived or any(event.type == EventType.ARRIVED for event in terminal_events):
                events.extend(ensure_exploration_recovery(state, "arrival"))
            signature, radio_events, _ = self._capture_ordinary_known_radio(
                state, opportunities.last_radio_probe)
            opportunities = replace(opportunities, last_radio_probe=signature)
            events.extend(radio_events)
            tail = horizon_s - dt
            if (tail > 0.0 and requested_endpoint is not None
                    and state.clock.t == requested_endpoint
                    and tail <= math.ulp(requested_endpoint)):
                # The absolute clock may round to the requested endpoint
                # while the sum of local cuts retains a tiny positive tail.
                # Probe that tail after endpoint effects: a real cut still
                # belongs to the next leg, even when G cannot represent it.
                interval_at_end, _, settled = self._settle_ordinary_causal_instant(
                    state, 0.0, coordinate_opportunities=True)
                events.extend(settled)
                settle_survival(0.0)
                if not state.os.terminal_lock:
                    snapshot = capture_power_snapshot(
                        state, self._compute_p_gen(state), self._compute_load_kw(state))
                    resolved = frozenset(resolve_electrical_limit(snapshot, limit)
                                         for limit in power_limits(snapshot)
                                         if limit.time_s == 0.0)
                    try:
                        probe = self._select_ordinary_boundary(
                            state, math.ulp(requested_endpoint), interval_at_end,
                            resolved_electrical=resolved,
                            coordinate_opportunities=True)
                    except (OrdinaryCausalBlocked, TemporalResolutionError):
                        probe = None
                    if (probe is not None and not probe.deferred
                            and (not probe.requires_reevaluation
                                 or probe.advance_galactic_s > tail)):
                        final_leg = closes_arithmetic_tail = True
            if final_leg:
                if not state.os.terminal_lock:
                    if closes_arithmetic_tail:
                        run_lore_scheduler_tick(state, evaluate_non_forced=False)
                    from retorno.core.structural_recovery import advance_recovery_plans
                    advance_recovery_plans(state)
                    events.extend(retry_radio_opportunities(state))
        for event in events:
            if not any(existing.event_id == event.event_id for existing in state.events.recent):
                self._record_event(state.events, event)
        return _OrdinaryCausalLeg(
            selection, tuple(events), opportunities, closes_arithmetic_tail)

    def _advance_ordinary_causal_interval(
        self, state: GameState, requested_s: float, *,
        stop_when: Callable[[GameState, list[Event]], bool] | None = None,
        stop_at_arrival: bool = False,
        single_causal_step: bool = False,
    ) -> OrdinaryCausalAdvanceResult:
        """Commit ordinary causal legs independently and report their outcome.

        A failed candidate cannot publish state, universe-rule scope, or events.
        Local durations remain authoritative; an unrepresentable positive tail
        is reported as blocked rather than credited as elapsed time.
        """
        if (not math.isfinite(requested_s) or requested_s < 0.0
                or state.ship.physical_transit is not None):
            raise ValueError("ordinary transaction requires a finite horizon and no physical transit")
        requested_endpoint = state.clock.t + requested_s
        remaining = requested_s
        advanced = 0.0
        committed: list[Event] = []
        opportunities = _OrdinaryOpportunityState()
        zero_legs = 0
        max_zero_legs = 8 + 4 * (len(state.jobs.active_job_ids)
                                 + len(state.ship.systems) + len(state.ship.drones))
        first = True
        while first or remaining > 0.0:
            if state.os.terminal_lock:
                return OrdinaryCausalAdvanceResult(
                    requested_s, advanced, remaining, tuple(committed),
                    f"terminal survival: {state.os.terminal_reason}", terminal=True)
            first = False
            try:
                with universe_rules_transaction():
                    serialized = pickle.dumps(state, protocol=pickle.HIGHEST_PROTOCOL)
                    staged = pickle.loads(serialized)
                    first_event_seq = staged.events.next_event_seq
                    recent_before = tuple(staged.events.recent)
                    journal = _CandidateRecentEvents(recent_before)
                    staged.events.recent = journal
                    clock_before = staged.clock.t
                    leg = self._advance_ordinary_causal_candidate(
                        staged, remaining, opportunities=opportunities,
                        requested_endpoint=requested_endpoint)
                    dt = leg.selection.advance_galactic_s
                    if not math.isfinite(dt) or dt < 0.0 or dt > remaining:
                        raise OrdinaryCausalBlocked("ordinary candidate returned an invalid local duration")
                    if dt > 0.0 and staged.clock.t <= clock_before:
                        raise OrdinaryCausalBlocked("ordinary candidate made no representable clock progress")
                    if dt == 0.0 and remaining > 0.0:
                        if staged == state:
                            raise OrdinaryCausalBlocked("ordinary zero-time candidate made no progress")
                        if zero_legs >= max_zero_legs:
                            raise OrdinaryCausalBlocked("ordinary zero-time candidates did not settle")
                    # Some job paths record their event internally. Merge those
                    # records with returned events by generation sequence, then
                    # publish exactly once in causal order.
                    new_events: dict[int, Event] = {}
                    for event in (*journal.recorded, *leg.events):
                        if event.event_id.startswith("E") and event.event_id[1:].isdigit():
                            sequence = int(event.event_id[1:])
                            if first_event_seq <= sequence < staged.events.next_event_seq:
                                new_events.setdefault(sequence, event)
                    ordered = tuple(new_events[key] for key in sorted(new_events))
                    staged.events.recent = list(recent_before)
                    for event in ordered:
                        self._record_event(staged.events, event)
                    self._commit_physical_state(state, staged)
            except Exception as exc:
                return OrdinaryCausalAdvanceResult(
                    requested_s, advanced, remaining, tuple(committed),
                    f"{type(exc).__name__}: {exc}")
            committed.extend(ordered)
            opportunities = leg.opportunities or opportunities
            if dt > 0.0:
                advanced += dt
                remaining -= dt
                # Subtraction of committed local cuts can leave a residue
                # even though the absolute G clock reached the request's
                # representable endpoint. No extra duration is credited.
                if (leg.closes_arithmetic_tail and remaining > 0.0
                        and not state.os.terminal_lock
                        and state.clock.t == requested_endpoint
                        and remaining <= math.ulp(requested_endpoint)):
                    advanced = requested_s
                    remaining = 0.0
                zero_legs = 0
            else:
                zero_legs += 1
            # Observe every committed frontier. A long outer request must not
            # pass a legitimate wake or arrival before calling its predicate.
            if ((stop_when is not None and stop_when(state, list(ordered)))
                    or (stop_at_arrival and any(event.type == EventType.ARRIVED
                                                for event in ordered))
                    or (single_causal_step and dt > 0.0)):
                return OrdinaryCausalAdvanceResult(
                    requested_s, advanced, remaining, tuple(committed),
                    interrupted=True, terminal=state.os.terminal_lock)
            if requested_s == 0.0:
                break
        return OrdinaryCausalAdvanceResult(
            requested_s, advanced, remaining, tuple(committed),
            (f"terminal survival: {state.os.terminal_reason}"
             if state.os.terminal_lock else None),
            terminal=state.os.terminal_lock)

    def _advance_job_timers(self, state: GameState, interval: _JobInterval, dt: float) -> None:
        """Debit G ETA and emergency exposure; effects wait for resolution."""
        if interval.state_id != id(state) or interval.dt_s is not None or interval.resolved:
            raise ValueError("job interval is stale or belongs to another state")
        if not math.isfinite(dt) or dt < 0:
            raise ValueError("job interval duration must be finite and nonnegative")
        if interval.causal:
            next_completion = self._next_job_completion_s(state, interval)
            if next_completion is not None and dt > next_completion:
                raise ValueError("causal job interval would pass a completion boundary")
        if any(state.jobs.jobs[key].status != JobStatus.RUNNING for key in interval.job_keys):
            raise ValueError("job changed status before interval advancement")
        for key in interval.job_keys:
            job = state.jobs.jobs[key]
            interval.eta_before[key] = job.eta_s
            interval.hazard_before[key] = job.emergency_hazard_accumulated
            if job.params.get("emergency") and job.emergency_hazard_threshold is not None:
                exposure = min(dt, max(0.0, job.eta_s))
                rate = self._emergency_hazard_rate(job)
                if exposure > 0 and rate > 0:
                    job.emergency_hazard_accumulated += rate * exposure
            remaining = job.eta_s - dt
            # The causal cut may belong to another job. Only this job's own
            # reached ETA can become zero; the absolute G ULP is not an ETA.
            if interval.causal and dt >= job.eta_s:
                remaining = 0.0
            job.eta_s = remaining
        interval.dt_s = dt

    def _resolve_job_interval(
        self, state: GameState, interval: _JobInterval, *,
        remove_terminal: bool = True, revalidate_drone_reserve: bool = False,
        stop_on_core_shutdown: bool = False,
    ) -> tuple[list[Event], tuple[str, ...]]:
        """Resolve productive risk and due effects once, in scheduler order.

        Call after interval effects such as wear in the future causal path.
        Historical `_process_jobs` calls this per job at its old location.
        """
        if interval.state_id != id(state) or interval.dt_s is None or interval.resolved:
            raise ValueError("job interval was not advanced or was already resolved")
        events: list[Event] = []
        completed: list[str] = []
        if any(state.jobs.jobs[key].status != JobStatus.RUNNING for key in interval.job_keys):
            raise ValueError("job changed status before interval resolution")
        for job_id in interval.job_keys:
            if (stop_on_core_shutdown
                    and state.ship.systems["core_os"].state == SystemState.OFFLINE):
                break
            job = state.jobs.jobs[job_id]
            if job.status != JobStatus.RUNNING:
                # An earlier same-instant outcome can cancel a later job.
                completed.append(job_id)
                continue
            if revalidate_drone_reserve:
                interrupted = self._interrupt_disabled_drone_job(state, job)
                if interrupted is not None:
                    events.append(interrupted)
                    completed.append(job_id)
                    continue
                required = self._drone_task_reserve_requirement(state, job)
                if required is not None:
                    events.extend(self._cancel_drone_task_for_return(state, job))
                    events.append(self._drone_reserve_block_event(state, job.owner_id, required))
                    events.extend(self._enqueue_drone_autorecall(
                        state, state.ship.drones[job.owner_id]))
                    completed.append(job_id)
                    continue
            if interval.causal:
                interrupted = self._check_job_interruption(state, job)
                if interrupted is not None:
                    events.append(interrupted)
                    if str(interrupted.data.get("reason", "")) == "repair_auto_move_confirmation_required":
                        continue
                    job.status = JobStatus.FAILED
                    completed.append(job_id)
                    continue
                if bool(job.params.get("awaiting_auto_move_confirmation")):
                    continue
            if job.params.get("emergency"):
                failed_event = self._maybe_fail_emergency_job(state, job)
                if failed_event:
                    rate = self._emergency_hazard_rate(job)
                    before = interval.hazard_before[job_id]
                    crossing = (0.0 if rate == math.inf else
                                max(0.0, (job.emergency_hazard_threshold - before) / rate))
                    crossing = min(crossing, interval.dt_s, max(0.0, interval.eta_before[job_id]))
                    job.eta_s = max(0.0, interval.eta_before[job_id] - crossing)
                    job.emergency_hazard_accumulated = job.emergency_hazard_threshold
                    events.append(failed_event)
                    completed.append(job_id)
                    continue
            if job.eta_s <= 0:
                failed_event = self._maybe_fail_repair_job(state, job)
                if failed_event is not None:
                    events.append(failed_event)
                    completed.append(job_id)
                    continue
                job.status = JobStatus.COMPLETED
                completed.append(job_id)
                events.extend(self._apply_job_effect(state, job))
                if job.status == JobStatus.COMPLETED and job.terminal_seq is None:
                    self._finalize_job(state.jobs, job, JobStatus.COMPLETED)
        if remove_terminal:
            for job_id in completed:
                if job_id in state.jobs.active_job_ids:
                    state.jobs.active_job_ids.remove(job_id)
        interval.resolved = True
        return events, tuple(completed)

    def _check_job_interruption(self, state: GameState, job: Job) -> Event | None:
        if job.job_type == JobType.BOOT_SERVICE:
            system = state.ship.systems.get(job.params.get("system_id"))
            service_id = job.target.id if job.target else ""
            if (not system or not system.service or system.service.service_name != service_id
                    or not system.service.is_installed or self._boot_owner_unavailable(system)
                    or self._dependencies_blocked(state.ship.systems, system.dependencies, unlimited_power=state.os.god_active)
                    or self._service_power_unavailable(state, system)):
                if system and system.service:
                    system.service.is_running = False
                    system.service.last_boot_error = "service_owner_unavailable"
                return self._make_job_outcome_event(
                    state, job, EventType.JOB_FAILED, Severity.WARN,
                    SourceRef(kind="service", id=service_id),
                    f"Service boot interrupted: {service_id}",
                    data={"message_key": "job_failed_boot_unavailable", "service": service_id, "job_type": job.job_type.value},
                )
        if job.job_type == JobType.REPAIR_SYSTEM:
            drone_id = str(job.params.get("drone_id", "") or "")
            target_system_id = str(job.target.id if job.target else "")
            target_system = state.ship.systems.get(target_system_id) if target_system_id else None
            target_system_max_health = (
                self._system_health_max_effective(target_system)
                if target_system is not None
                else 1.0
            )
            required_kind = str(job.params.get("required_operator_location_kind", "ship_sector") or "ship_sector")
            inferred_required_id = canonical_ship_sector_id(target_system.sector_id) if target_system else ""
            required_id = str(job.params.get("required_operator_location_id", inferred_required_id) or "")
            if target_system and target_system.health >= target_system_max_health:
                scrap_refunded = self._refund_reserved_repair_scrap(state, job)
                event = self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_FAILED,
                    Severity.INFO,
                    SourceRef(kind="ship_system", id=target_system.system_id),
                    f"Repair skipped: {target_system.system_id} already at full integrity",
                    data={
                        "job_type": job.job_type.value,
                        "system_id": target_system.system_id,
                        "message_key": "job_failed_repair_already_nominal",
                        "reason": "already_nominal",
                        "scrap_refunded": scrap_refunded,
                    },
                )
                self._record_event(state.events, event)
                return event
            if bool(job.params.get("awaiting_auto_move_confirmation")):
                return None
            if required_id and drone_id:
                drone = state.ship.drones.get(drone_id)
                current_kind = getattr(getattr(drone, "location", None), "kind", "?")
                current_id_raw = getattr(getattr(drone, "location", None), "id", "?")
                current_id = canonical_ship_sector_id(current_id_raw) if current_kind == "ship_sector" else str(current_id_raw)
                if (
                    not drone
                    or drone.status != DroneStatus.DEPLOYED
                    or current_kind != required_kind
                    or current_id != required_id
                ):
                    if (
                        bool(job.params.get("defer_auto_move_confirmation"))
                        and drone
                        and drone.status == DroneStatus.DEPLOYED
                        and current_kind == "ship_sector"
                        and required_kind == "ship_sector"
                    ):
                        job.params["awaiting_auto_move_confirmation"] = True
                        event = self._make_event(
                            state,
                            EventType.ACTION_WARNING,
                            Severity.WARN,
                            SourceRef(kind="ship_system", id=job.target.id if job.target else ""),
                            (
                                f"Repair waiting for decision: {drone_id} is in {current_id}, "
                                f"but {job.target.id if job.target else '?'} requires {required_id}"
                            ),
                            data={
                                "job_id": job.job_id,
                                "job_key": job.internal_id or job.job_id,
                                "job_type": job.job_type.value,
                                "system_id": job.target.id if job.target else "",
                                "drone_id": drone_id,
                                "target_sector_id": required_id,
                                "drone_sector_id": current_id,
                                "message_key": "repair_auto_move_confirmation_required",
                                "reason": "repair_auto_move_confirmation_required",
                            },
                        )
                        self._record_event(state.events, event)
                        return event
                    event = self._make_job_outcome_event(
                        state,
                        job,
                        EventType.JOB_FAILED,
                        Severity.WARN,
                        SourceRef(kind="ship_system", id=job.target.id if job.target else ""),
                        f"Repair interrupted: operator drone no longer at required sector for {job.target.id if job.target else '?'}",
                        data={
                            "job_type": job.job_type.value,
                            "system_id": job.target.id if job.target else "",
                            "drone_id": drone_id,
                            "target_sector_id": required_id,
                            "drone_sector_id": current_id,
                            "message_key": "job_failed_repair_context_changed",
                            "reason": "repair_context_changed",
                        },
                    )
                    self._record_event(state.events, event)
                    return event

        if job.job_type == JobType.SCAN:
            blocked = self._scan_block_details(state)
            if blocked is not None:
                _, message, data = blocked
                reason = str(data.get("reason", ""))
                message_key = {
                    "scan_sensors_offline": "job_failed_scan_sensors_unavailable",
                    "scan_sensord_not_running": "job_failed_scan_sensord_stopped",
                    "scan_locked_in_transit": "job_failed_scan_locked_in_transit",
                }.get(reason, "job_failed_scan_sensors_unavailable")
                event = self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_FAILED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="sensors"),
                    message,
                    data={
                        "job_type": job.job_type.value,
                        "node_id": job.params.get("origin_node_id", job.target.id if job.target else ""),
                        "message_key": message_key,
                        "reason": reason,
                    },
                )
                self._record_event(state.events, event)
                return event
            origin_node_id = str(job.params.get("origin_node_id", job.target.id if job.target else "") or "")
            if origin_node_id and state.world.current_node_id != origin_node_id:
                event = self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_FAILED,
                    Severity.WARN,
                    SourceRef(kind="world", id=origin_node_id),
                    f"Scan interrupted: location changed during scan from {origin_node_id}",
                    data={
                        "job_type": job.job_type.value,
                        "node_id": origin_node_id,
                        "message_key": "job_failed_scan_context_changed",
                        "reason": "scan_context_changed",
                    },
                )
                self._record_event(state.events, event)
                return event
            return None

        if job.job_type == JobType.ROUTE_SOLVE:
            node_id = job.params.get("node_id", job.target.id if job.target else "")
            system = state.ship.systems.get("sensors")
            if not system or self._state_rank(system.state) < self._state_rank(SystemState.LIMITED):
                event = self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_FAILED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="sensors"),
                    f"Route solve interrupted: sensors unavailable for {node_id}",
                    data={
                        "job_type": job.job_type.value,
                        "node_id": node_id,
                        "message_key": "job_failed_route_sensors_unavailable",
                        "reason": "sensors_offline",
                    },
                )
                self._record_event(state.events, event)
                return event
            if not system.service or system.service.service_name != "sensord" or not system.service.is_running:
                event = self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_FAILED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="sensors"),
                    f"Route solve interrupted: sensord stopped during solve for {node_id}",
                    data={
                        "job_type": job.job_type.value,
                        "node_id": node_id,
                        "message_key": "job_failed_route_sensord_stopped",
                        "reason": "sensord_not_running",
                    },
                )
                self._record_event(state.events, event)
                return event
            return None

        if job.job_type == JobType.DOCK:
            node_id = job.params.get("node_id", job.target.id if job.target else "")
            if state.ship.operational_in_transit:
                event = self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_FAILED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Dock interrupted: ship entered transit before docking at {node_id}",
                    data={
                        "job_type": job.job_type.value,
                        "node_id": node_id,
                        "message_key": "job_failed_dock_interrupted",
                    },
                )
                self._record_event(state.events, event)
                return event
            if node_id and state.world.current_node_id != node_id:
                event = self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_FAILED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Dock interrupted: ship left {node_id} before docking completed",
                    data={
                        "job_type": job.job_type.value,
                        "node_id": node_id,
                        "message_key": "job_failed_dock_interrupted",
                    },
                )
                self._record_event(state.events, event)
                return event
            return None

        if job.job_type == JobType.UNDOCK:
            node_id = job.params.get("node_id", job.target.id if job.target else "")
            if state.ship.operational_in_transit:
                event = self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_FAILED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Undock interrupted: ship entered transit before undocking from {node_id}",
                    data={
                        "job_type": job.job_type.value,
                        "node_id": node_id,
                        "message_key": "job_failed_undock_interrupted",
                    },
                )
                self._record_event(state.events, event)
                return event
            if node_id and state.world.current_node_id != node_id:
                event = self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_FAILED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Undock interrupted: ship left {node_id} before undocking completed",
                    data={
                        "job_type": job.job_type.value,
                        "node_id": node_id,
                        "message_key": "job_failed_undock_interrupted",
                    },
                )
                self._record_event(state.events, event)
                return event
            if node_id and state.ship.docked_node_id != node_id:
                event = self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_FAILED,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Undock interrupted: ship no longer docked at {node_id}",
                    data={
                        "job_type": job.job_type.value,
                        "node_id": node_id,
                        "message_key": "job_failed_undock_interrupted",
                    },
                )
                self._record_event(state.events, event)
                return event
            return None

        return None

    def _drain_drone_battery(self, state: GameState, drone, amount: float) -> None:
        if not state.os.god_active:
            drone.battery = max(0.0, drone.battery - amount)

    @staticmethod
    def _drone_job_battery_cost(job_type: JobType) -> float:
        """The same lump-sum costs are used for admission and actual debit."""
        return {
            JobType.REPAIR_SYSTEM: Balance.DRONE_BATTERY_DRAIN_REPAIR,
            JobType.REPAIR_DRONE: Balance.DRONE_BATTERY_DRAIN_REPAIR,
            JobType.INSTALL_MODULE: Balance.DRONE_BATTERY_DRAIN_REPAIR,
            JobType.UNINSTALL_MODULE: Balance.DRONE_BATTERY_DRAIN_REPAIR,
            JobType.DEPLOY_DRONE: Balance.DRONE_BATTERY_DRAIN_DEPLOY,
            JobType.MOVE_DRONE: Balance.DRONE_BATTERY_DRAIN_MOVE,
            JobType.REBOOT_DRONE: Balance.DRONE_BATTERY_DRAIN_RECALL + Balance.DRONE_BATTERY_DRAIN_REBOOT,
            JobType.SALVAGE_SCRAP: Balance.DRONE_BATTERY_DRAIN_SALVAGE,
            JobType.SALVAGE_MODULE: Balance.DRONE_BATTERY_DRAIN_SALVAGE,
            JobType.SALVAGE_DATA: Balance.DRONE_BATTERY_DRAIN_SALVAGE,
            JobType.SURVEY_DRONE: Balance.DRONE_BATTERY_DRAIN_SALVAGE,
            JobType.SALVAGE_DRONE: Balance.DRONE_BATTERY_DRAIN_SALVAGE,
        }.get(job_type, 0.0)

    def _drone_return_eta(self, state: GameState, drone) -> float:
        return (Balance.RECALL_TIME_S * self._drone_bay_eta_mult(state)
                * self._drone_profile(state, drone).move_time_mult_effective)

    def _drone_return_reserve(self, state: GameState, drone) -> float:
        maximum = self._drone_profile(state, drone).battery_max_effective
        # One second of slack protects the minimum gate at the next scheduler
        # boundary; the full return ETA is included even with a slower bay.
        return max(self._clamp(drone.autorecall_threshold) * maximum,
                   Balance.DRONE_MIN_BATTERY_FOR_RECALL * maximum
                   + Balance.DRONE_BATTERY_IDLE_DRAIN_DEPLOYED_PER_S * (self._drone_return_eta(state, drone) + 1.0))

    def _drone_task_reserve_requirement(self, state: GameState, job: Job, *, include_pending: bool = False) -> float | None:
        drone = state.ship.drones.get(job.owner_id)
        if (not drone or not drone.autorecall_enabled or state.os.god_active
                or self._drone_job_battery_cost(job.job_type) <= 0
                or job.job_type == JobType.REBOOT_DRONE
                or (drone.status != DroneStatus.DEPLOYED and job.job_type != JobType.DEPLOY_DRONE)):
            return None
        work = [job]
        if include_pending:
            work += [state.jobs.jobs[key] for key in state.jobs.active_job_ids
                     if key in state.jobs.jobs and state.jobs.jobs[key].owner_id == drone.drone_id
                     and state.jobs.jobs[key].status in {JobStatus.QUEUED, JobStatus.RUNNING}
                     and state.jobs.jobs[key].job_type != JobType.RECALL_DRONE]
        required = self._drone_return_reserve(state, drone) + sum(
            self._drone_job_battery_cost(task.job_type)
            + Balance.DRONE_BATTERY_IDLE_DRAIN_DEPLOYED_PER_S * max(0.0, task.eta_s)
            for task in work)
        returning = self._drone_has_active_job(state, drone.drone_id, JobType.RECALL_DRONE)
        return required if (returning and job.status == JobStatus.QUEUED) or drone.battery + 1e-12 < required else None

    def _drone_reserve_block_event(self, state: GameState, drone_id: str, required: float) -> Event:
        drone = state.ship.drones[drone_id]
        maximum = self._drone_profile(state, drone).battery_max_effective
        return self._make_event(
            state, EventType.BOOT_BLOCKED, Severity.WARN, SourceRef(kind="drone", id=drone_id),
            "Drone task blocked: return battery reserve required",
            data={"message_key": "boot_blocked", "reason": "drone_return_reserve", "drone_id": drone_id,
                  "battery_percent": self._drone_battery_ratio(state, drone) * 100,
                  "required_percent": required / max(0.000001, maximum) * 100})

    def _cancel_drone_task_for_return(self, state: GameState, job: Job) -> list[Event]:
        refunded = self._refund_reserved_repair_scrap(state, job)
        job.params.pop("awaiting_auto_move_confirmation", None)
        job.status = JobStatus.CANCELLED
        return [self._make_job_outcome_event(
            state, job, EventType.JOB_FAILED, Severity.INFO,
            SourceRef(kind="drone", id=job.owner_id or ""), "Drone task cancelled for automatic return",
            data={"message_key": "job_cancelled_autorecall", "drone_id": job.owner_id,
                  "job_type": job.job_type.value, "scrap_refunded": refunded})]

    def _drain_repair_operator_battery(self, state: GameState, job: Job) -> None:
        drone_id = str(job.params.get("drone_id", "") or "")
        if not drone_id:
            return
        drone = state.ship.drones.get(drone_id)
        if drone:
            self._drain_drone_battery(state, drone, self._drone_job_battery_cost(job.job_type))

    def _effective_repair_amount(self, current: float, maximum: float, nominal_amount: float) -> float:
        missing = max(0.0, float(maximum) - float(current))
        return max(0.0, min(float(nominal_amount), missing))

    def _system_health_max_effective(self, system: ShipSystem) -> float:
        return max(0.000001, float(getattr(system, "health_max_effective", 1.0) or 1.0))

    def _repair_scrap_cost(self, repair_amount: float, scrap_per_full: float, cost_mult: float = 1.0) -> int:
        if repair_amount <= 0.0:
            return 0
        base_cost = max(1, int(round(float(repair_amount) * float(scrap_per_full))))
        return max(1, int(round(base_cost * float(cost_mult))))

    def _reserved_repair_scrap(self, job: Job) -> int:
        return max(0, int(round(float(job.params.get("repair_scrap", 0) or 0))))

    def _refund_reserved_repair_scrap(self, state: GameState, job: Job) -> int:
        reserved = self._reserved_repair_scrap(job)
        already_refunded = max(0, int(round(float(job.params.get("repair_scrap_refunded", 0) or 0))))
        refund = max(0, reserved - already_refunded)
        if refund > 0:
            state.ship.cargo_scrap += refund
            state.ship.manifest_dirty = True
            job.params["repair_scrap_refunded"] = already_refunded + refund
        return refund

    def _interrupt_disabled_drone_job(self, state: GameState, job: Job) -> Event | None:
        """Apply the ordinary causal operator gate without advancing work.

        Productive physical and historical schedulers do not call this gate.
        Recovery reboot remains executable while its owner is disabled.
        """
        if job.status not in {JobStatus.QUEUED, JobStatus.RUNNING}:
            return None
        owner = state.ship.drones.get(job.owner_id)
        if (owner is None or owner.status != DroneStatus.DISABLED
                or job.job_type == JobType.REBOOT_DRONE):
            return None
        refunded = self._refund_reserved_repair_scrap(state, job)
        return self._make_job_outcome_event(
            state, job, EventType.JOB_FAILED, Severity.WARN,
            SourceRef(kind="drone", id=owner.drone_id),
            f"Drone job interrupted: {owner.drone_id} disabled",
            data={"message_key": "job_failed_drone_disabled",
                  "drone_id": owner.drone_id,
                  "job_type": job.job_type.value,
                  "scrap_refunded": refunded})

    def _maybe_fail_repair_job(self, state: GameState, job: Job) -> Event | None:
        if job.job_type not in {JobType.REPAIR_SYSTEM, JobType.REPAIR_DRONE, JobType.SELFTEST_REPAIR}:
            return None
        fail_p_mult = max(0.0, float(job.params.get("repair_fail_p_mult", 1.0) or 1.0))
        fail_p = max(0.0, min(1.0, float(Balance.REPAIR_JOB_FAIL_P_BASE) * fail_p_mult))
        if fail_p <= 0.0 or self._rng(state).random() >= fail_p:
            return None

        scrap_cost_mult = max(0.0, float(job.params.get("repair_scrap_cost_mult", 1.0) or 1.0))
        consume_fraction = max(
            0.0,
            min(1.0, float(Balance.REPAIR_JOB_FAIL_SCRAP_CONSUME_FRACTION) * scrap_cost_mult),
        )
        repair_scrap = int(round(float(job.params.get("repair_scrap", 0) or 0)))
        repair_scrap = max(0, repair_scrap)
        scrap_consumed = int(round(repair_scrap * consume_fraction))
        scrap_consumed = max(0, min(repair_scrap, scrap_consumed))
        scrap_refunded = max(0, repair_scrap - scrap_consumed)
        if scrap_refunded > 0:
            state.ship.cargo_scrap += scrap_refunded

        if job.job_type in {JobType.REPAIR_SYSTEM, JobType.REPAIR_DRONE}:
            self._drain_repair_operator_battery(state, job)

        target_kind = "ship"
        target_id = state.ship.ship_id
        if job.target and job.target.kind == "drone":
            target_kind = "drone"
            target_id = job.target.id
        elif job.target and job.target.kind == "ship_system":
            target_kind = "ship_system"
            target_id = job.target.id

        event = self._make_job_outcome_event(
            state,
            job,
            EventType.JOB_FAILED,
            Severity.WARN,
            SourceRef(kind=target_kind, id=target_id),
            (
                f"Repair failed for {target_id}. "
                f"Consumed {scrap_consumed}/{repair_scrap} scrap and refunded {scrap_refunded}."
            ),
            data={
                "job_type": job.job_type.value,
                "message_key": "job_failed_repair_attempt",
                "target_id": target_id,
                "scrap_required": repair_scrap,
                "scrap_consumed": scrap_consumed,
                "scrap_refunded": scrap_refunded,
                "consume_fraction": consume_fraction,
                "fail_p": fail_p,
                "fail_p_mult": fail_p_mult,
            },
        )
        self._record_event(state.events, event)
        return event

    def _location_fs_files(self, node_id: str) -> list[dict]:
        for loc in load_locations():
            node_cfg = loc.get("node", {})
            if node_cfg.get("node_id") == node_id:
                return list(loc.get("fs_files") or [])
        return []

    def _hash64(self, seed: int, text: str) -> int:
        h = hashlib.blake2b(digest_size=8)
        h.update(str(seed).encode("utf-8"))
        h.update(text.encode("utf-8"))
        return int.from_bytes(h.digest(), "big", signed=False)

    def _compute_fine_range_km(self, state: GameState, from_id: str, to_id: str) -> float:
        a, b = sorted([from_id, to_id])
        seed = self._hash64(state.meta.rng_seed, f"fine:{a}:{b}")
        t = (seed % 10_000) / 10_000.0
        return Balance.LOCAL_TRAVEL_MIN_KM + (Balance.LOCAL_TRAVEL_MAX_KM - Balance.LOCAL_TRAVEL_MIN_KM) * t

    def _maybe_set_fine_range(self, state: GameState, from_id: str, to_id: str) -> float | None:
        if to_id in state.world.fine_ranges_km:
            return None
        from_node = state.world.space.nodes.get(from_id)
        to_node = state.world.space.nodes.get(to_id)
        if not from_node or not to_node:
            return None
        if sector_id_for_pos(from_node.x_ly, from_node.y_ly, from_node.z_ly) != sector_id_for_pos(
            to_node.x_ly, to_node.y_ly, to_node.z_ly
        ):
            return None
        dist_ly = self._distance_between_nodes(state, from_id, to_id)
        if dist_ly > Balance.LOCAL_TRAVEL_RADIUS_LY:
            return None
        fine_km = self._compute_fine_range_km(state, from_id, to_id)
        state.world.fine_ranges_km[to_id] = fine_km
        return fine_km

    def _scan_block_details(self, state: GameState) -> tuple[SourceRef, str, dict[str, object]] | None:
        system = state.ship.systems.get("sensors")
        if not system or self._state_rank(system.state) < self._state_rank(SystemState.LIMITED):
            return (
                SourceRef(kind="ship_system", id="sensors"),
                "Scan blocked: sensors offline (requires >= limited)",
                {"message_key": "boot_blocked", "reason": "scan_sensors_offline"},
            )
        if not system.service or system.service.service_name != "sensord" or not system.service.is_running:
            return (
                SourceRef(kind="ship_system", id="sensors"),
                "Scan blocked: sensord not running. Try: boot sensord",
                {"message_key": "boot_blocked", "reason": "scan_sensord_not_running"},
            )
        if state.ship.in_transit and not self._has_unlock(state, "scan_in_transit"):
            return (
                SourceRef(kind="world", id=state.world.current_node_id),
                "Scan blocked: sensors lock unavailable during transit",
                {"message_key": "boot_blocked", "reason": "scan_locked_in_transit"},
            )
        return None

    def _scan_blocked_event(self, state: GameState) -> Event | None:
        details = self._scan_block_details(state)
        if details is None:
            return None
        source, message, data = details
        severity = Severity.WARN if source.kind == "ship_system" else Severity.INFO
        return self._make_event(state, EventType.BOOT_BLOCKED, severity, source, message, data=data)

    def _perform_scan(self, state: GameState, *, job: Job | None = None) -> tuple[list[str], list[str], list[dict[str, object]]]:
        current_id = state.world.current_node_id
        node = state.world.space.nodes.get(current_id)
        if node:
            x, y, z = node.x_ly, node.y_ly, node.z_ly
        else:
            x, y, z = state.world.current_pos_ly

        radius_ly = float(state.ship.sensors_range_ly)
        min_sx = math.floor((x - radius_ly) / SECTOR_SIZE_LY)
        max_sx = math.floor((x + radius_ly) / SECTOR_SIZE_LY)
        min_sy = math.floor((y - radius_ly) / SECTOR_SIZE_LY)
        max_sy = math.floor((y + radius_ly) / SECTOR_SIZE_LY)
        min_sz = math.floor((z - radius_ly) / SECTOR_SIZE_LY)
        max_sz = math.floor((z + radius_ly) / SECTOR_SIZE_LY)
        for sx in range(min_sx, max_sx + 1):
            for sy in range(min_sy, max_sy + 1):
                for sz in range(min_sz, max_sz + 1):
                    ensure_sector_generated(state, f"S{sx:+04d}_{sy:+04d}_{sz:+04d}")

        system = state.ship.systems.get("sensors")
        sensors_state = system.state if system else None
        sensors_forced_offline = bool(system and system.forced_offline)
        sensord_running = bool(system and system.service and system.service.is_running)
        state_p = {
            SystemState.UPGRADED: Balance.SENSORS_DETECT_P_NOMINAL,
            SystemState.NOMINAL: Balance.SENSORS_DETECT_P_NOMINAL,
            SystemState.LIMITED: Balance.SENSORS_DETECT_P_LIMITED,
            SystemState.DAMAGED: Balance.SENSORS_DETECT_P_DAMAGED,
            SystemState.CRITICAL: Balance.SENSORS_DETECT_P_CRITICAL,
        }.get(system.state if system else SystemState.CRITICAL, Balance.SENSORS_DETECT_P_CRITICAL)

        def _chance_for(dist_ly: float) -> float:
            if radius_ly <= 0:
                return 0.0
            t = min(1.0, max(0.0, dist_ly / radius_ly))
            return Balance.SENSORS_DETECT_P_NEAR + (Balance.SENSORS_DETECT_P_FAR - Balance.SENSORS_DETECT_P_NEAR) * t

        seen: list[str] = []
        discovered: list[str] = []
        fine_range_updates: list[dict[str, object]] = []
        guaranteed_ids: list[str] = []
        recovery_entry_id = getattr(state.world.exploration_recovery, "entry_node_id", None)
        state.meta.rng_counter += 1

        for node_id, target in state.world.space.nodes.items():
            dx = target.x_ly - x
            dy = target.y_ly - y
            dz = target.z_ly - z
            dist2 = dx * dx + dy * dy + dz * dz
            if dist2 > radius_ly * radius_ly:
                continue

            dist_ly = dist2 ** 0.5
            guaranteed_recovery_detect = node_id == recovery_entry_id and node_id not in state.world.known_nodes
            if not guaranteed_recovery_detect:
                detect_p = max(0.0, min(1.0, _chance_for(dist_ly) * state_p))
                seed = self._hash64(state.meta.rng_seed + state.meta.rng_counter, f"scan:{node_id}:{int(state.clock.t)}")
                rng = random.Random(seed)
                if rng.random() > detect_p:
                    continue

            seen.append(node_id)
            if guaranteed_recovery_detect:
                guaranteed_ids.append(node_id)
            is_new = node_id not in state.world.known_nodes
            if is_new:
                discovered.append(node_id)
            state.world.known_nodes.add(node_id)
            state.world.known_contacts.add(node_id)

            if is_new:
                record_intel(
                    state.world,
                    t=state.clock.t,
                    kind="node",
                    to_id=node_id,
                    confidence=0.6,
                    source_kind="scan",
                    source_ref=current_id,
                )

            if (
                dist2 <= Balance.LOCAL_TRAVEL_RADIUS_LY ** 2
                and target.kind in {"relay", "station", "waystation", "ship", "derelict"}
                and current_id != node_id
            ):
                fine_km = self._maybe_set_fine_range(state, current_id, node_id)
                if fine_km is not None:
                    fine_range_updates.append({"node_id": node_id, "distance_km": fine_km})

        seen.sort()
        discovered.sort()
        fine_range_updates.sort(key=lambda item: str(item.get("node_id", "")))
        # Commit memory only after the full sweep succeeds. No new RNG draws,
        # manifest inventory or undetected contacts enter this record.
        observation = ScanObservation(
            observation_id=f"SCAN{state.world.next_scan_observation_seq:05d}",
            t=float(state.clock.t), position_ly=(x, y, z),
            origin_node_id=current_id if node else None, radius_ly=radius_ly,
            sensors_state=sensors_state, sensors_forced_offline=sensors_forced_offline,
            sensord_running=sensord_running, detection_factor=state_p,
            near_probability=float(Balance.SENSORS_DETECT_P_NEAR),
            far_probability=float(Balance.SENSORS_DETECT_P_FAR),
            detected_ids=tuple(seen), new_ids=tuple(discovered),
            guaranteed_ids=tuple(sorted(guaranteed_ids)),
            outcome=(ScanOutcome.NEW_CONTACTS if discovered else
                     ScanOutcome.KNOWN_CONTACTS_ONLY if seen else ScanOutcome.NO_SIGNALS),
            rng_counter=state.meta.rng_counter,
            job_key=str(job.internal_id or job.job_id) if job else None,
        )
        state.world.scan_observations.append(observation)
        state.world.next_scan_observation_seq += 1
        del state.world.scan_observations[:-SCAN_OBSERVATION_LIMIT]
        if job is not None:
            job.params["scan_observation_id"] = observation.observation_id
        return seen, discovered, fine_range_updates

    def _build_lore_context(self, state: GameState, node_id: str) -> LoreContext:
        return build_lore_context(state, node_id)

    def _collect_salvage_data_files(self, state: GameState, node_id: str) -> list[dict]:
        return collect_node_salvage_data_files(state, node_id)

    def _project_mountable_data_paths(self, fs: dict[str, FSNode], mount_root: str, files: list[dict]) -> list[str]:
        return project_mountable_data_paths(fs, mount_root, files)

    def _survey_recoverable_data_count(self, state: GameState, node_id: str) -> int:
        return survey_recoverable_data_count(state, node_id)

    def _survey_reports_data_signatures(self, state: GameState, node_id: str, job_id: str, data_available: bool) -> bool:
        return survey_reports_data_signatures(state, node_id, job_id, data_available)

    def _clear_tmp_node(self, state: GameState) -> list[Event]:
        """Remove the waypoint and return events for the caller to record once."""
        tmp_id = state.world.active_tmp_node_id
        if not tmp_id:
            return []
        events: list[Event] = []
        for job_key in list(state.jobs.active_job_ids):
            job = state.jobs.jobs.get(job_key)
            if not job or job.job_type not in {JobType.SCAN, JobType.ROUTE_SOLVE}:
                continue
            if tmp_id not in {job.target.id if job.target else None,
                              job.params.get("origin_node_id"), job.params.get("from_id")}:
                continue
            self._finalize_job(state.jobs, job, JobStatus.CANCELLED)
            event = self._make_job_outcome_event(
                state, job, EventType.JOB_FAILED, Severity.INFO,
                SourceRef(kind="ship", id=state.ship.ship_id),
                f"Job cancelled: {job.job_id}",
                data={"job_type": job.job_type.value, "message_key": "job_cancelled"},
            )
            events.append(event)
        world = state.world
        world.space.nodes.pop(tmp_id, None)
        world.known_links.pop(tmp_id, None)
        for links in world.known_links.values():
            links.discard(tmp_id)
        for node in world.space.nodes.values():
            node.links.discard(tmp_id)
        world.space.edges.pop(tmp_id, None)
        for origin, links in world.space.edges.items():
            if tmp_id in links:
                world.space.edges[origin] = [dest for dest in links if dest != tmp_id]
        # Scan can discover the waypoint itself; pool synchronization can then
        # create a pool for it. These indexes describe live nodes, not history.
        for values in (world.known_nodes, world.known_contacts, world.visited_nodes,
                       world.forced_hidden_nodes, world.salvage_tip_nodes):
            values.discard(tmp_id)
        for index in (world.known_intel, world.fine_ranges_km, world.node_pools, world.dead_nodes):
            index.pop(tmp_id, None)
        for pool in world.node_pools.values():
            if tmp_id in pool.uplink_route_pool:
                pool.uplink_route_pool = [dest for dest in pool.uplink_route_pool if dest != tmp_id]
        # Waypoints are not worldgen members; remove only this id if a live
        # sector index happens to reference it, leaving permanent topology alone.
        for sector in world.sector_states.values():
            if tmp_id in sector.node_ids:
                sector.node_ids = [nid for nid in sector.node_ids if nid != tmp_id]
            if sector.topology_hub_node_id == tmp_id:
                sector.topology_hub_node_id = None
            if sector.playable_hub_node_id == tmp_id:
                sector.playable_hub_node_id = None
        if not state.ship.operational_in_transit:
            if state.ship.transit_from == tmp_id:
                state.ship.transit_from = ""
            if state.ship.transit_to == tmp_id:
                state.ship.transit_to = ""
        # Intel items, terminal jobs and events retain their historical source.
        state.world.active_tmp_node_id = None
        state.world.active_tmp_from = None
        state.world.active_tmp_to = None
        state.world.active_tmp_progress = None
        return events

    def _drop_initial_unknown_node(self, state: GameState) -> None:
        unknown_id = "UNKNOWN"
        if state.world.current_node_id == unknown_id:
            return
        state.world.space.nodes.pop(unknown_id, None)
        state.world.known_contacts.discard(unknown_id)
        if hasattr(state.world, "known_nodes"):
            state.world.known_nodes.discard(unknown_id)
        state.world.visited_nodes.discard(unknown_id)
        state.world.fine_ranges_km.pop(unknown_id, None)
        state.world.known_links.pop(unknown_id, None)
        for links in state.world.known_links.values():
            links.discard(unknown_id)
        if hasattr(state.world, "dead_nodes"):
            state.world.dead_nodes.pop(unknown_id, None)

    def _apply_job_effect(self, state: GameState, job: Job) -> list[Event]:
        events: list[Event] = []
        if job.job_type == JobType.SELFTEST_REPAIR and job.target:
            system = state.ship.systems.get(job.target.id)
            if system:
                repair_amount = float(job.params.get("repair_amount", Balance.SELFTEST_REPAIR_AMOUNT))
                system.health = min(self._system_health_max_effective(system), system.health + repair_amount)
                self._apply_health_state(system, state, events, cause="selftest")
                events.append(
                    self._make_job_outcome_event(
                        state,
                        job,
                        EventType.JOB_COMPLETED,
                        Severity.INFO,
                        SourceRef(kind="ship_system", id=system.system_id),
                        f"Self-test repair completed: {system.system_id}",
                        data={
                            "job_type": job.job_type.value,
                            "message_key": "job_completed_selftest",
                        },
                    )
                )
            return events
        if job.job_type == JobType.REPAIR_SYSTEM and job.target:
            system = state.ship.systems.get(job.target.id)
            if system:
                self._drain_repair_operator_battery(state, job)
                repair_amount = float(job.params.get("repair_amount", Balance.ACTIVE_REPAIR_SYSTEM_AMOUNT))
                scrap_required = self._reserved_repair_scrap(job)
                scrap_refunded = max(0, int(round(float(job.params.get("repair_scrap_refunded", 0) or 0))))
                scrap_spent = max(0, scrap_required - scrap_refunded)
                system.health = min(self._system_health_max_effective(system), system.health + repair_amount)
                if system.system_id == "energy_distribution":
                    system.state_locked = False
                self._apply_health_state(system, state, events, cause="repair")
                events.append(
                    self._make_job_outcome_event(
                        state,
                        job,
                        EventType.JOB_COMPLETED,
                        Severity.INFO,
                        SourceRef(kind="ship_system", id=system.system_id),
                        f"Repair completed for {system.system_id}",
                        data={
                            "job_type": job.job_type.value,
                            "system_id": system.system_id,
                            "scrap_spent": scrap_spent,
                            "message_key": "job_completed_repair",
                        },
                    )
                )
            return events
        if job.job_type == JobType.REPAIR_DRONE and job.target:
            target_drone = state.ship.drones.get(job.target.id)
            if target_drone:
                self._drain_repair_operator_battery(state, job)
                repair_amount = float(job.params.get("repair_amount", 0.15))
                target_profile = self._drone_profile(state, target_drone)
                target_drone.integrity = min(target_profile.integrity_max_effective, target_drone.integrity + repair_amount)
                events.append(
                    self._make_job_outcome_event(
                        state,
                        job,
                        EventType.JOB_COMPLETED,
                        Severity.INFO,
                        SourceRef(kind="drone", id=target_drone.drone_id),
                        f"Drone repair completed for {target_drone.drone_id}",
                        data={
                            "job_type": job.job_type.value,
                            "drone_id": target_drone.drone_id,
                            "message_key": "job_completed_drone_repair",
                        },
                    )
                )
            return events

        if job.job_type == JobType.RECOVER_AUTH:
            level = str(job.params.get("level", "")).upper()
            if not level:
                return events
            already = level in state.os.auth_levels
            if not already:
                state.os.auth_levels.add(level)
            message = f"Credential cache restored: {level}" if not already else f"{level} already available"
            events.append(
                self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_COMPLETED,
                    Severity.INFO,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    message,
                    data={
                        "job_type": job.job_type.value,
                        "level": level,
                    },
                )
            )
            recompute_node_completion(state, node_id)
            return events

        if job.job_type == JobType.BOOT_SERVICE and job.target:
            interrupted = self._check_job_interruption(state, job)
            if interrupted is not None:
                self._finalize_job(state.jobs, job, JobStatus.FAILED)
                return [interrupted]
            system_id = job.params.get("system_id")
            system = state.ship.systems.get(system_id) if system_id else None
            if system and system.service:
                system.service.is_running = True
                system.service.last_boot_error = None
                if system.state_locked:
                    system.state_locked = False
                if not system.forced_offline:
                    self._apply_health_state(system, state, events, cause="boot")
                events.append(
                    self._make_job_outcome_event(
                        state,
                        job,
                        EventType.JOB_COMPLETED,
                        Severity.INFO,
                        SourceRef(kind="ship_system", id=system.system_id),
                        f"Service booted: {system.service.service_name}",
                        data={
                            "job_type": job.job_type.value,
                            "service": system.service.service_name,
                            "message_key": "job_completed_boot",
                        },
                    )
                )
                if system.service.service_name == "sensord":
                    if "ECHO_7" not in state.world.known_contacts and (
                        not hasattr(state.world, "known_nodes") or "ECHO_7" not in state.world.known_nodes
                    ):
                        state.world.known_contacts.add("ECHO_7")
                        if hasattr(state.world, "known_nodes"):
                            state.world.known_nodes.add("ECHO_7")
                        events.append(
                            self._make_event(
                                state,
                                EventType.SIGNAL_DETECTED,
                                Severity.INFO,
                                SourceRef(kind="ship_system", id=system.system_id),
                                "Signal detected: ECHO-7",
                                data={"contact_id": "ECHO_7", "message_key": "signal_detected"},
                            )
                        )
            return events

        if job.job_type == JobType.DEPLOY_DRONE and job.target:
            drone_id = job.params.get("drone_id")
            drone = state.ship.drones.get(drone_id) if drone_id else None
            if drone:
                drone.status = DroneStatus.DEPLOYED
                self._drain_drone_battery(state, drone, self._drone_job_battery_cost(job.job_type))
                if job.target.kind == "world_node":
                    drone.location = DroneLocation(kind="world_node", id=job.target.id)
                else:
                    drone.location = DroneLocation(kind="ship_sector", id=job.target.id)
                events.append(
                    self._make_job_outcome_event(
                        state,
                        job,
                        EventType.JOB_COMPLETED,
                        Severity.INFO,
                        SourceRef(kind="drone", id=drone.drone_id),
                        f"Drone deployed to {job.target.id}",
                        data={
                            "job_type": job.job_type.value,
                            "drone_id": drone.drone_id,
                            "sector_id": job.target.id,
                            "message_key": "job_completed_deploy",
                        },
                    )
                )
                events.extend(self._apply_drone_bay_damaged_integrity_risk(state, job, drone, "deploy"))
            return events

        if job.job_type == JobType.MOVE_DRONE and job.target:
            drone_id = job.params.get("drone_id")
            drone = state.ship.drones.get(drone_id) if drone_id else None
            if drone:
                if job.target.kind == "world_node":
                    drone.location = DroneLocation(kind="world_node", id=job.target.id)
                else:
                    drone.location = DroneLocation(kind="ship_sector", id=job.target.id)
                self._drain_drone_battery(state, drone, self._drone_job_battery_cost(job.job_type))
                events.append(
                    self._make_job_outcome_event(
                        state,
                        job,
                        EventType.JOB_COMPLETED,
                        Severity.INFO,
                        SourceRef(kind="drone", id=drone.drone_id),
                        f"Drone moved to {job.target.id}",
                        data={
                            "job_type": job.job_type.value,
                            "drone_id": drone.drone_id,
                            "sector_id": job.target.id,
                            "message_key": "job_completed_move",
                        },
                    )
                )
            return events

        if job.job_type == JobType.REBOOT_DRONE and job.target:
            drone_id = job.params.get("drone_id")
            drone = state.ship.drones.get(drone_id) if drone_id else None
            if drone:
                rng = self._job_rng(state, job)
                integrity = drone.integrity
                p_success = self._clamp(integrity, Balance.DRONE_REBOOT_P_MIN, Balance.DRONE_REBOOT_P_MAX)
                if rng.random() < p_success:
                    drone.status = DroneStatus.DOCKED
                    drone.location = DroneLocation(kind="ship_sector", id=self._drone_bay_sector_id(state))
                    self._drain_drone_battery(state, drone, self._drone_job_battery_cost(job.job_type))
                    events.append(
                        self._make_job_outcome_event(
                            state,
                            job,
                            EventType.JOB_COMPLETED,
                            Severity.INFO,
                            SourceRef(kind="drone", id=drone.drone_id),
                            f"Drone rebooted: {drone.drone_id}",
                            data={
                                "job_type": job.job_type.value,
                                "drone_id": drone.drone_id,
                                "message_key": "job_completed_reboot",
                            },
                        )
                    )
                else:
                    job.status = JobStatus.FAILED
                    events.append(
                        self._make_job_outcome_event(
                            state,
                            job,
                            EventType.JOB_FAILED,
                            Severity.WARN,
                            SourceRef(kind="drone", id=drone.drone_id),
                            f"Drone reboot failed: {drone.drone_id}",
                            data={
                                "job_type": job.job_type.value,
                                "drone_id": drone.drone_id,
                                "message_key": "job_failed_reboot",
                            },
                        )
                    )
            return events

        if job.job_type == JobType.RECALL_DRONE and job.target:
            drone_id = job.params.get("drone_id")
            drone = state.ship.drones.get(drone_id) if drone_id else None
            if drone:
                rng = self._rng(state)
                p_success = self._clamp(drone.integrity, Balance.DRONE_RECALL_P_MIN, Balance.DRONE_RECALL_P_MAX)
                if rng.random() < p_success:
                    drone.status = DroneStatus.DOCKED
                    drone.location = DroneLocation(kind="ship_sector", id=self._drone_bay_sector_id(state))
                    events.append(
                        self._make_job_outcome_event(
                            state,
                            job,
                            EventType.JOB_COMPLETED,
                            Severity.INFO,
                            SourceRef(kind="drone", id=drone.drone_id),
                            f"Drone recalled: {drone.drone_id}",
                            data={
                                "job_type": job.job_type.value,
                                "drone_id": drone.drone_id,
                                "message_key": "job_completed_recall",
                            },
                        )
                    )
                    events.extend(self._apply_drone_bay_damaged_integrity_risk(state, job, drone, "recall"))
                else:
                    job.status = JobStatus.FAILED
                    events.append(
                        self._make_job_outcome_event(
                            state,
                            job,
                            EventType.JOB_FAILED,
                            Severity.WARN,
                            SourceRef(kind="drone", id=drone.drone_id),
                            f"Drone recall failed: {drone.drone_id}",
                            data={
                                "job_type": job.job_type.value,
                                "drone_id": drone.drone_id,
                                "message_key": "job_failed_recall",
                            },
                        )
                    )
            return events

        if job.job_type == JobType.DOCK and job.target:
            state.world.current_node_id = job.target.id
            state.ship.current_node_id = job.target.id
            state.ship.docked_node_id = job.target.id
            node = state.world.space.nodes.get(job.target.id)
            if node:
                state.world.current_pos_ly = (node.x_ly, node.y_ly, node.z_ly)
                if node.kind != "transit":
                    state.world.visited_nodes.add(node.node_id)
                    close_window_on_orbit_entry(state, node.node_id)
            if state.world.active_tmp_node_id and job.target.id != state.world.active_tmp_node_id:
                events.extend(self._clear_tmp_node(state))
            events.append(
                self._make_event(
                    state,
                    EventType.DOCKED,
                    Severity.INFO,
                    SourceRef(kind="world", id=job.target.id),
                    f"Docked at {job.target.id}",
                    data={
                        "job_id": job.job_id,
                        "job_type": job.job_type.value,
                        "node_id": job.target.id,
                        "message_key": "docked",
                    },
                )
            )
            lore_ctx = self._build_lore_context(state, job.target.id)
            lore_result = maybe_deliver_lore(state, "dock", lore_ctx)
            events.extend(lore_result.events)
            recompute_node_completion(state, job.target.id)
            events.extend(evaluate_dead_nodes(state, "dock", debug=state.os.debug_enabled))
            events.extend(ensure_exploration_recovery(state, "dock"))
            return events

        if job.job_type == JobType.UNDOCK and job.target:
            node_id = job.params.get("node_id", job.target.id)
            state.ship.docked_node_id = None
            events.append(
                self._make_event(
                    state,
                    EventType.UNDOCKED,
                    Severity.INFO,
                    SourceRef(kind="world", id=node_id),
                    f"Undocked from {node_id}",
                    data={
                        "job_id": job.job_id,
                        "job_type": job.job_type.value,
                        "node_id": node_id,
                        "message_key": "undocked",
                    },
                )
            )
            return events

        if job.job_type == JobType.SALVAGE_SCRAP and job.target:
            node_id = job.params.get("node_id", job.target.id)
            node = state.world.space.nodes.get(node_id)
            requested = int(job.params.get("requested", 0))
            effective = int(job.params.get("effective", 0))
            recovered = 0
            if node:
                recovered = min(effective, node.salvage_scrap_available)
                node.salvage_scrap_available = max(0, node.salvage_scrap_available - recovered)
            state.ship.cargo_scrap += recovered
            state.ship.manifest_dirty = True
            drone_id = job.params.get("drone_id")
            drone = state.ship.drones.get(drone_id) if drone_id else None
            if drone:
                self._drain_drone_battery(state, drone, self._drone_job_battery_cost(job.job_type))
            events.append(
                self._make_event(
                    state,
                    EventType.SALVAGE_SCRAP_GAINED,
                    Severity.INFO,
                    SourceRef(kind="world", id=node_id),
                    f"Salvage gained: +{recovered} scrap",
                    data={
                        "amount": recovered,
                        "requested": requested,
                        "remaining": node.salvage_scrap_available if node else 0,
                        "node_id": node_id,
                        "message_key": "salvage_scrap_gained",
                    },
                )
            )
            if requested > recovered:
                events.append(
                    self._make_job_outcome_event(
                        state,
                        job,
                        EventType.JOB_COMPLETED,
                        Severity.INFO,
                        SourceRef(kind="world", id=node_id),
                        f"Only {recovered} scrap available; recovered {recovered}",
                        data={"message_key": "salvage_partial", "recovered": recovered, "node_id": node_id},
                    )
                )
            if node and node.salvage_scrap_available == 0 and not node.salvage_dry:
                node.salvage_dry = True
                events.append(
                    self._make_event(
                        state,
                        EventType.NODE_DEPLETED,
                        Severity.INFO,
                        SourceRef(kind="world", id=node_id),
                        "Node depleted",
                        data={"message_key": "salvage_depleted", "node_id": node_id},
                    )
                )
            if node and node.salvage_modules_available:
                rng = self._rng(state)
                if rng.random() < Balance.SALVAGE_SCRAP_FIND_MODULE_P:
                    module_id = rng.choice(node.salvage_modules_available)
                    node.salvage_modules_available.remove(module_id)
                    state.ship.cargo_modules.append(module_id)
                    state.ship.manifest_dirty = True
                    events.append(
                        self._make_event(
                            state,
                            EventType.SALVAGE_MODULE_FOUND,
                            Severity.INFO,
                            SourceRef(kind="world", id=node_id),
                            f"Module found: {module_id}",
                            data={
                                "module_id": module_id,
                                "node_id": node_id,
                                "message_key": "salvage_module_found",
                            },
                        )
                    )
            recompute_node_completion(state, node_id)
            return events

        if job.job_type == JobType.SALVAGE_MODULE and job.target:
            node_id = job.params.get("node_id", job.target.id)
            node = state.world.space.nodes.get(node_id)
            found = False
            if node and node.salvage_modules_available:
                rng = self._rng(state)
                if rng.random() < Balance.SALVAGE_MODULE_FIND_P:
                    module_id = rng.choice(node.salvage_modules_available)
                    node.salvage_modules_available.remove(module_id)
                    state.ship.cargo_modules.append(module_id)
                    state.ship.manifest_dirty = True
                    events.append(
                        self._make_event(
                            state,
                            EventType.SALVAGE_MODULE_FOUND,
                            Severity.INFO,
                            SourceRef(kind="world", id=node_id),
                            f"Module found: {module_id}",
                            data={
                                "module_id": module_id,
                                "node_id": node_id,
                                "message_key": "salvage_module_found",
                            },
                        )
                    )
                    found = True
            if not found:
                events.append(
                    self._make_job_outcome_event(
                        state,
                        job,
                        EventType.JOB_COMPLETED,
                        Severity.INFO,
                        SourceRef(kind="world", id=node_id),
                        "No modules found",
                        data={"message_key": "salvage_none", "node_id": node_id},
                    )
                )
            drone_id = job.params.get("drone_id")
            drone = state.ship.drones.get(drone_id) if drone_id else None
            if drone:
                self._drain_drone_battery(state, drone, self._drone_job_battery_cost(job.job_type))
            recompute_node_completion(state, node_id)
            return events

        if job.job_type == JobType.SALVAGE_DATA and job.target:
            node_id = job.params.get("node_id", job.target.id)
            files = self._collect_salvage_data_files(state, node_id)
            mount_root = normalize_path(f"/remote/{node_id}")
            if "/remote" not in state.os.fs:
                state.os.fs["/remote"] = FSNode(path="/remote", node_type=FSNodeType.DIR, access=AccessLevel.GUEST)
            if mount_root not in state.os.fs:
                state.os.fs[mount_root] = FSNode(path=mount_root, node_type=FSNodeType.DIR, access=AccessLevel.GUEST)
            mounted_paths_new, mounted_paths_existing, mounted_paths_total = mount_projection_breakdown(
                state.os.fs,
                mount_root,
                files,
            )
            count = mount_files(state.os.fs, mount_root, files)
            drone_id = job.params.get("drone_id")
            drone = state.ship.drones.get(drone_id) if drone_id else None
            if drone:
                self._drain_drone_battery(state, drone, self._drone_job_battery_cost(job.job_type))
            lore_ctx = self._build_lore_context(state, node_id)
            lore_result = maybe_deliver_lore(state, "salvage_data", lore_ctx, count_trigger=False)
            if count > 0 or lore_result.files or lore_result.events:
                counters = state.world.lore.counters
                counters["salvage_data_count"] = counters.get("salvage_data_count", 0) + 1
            recompute_node_completion(state, node_id)
            events.append(
                self._make_event(
                    state,
                    EventType.DATA_SALVAGED,
                    Severity.INFO,
                    SourceRef(kind="world", id=node_id),
                    (
                        f"Data salvaged at {mount_root}/: "
                        f"new={count}, already_mounted={len(mounted_paths_existing)}, total={len(mounted_paths_total)}"
                    ),
                    data={
                        "node_id": node_id,
                        "files_count": count,
                        "files_new_count": count,
                        "files_already_mounted_count": len(mounted_paths_existing),
                        "files_total_eligible_count": len(mounted_paths_total),
                        "mount_root": mount_root,
                        "mounted_paths": mounted_paths_new,
                        "mounted_paths_new": mounted_paths_new,
                        "mounted_paths_existing": mounted_paths_existing,
                        "tip_key": "data_salvaged_cat",
                    },
                )
            )
            events.extend(lore_result.events)
            events.extend(evaluate_dead_nodes(state, "salvage_data", debug=state.os.debug_enabled))
            events.extend(ensure_exploration_recovery(state, "salvage_data"))
            return events

        if job.job_type == JobType.SURVEY_DRONE and job.target:
            node_id = job.params.get("node_id", job.target.id)
            node = state.world.space.nodes.get(node_id)
            scrap_available = int(node.salvage_scrap_available) if node else 0
            modules_detected = bool(node.salvage_modules_available) if node else False
            recoverable_drones = int(node.recoverable_drones_count) if node else 0
            recoverable_data_files = self._survey_recoverable_data_count(state, node_id)
            data_signatures_detected = self._survey_reports_data_signatures(
                state,
                node_id,
                str(job.internal_id or job.job_id),
                recoverable_data_files > 0,
            )
            uplink_detected = bool(node and "uplink" in information_capabilities(node.kind))
            recompute_node_completion(state, node_id)
            pool = state.world.node_pools.get(node_id)
            drone_id = job.params.get("drone_id")
            drone = state.ship.drones.get(drone_id) if drone_id else None
            if drone:
                self._drain_drone_battery(state, drone, self._drone_job_battery_cost(job.job_type))
            events.append(
                self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_COMPLETED,
                    Severity.INFO,
                    SourceRef(kind="world", id=node_id),
                    f"Survey complete: {node_id}",
                    data={
                        "job_type": job.job_type.value,
                        "node_id": node_id,
                        "scrap_available": scrap_available,
                        "modules_detected": modules_detected,
                        "recoverable_drones_count": recoverable_drones,
                        "data_recoverable_files_count": recoverable_data_files,
                        "data_signatures_detected": data_signatures_detected,
                        "scrap_complete": bool(pool.scrap_complete) if pool else False,
                        "data_complete": bool(pool.data_complete) if pool else False,
                        "extras_complete": bool(pool.extras_complete) if pool else False,
                        "node_cleaned": bool(pool.node_cleaned) if pool else False,
                        "uplink_detected": uplink_detected,
                        "message_key": "job_completed_drone_survey",
                    },
                )
            )
            return events

        if job.job_type == JobType.SALVAGE_DRONE and job.target:
            node_id = job.params.get("node_id", job.target.id)
            node = state.world.space.nodes.get(node_id)
            recovered_ids: list[str] = []
            recovered_count = 0
            if node and node.recoverable_drones_count > 0:
                recovered_count = int(node.recoverable_drones_count)
                node.recoverable_drones_count = 0
                for _ in range(recovered_count):
                    drone_id = self._next_fleet_drone_id(state)
                    integrity, battery, dose = self._roll_salvaged_drone_stats(state)
                    installed_modules = self._roll_salvaged_drone_modules(state, node_id, drone_id)
                    state.ship.drones[drone_id] = DroneState(
                        drone_id=drone_id,
                        name=f"Drone-{drone_id[1:].zfill(2)}",
                        status=DroneStatus.DOCKED,
                        location=DroneLocation(kind="ship_sector", id=self._drone_bay_sector_id(state)),
                        integrity=integrity,
                        battery=battery,
                        dose_rad=dose,
                        radiation_level=self._drone_dose_level(dose),
                        installed_modules=installed_modules,
                        module_slots_max=2,
                        cargo_capacity_base=Balance.DRONE_CARGO_CAPACITY_BASE,
                    )
                    recovered_ids.append(drone_id)
            drone_id = job.params.get("drone_id")
            drone = state.ship.drones.get(drone_id) if drone_id else None
            if drone:
                self._drain_drone_battery(state, drone, self._drone_job_battery_cost(job.job_type))
            events.append(
                self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_COMPLETED,
                    Severity.INFO,
                    SourceRef(kind="world", id=node_id),
                    f"Drone salvage complete: recovered {recovered_count} drone(s)",
                    data={
                        "job_type": job.job_type.value,
                        "node_id": node_id,
                        "recovered_count": recovered_count,
                        "recovered_ids": recovered_ids,
                        "message_key": "job_completed_drone_salvage",
                    },
                )
            )
            return events

        if job.job_type == JobType.SCAN:
            # Terminal jobs and already-applied effects cannot replay a sweep,
            # even after its record has aged out of the bounded history.
            if (job.params.get("scan_observation_id") or job.terminal_seq is not None
                or job.status in {JobStatus.FAILED, JobStatus.CANCELLED}):
                return events
            origin_node_id = str(job.params.get("origin_node_id", job.target.id if job.target else state.world.current_node_id) or "")
            try:
                seen, discovered, fine_range_updates = self._perform_scan(state, job=job)
            except Exception as exc:
                # A failed materialization/evaluation is not a negative sweep.
                events.append(self._make_job_outcome_event(
                    state, job, EventType.JOB_FAILED, Severity.WARN,
                    SourceRef(kind="world", id=origin_node_id),
                    "Scan interrupted: observation incomplete; no result recorded",
                    data={"job_type": job.job_type.value, "node_id": origin_node_id,
                          "message_key": "job_failed_scan_incomplete",
                          "reason": "scan_evaluation_incomplete", "error_type": type(exc).__name__},
                ))
                return events
            for node_id in discovered:
                events.append(
                    self._make_event(
                        state,
                        EventType.SIGNAL_DETECTED,
                        Severity.INFO,
                        SourceRef(kind="world", id=node_id),
                        f"Signal detected: {node_id}",
                        data={"contact_id": node_id, "message_key": "signal_detected"},
                    )
                )
            events.append(
                self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_COMPLETED,
                    Severity.INFO,
                    SourceRef(kind="world", id=origin_node_id or state.world.current_node_id),
                    f"Scan completed at {origin_node_id or state.world.current_node_id}",
                    data={
                        "job_type": job.job_type.value,
                        "node_id": origin_node_id or state.world.current_node_id,
                        "seen_ids": seen,
                        "new_ids": discovered,
                        "fine_range_updates": fine_range_updates,
                        "observation_id": job.params["scan_observation_id"],
                        "scan_outcome": state.world.scan_observations[-1].outcome.value,
                        "message_key": "job_completed_scan",
                    },
                )
            )
            events.extend(evaluate_dead_nodes(state, "scan", debug=state.os.debug_enabled))
            events.extend(ensure_exploration_recovery(state, "scan"))
            return events

        if job.job_type == JobType.ROUTE_SOLVE and job.target:
            node_id = job.params.get("node_id", job.target.id)
            from_id = job.params.get("from_id", state.world.current_node_id)
            link_added = False
            if is_hop_within_cap(state.world, from_id, node_id, float(Balance.MAX_ROUTE_HOP_LY)):
                link_added = add_known_link(state.world, from_id, node_id, bidirectional=True)
            else:
                distance = distance_between_nodes_ly(state.world, from_id, node_id)
                missing_id = from_id if from_id not in state.world.space.nodes else node_id
                events.append(
                    self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="world", id=node_id),
                        (
                            f"Route solve rejected: node {missing_id} not found"
                            if distance is None else
                            f"Route solve rejected: hop exceeds cap "
                            f"({float(job.params.get('distance_ly', 0.0)):.2f}ly > {Balance.MAX_ROUTE_HOP_LY:.1f}ly)"
                        ),
                        data={
                            "message_key": "boot_blocked",
                            "reason": "node_missing" if distance is None else "hop_cap_exceeded",
                            "from_id": from_id,
                            "node_id": missing_id if distance is None else node_id,
                            "distance_ly": float(job.params.get("distance_ly", 0.0)),
                            "max_hop_ly": float(Balance.MAX_ROUTE_HOP_LY),
                        },
                    )
                )
                return events
            if link_added:
                state.world.known_nodes.add(node_id)
                state.world.known_contacts.add(node_id)
            self._maybe_set_fine_range(state, from_id, node_id)
            events.append(
                self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_COMPLETED,
                    Severity.INFO,
                    SourceRef(kind="world", id=node_id),
                    f"Route solved: {from_id} -> {node_id}",
                    data={
                        "job_type": job.job_type.value,
                        "from_id": from_id,
                        "node_id": node_id,
                        "message_key": "job_completed_route",
                    },
                )
            )
            events.extend(evaluate_dead_nodes(state, "route", debug=state.os.debug_enabled))
            events.extend(ensure_exploration_recovery(state, "route"))
            return events

        if job.job_type == JobType.INSTALL_MODULE and job.target:
            module_id = job.params.get("module_id")
            drone_id = job.params.get("drone_id")
            drone = state.ship.drones.get(drone_id) if drone_id else None
            if drone:
                self._drain_drone_battery(state, drone, self._drone_job_battery_cost(job.job_type))
            effects: dict = {}
            if module_id and module_id in state.ship.cargo_modules:
                modules = load_modules()
                mod = modules.get(module_id, {})
                effects = mod.get("effects", {})
                scrap_cost = int(job.params.get("scrap_cost", mod.get("scrap_cost", 0)))
                state.ship.cargo_scrap = max(0, state.ship.cargo_scrap - scrap_cost)
                prev_installed = list(state.ship.installed_modules or [])
                state.ship.cargo_modules.remove(module_id)
                state.ship.manifest_dirty = True
                state.ship.installed_modules.append(module_id)
                self._recompute_ship_module_effects(state, previous_installed_modules=prev_installed)
                self._apply_health_state(state.ship.systems["engines"], state, events, cause="module_install")
            events.append(
                self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_COMPLETED,
                    Severity.INFO,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Module installed: {module_id}",
                    data={
                        "job_type": job.job_type.value,
                        "module_id": module_id,
                        "message_key": "job_completed_install",
                    },
                )
            )
            events.append(
                self._make_event(
                    state,
                    EventType.MODULE_INSTALLED,
                    Severity.INFO,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Module installed: {module_id}",
                    data={"module_id": module_id, "effects": effects},
                )
            )
            return events

        if job.job_type == JobType.UNINSTALL_MODULE and job.target:
            module_id = str(job.params.get("module_id", "") or "")
            drone_id = str(job.params.get("drone_id", "") or "")
            drone = state.ship.drones.get(drone_id) if drone_id else None
            if drone:
                self._drain_drone_battery(state, drone, self._drone_job_battery_cost(job.job_type))
            if module_id and module_id in list(state.ship.installed_modules or []):
                prev_installed = list(state.ship.installed_modules or [])
                state.ship.installed_modules.remove(module_id)
                state.ship.cargo_modules.append(module_id)
                state.ship.manifest_dirty = True
                self._recompute_ship_module_effects(state, previous_installed_modules=prev_installed)
                self._apply_health_state(state.ship.systems["engines"], state, events, cause="module_uninstall")
            events.append(
                self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_COMPLETED,
                    Severity.INFO,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Module uninstalled: {module_id}",
                    data={
                        "job_type": job.job_type.value,
                        "module_id": module_id,
                        "message_key": "job_completed_uninstall",
                    },
                )
            )
            return events

        if job.job_type == JobType.DRONE_INSTALL_MODULE and job.target:
            module_id = str(job.params.get("module_id", "") or "")
            target_drone_id = str(job.params.get("target_drone_id", "") or "")
            target_drone = state.ship.drones.get(target_drone_id)
            effects: dict = {}
            installed_ok = False
            if target_drone and module_id and module_id in state.ship.cargo_modules:
                modules = load_modules()
                mod = modules.get(module_id, {})
                if str(mod.get("scope", "ship")) == "drone":
                    slot_cost = int(mod.get("slot_cost", 1) or 1)
                    used_slots = self._drone_slots_used(target_drone, modules)
                    if used_slots + slot_cost <= max(0, int(target_drone.module_slots_max)):
                        scrap_cost = int(job.params.get("scrap_cost", mod.get("scrap_cost", 0)))
                        state.ship.cargo_scrap = max(0, state.ship.cargo_scrap - scrap_cost)
                        target_drone.installed_modules.append(module_id)
                        state.ship.cargo_modules.remove(module_id)
                        state.ship.manifest_dirty = True
                        effects = mod.get("drone_effects", {}) or {}
                        installed_ok = True
            if not installed_ok:
                events.append(
                    self._make_job_outcome_event(
                        state,
                        job,
                        EventType.JOB_FAILED,
                        Severity.WARN,
                        SourceRef(kind="drone", id=target_drone_id or job.target.id),
                        f"Drone module install failed: {module_id} -> {target_drone_id}",
                        data={
                            "job_type": job.job_type.value,
                            "module_id": module_id,
                            "drone_id": target_drone_id,
                            "message_key": "job_failed_drone_install",
                        },
                    )
                )
                return events

            events.append(
                self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_COMPLETED,
                    Severity.INFO,
                    SourceRef(kind="drone", id=target_drone_id or job.target.id),
                    f"Drone module installed: {module_id} -> {target_drone_id}",
                    data={
                        "job_type": job.job_type.value,
                        "module_id": module_id,
                        "drone_id": target_drone_id,
                        "message_key": "job_completed_drone_install",
                    },
                )
            )
            events.append(
                self._make_event(
                    state,
                    EventType.MODULE_INSTALLED,
                    Severity.INFO,
                    SourceRef(kind="drone", id=target_drone_id or job.target.id),
                    f"Drone module installed: {module_id}",
                    data={"module_id": module_id, "effects": effects, "scope": "drone", "drone_id": target_drone_id},
                )
            )
            return events

        if job.job_type == JobType.DRONE_UNINSTALL_MODULE and job.target:
            module_id = str(job.params.get("module_id", "") or "")
            target_drone_id = str(job.params.get("target_drone_id", "") or "")
            target_drone = state.ship.drones.get(target_drone_id)
            uninstall_ok = False
            if target_drone and module_id in list(target_drone.installed_modules or []):
                target_drone.installed_modules.remove(module_id)
                state.ship.cargo_modules.append(module_id)
                state.ship.manifest_dirty = True
                profile = self._drone_profile(state, target_drone)
                target_drone.battery = min(target_drone.battery, profile.battery_max_effective)
                target_drone.integrity = min(target_drone.integrity, profile.integrity_max_effective)
                uninstall_ok = True
            if not uninstall_ok:
                events.append(
                    self._make_job_outcome_event(
                        state,
                        job,
                        EventType.JOB_FAILED,
                        Severity.WARN,
                        SourceRef(kind="drone", id=target_drone_id or job.target.id),
                        f"Drone module uninstall failed: {module_id} <- {target_drone_id}",
                        data={
                            "job_type": job.job_type.value,
                            "module_id": module_id,
                            "drone_id": target_drone_id,
                            "message_key": "job_failed_drone_uninstall",
                        },
                    )
                )
                return events

            events.append(
                self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_COMPLETED,
                    Severity.INFO,
                    SourceRef(kind="drone", id=target_drone_id or job.target.id),
                    f"Drone module uninstalled: {module_id} <- {target_drone_id}",
                    data={
                        "job_type": job.job_type.value,
                        "module_id": module_id,
                        "drone_id": target_drone_id,
                        "message_key": "job_completed_drone_uninstall",
                    },
                )
            )
            return events

        if job.job_type == JobType.CARGO_AUDIT:
            ship = state.ship
            ship.manifest_scrap = ship.cargo_scrap
            ship.manifest_modules = list(ship.cargo_modules)
            ship.manifest_dirty = False
            ship.manifest_last_sync_t = state.clock.t
            events.append(
                self._make_job_outcome_event(
                    state,
                    job,
                    EventType.JOB_COMPLETED,
                    Severity.INFO,
                    SourceRef(kind="ship", id=ship.ship_id),
                    "Inventory synchronized",
                    data={
                        "job_type": job.job_type.value,
                        "message_key": "job_completed_cargo_audit",
                    },
                )
            )
            return events

        return events

    def _compute_load_kw(self, state: GameState) -> float:
        systems = state.ship.systems.values()
        job_load_kw = 0.0
        for job in state.jobs.jobs.values():
            if job.status == JobStatus.RUNNING and job.power_draw_kw > 0.0:
                job_load_kw += job.power_draw_kw
        if state.ship.op_mode == "CRUISE":
            cruise_shed_targets = {"sensors", "data_core", "drone_bay"}
            def _factor(sys: ShipSystem) -> float:
                if sys.state == SystemState.OFFLINE:
                    return 0.0
                if sys.system_id in cruise_shed_targets and sys.forced_offline:
                    return 0.0
                if "critical" in sys.tags or sys.system_id in {"energy_distribution"}:
                    return 1.0
                if sys.system_id in cruise_shed_targets:
                    return 1.0
                if sys.system_id == "comms":
                    return 1.0
                return 0.1
            return sum(sys.p_effective_kw() * _factor(sys) for sys in systems) + job_load_kw
        return sum(system.p_effective_kw() for system in systems if system.state != SystemState.OFFLINE) + job_load_kw

    @staticmethod
    def _is_local_hop(state: GameState, from_id: str, to_id: str, distance_ly: float) -> bool:
        a = state.world.space.nodes.get(from_id)
        b = state.world.space.nodes.get(to_id)
        return bool(a and b and distance_ly <= Balance.LOCAL_TRAVEL_RADIUS_LY
                    and sector_id_for_pos(a.x_ly, a.y_ly, a.z_ly)
                    == sector_id_for_pos(b.x_ly, b.y_ly, b.z_ly))

    def engine_fuel_cost(self, state: GameState, distance_ly: float, speed: float | None = None) -> float:
        """Provisional P-TECH-001 price; pure, unrounded capsule equivalents."""
        if not math.isfinite(distance_ly) or distance_ly < 0.0:
            raise ValueError("Invalid travel distance")
        speed = state.ship.effective_cruise_speed() if speed is None else speed
        if speed not in Balance.ENGINE_SPEED_FUEL_MULTIPLIERS:
            raise ValueError("Unavailable engine target speed / Velocidad objetivo de motores no disponible")
        engines = state.ship.systems["engines"]
        maximum = engines.health_max_effective
        integrity = self._clamp(engines.health / maximum) if maximum > 0.0 else 0.0
        modules = load_modules()
        multiplier = math.prod(
            float(modules.get(mid, {}).get("effects", {}).get("engine_fuel_mult", 1.0))
            for mid in sorted(set(state.ship.installed_modules))
        )
        return ((0.5 + distance_ly / 10.0) * (1.0 + 1.5 * (1.0 - integrity) ** 2)
                * multiplier * Balance.ENGINE_SPEED_FUEL_MULTIPLIERS[speed])

    def estimate_travel_fuel(self, state: GameState, destination_id: str) -> float | None:
        """Read-only public estimate, restricted to acquired, valid direct routes.

        None means no estimable known hop, rather than a free journey. Does not
        populate ranges, generate sectors, consume RNG or change navigation.
        """
        distance = self._known_hop_distance(state, destination_id)
        if distance is None:
            return None
        if self._is_local_hop(state, state.world.current_node_id, destination_id, distance):
            return 0.0
        speed = state.ship.effective_cruise_speed()
        return self.engine_fuel_cost(state, distance, speed) if speed > 0.0 else None

    def estimate_travel_duration(self, state: GameState, destination_id: str) -> float | None:
        """Read-only galactic seconds for an acquired direct hop, at current speed.

        Does not promise departure permission or sufficient fuel. Unavailable
        engines have no duration estimate; an active transit keeps its own ETA.
        """
        distance = self._known_hop_distance(state, destination_id)
        if distance is None or state.ship.engine_operating_state() in {SystemState.OFFLINE, SystemState.CRITICAL}:
            return None
        origin = state.world.current_node_id
        if self._is_local_hop(state, origin, destination_id, distance):
            fine = state.world.fine_ranges_km.get(destination_id)
            if fine is None:
                fine = self._compute_fine_range_km(state, origin, destination_id)
            return fine / max(0.1, Balance.LOCAL_TRAVEL_SPEED_KM_S)
        profile = self.estimate_travel_profile(state, destination_id)
        return profile.total_galactic_s if profile is not None else None

    def estimate_travel_profile(self, state: GameState, destination_id: str) -> TravelPlan | None:
        """Read-only interstellar profile using the productive nominal acceleration."""
        distance = self._known_hop_distance(state, destination_id)
        if distance is None or self._is_local_hop(state, state.world.current_node_id,
                                                  destination_id, distance):
            return None
        speed = state.ship.effective_cruise_speed()
        if speed <= 0 or state.ship.engine_operating_state() in {SystemState.OFFLINE, SystemState.CRITICAL}:
            return None
        try:
            return plan_travel(light_years_to_metres(distance), speed,
                               self.NOMINAL_PROPER_ACCELERATION_M_S2)
        except ValueError:
            return None

    def _known_hop_distance(self, state: GameState, destination_id: str) -> float | None:
        """Acquired route boundary shared by public fuel and duration queries."""
        world = state.world
        origin = world.current_node_id
        if (destination_id == origin or "engines" not in state.ship.systems
                or destination_id not in (world.known_nodes | set(world.known_intel))
                or destination_id not in world.known_links.get(origin, set())
                or not is_hop_within_cap(world, origin, destination_id)):
            return None
        distance = distance_between_nodes_ly(world, origin, destination_id)
        if distance is None or not math.isfinite(distance) or distance < 0.0:
            return None
        return distance

    def _distance_between_nodes(self, state: GameState, from_id: str, to_id: str) -> float:
        nodes = state.world.space.nodes
        a = nodes.get(from_id)
        b = nodes.get(to_id)
        if not a or not b:
            return 0.0
        dx = float(a.x_ly) - float(b.x_ly)
        dy = float(a.y_ly) - float(b.y_ly)
        dz = float(a.z_ly) - float(b.z_ly)
        return math.sqrt(dx * dx + dy * dy + dz * dz)

    def _auto_load_shed(self, state: GameState, p_capacity: float, p_load: float) -> list[Event]:
        if state.os.god_active:
            return []
        events: list[Event] = []
        systems_sorted = sorted(
            state.ship.systems.values(),
            key=lambda s: s.priority,
            reverse=True,
        )
        for system in systems_sorted:
            if p_load <= p_capacity:
                break
            if system.forced_offline or system.state == SystemState.OFFLINE or system.priority == 1:
                continue
            prev_load = system.p_effective_kw()
            old_state = system.state
            system.state = SystemState.OFFLINE
            system.forced_offline = True
            system.auto_offline_reason = "load_shed"
            p_load -= prev_load
            events.append(
                self._make_event(
                    state,
                    EventType.SYSTEM_STATE_CHANGED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    f"Load shedding: {system.system_id} -> OFFLINE",
                    data={
                        "from": old_state.value,
                        "to": system.state.value,
                        "cause": "load_shed",
                        "health": system.health,
                    },
                )
            )
        if p_load > p_capacity:
            state.ship.power.brownout = True
            events.extend(
                self._ensure_alert(
                    state,
                    EventType.POWER_NET_DEFICIT,
                    Severity.CRITICAL,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    "Capacity exceeded, vital systems at risk",
                    data={
                        "message_key": "power_net_deficit",
                        "reason": "capacity_exceeded",
                        "p_load_kw": p_load,
                        "p_capacity_kw": p_capacity,
                    },
                )
            )
        return events

    def _apply_degradation(
        self,
        state: GameState,
        dt_ship: float,
        power_quality: float,
        brownout_sustained: bool,
        internal_rad: float,
        *,
        in_transit: bool | None = None,
        op_mode: str | None = None,
    ) -> list[Event]:
        """Ordinary system ageing in proper seconds; optional sampled flight context."""
        if state.os.god_active:
            return []
        events: list[Event] = []
        moving = state.ship.in_transit if in_transit is None else in_transit
        mode = state.ship.op_mode if op_mode is None else op_mode
        for system in state.ship.systems.values():
            system.health = max(
                0.0,
                system.health - ordinary_wear_rate(
                    system, power_quality, brownout_sustained, internal_rad,
                    in_transit=moving, op_mode=mode,
                ) * dt_ship,
            )
            self._apply_health_state(system, state, events, cause="degradation")
        return events

    def _apply_radiation(self, state: GameState, dt: float, env_rad: float) -> None:
        if state.os.god_active:
            return
        for drone in state.ship.drones.values():
            if drone.status == DroneStatus.DOCKED:
                continue
            drone.dose_rad += env_rad * drone.shield_factor * dt

    def _passive_repair_context(self, state: GameState) -> _PassiveRepairContext:
        """Capture conditions that must hold throughout a repair interval."""
        distribution = state.ship.systems.get("energy_distribution")
        distribution_offline = bool(
            not state.os.god_active and distribution and distribution.state == SystemState.OFFLINE)
        rate, scrap_mult, fail_p, fail_hit = self._drone_bay_repair_profile(state)
        if distribution_offline:
            rate = 0.0
        cost = max(1, int(round(scrap_mult))) if rate > 0.0 else 0
        candidates: list[tuple[str, float, float]] = []
        if rate > 0.0 and state.ship.cargo_scrap >= cost:
            bay_id = self._drone_bay_sector_id(state)
            for drone_id in sorted(state.ship.drones):
                drone = state.ship.drones[drone_id]
                if (drone.status != DroneStatus.DOCKED
                        or drone.location.kind != "ship_sector"
                        or canonical_ship_sector_id(drone.location.id) != bay_id):
                    continue
                maximum = self._drone_profile(state, drone).integrity_max_effective
                if drone.integrity < maximum:
                    candidates.append((drone_id, drone.integrity, maximum))
        return _PassiveRepairContext(rate, cost, fail_p, fail_hit,
                                     state.ship.cargo_scrap, tuple(candidates))

    def _advance_passive_drone_repair(
        self, state: GameState, proper_dt: float,
        start: _PassiveRepairContext,
    ) -> None:
        """Resolve only due P-time opportunities, ordered by time then ID."""
        if not math.isfinite(proper_dt) or proper_dt < 0.0:
            raise ValueError("passive repair proper time must be finite and nonnegative")
        if proper_dt == 0.0 or not start.candidates:
            return
        end = self._passive_repair_context(state)
        if ((start.rate_mult, start.scrap_cost, start.fail_p, start.fail_hit, start.scrap)
                != (end.rate_mult, end.scrap_cost, end.fail_p, end.fail_hit, end.scrap)):
            # Ordinary jobs and regulation have no common causal cuts yet.
            # Never credit the whole interval under conditions reached later.
            return
        end_candidates = {key: (integrity, maximum)
                          for key, integrity, maximum in end.candidates}
        cadence = Balance.DRONE_PASSIVE_REPAIR_INTERVAL_PROPER_S
        if not math.isfinite(cadence) or cadence <= 0.0:
            raise ValueError("passive repair cadence must be finite and positive")
        tolerance = 16 * math.ulp(max(1.0, cadence))
        queue: list[tuple[float, str]] = []
        progress_before: dict[str, float] = {}
        maximum_by_id: dict[str, float] = {}
        attempts: dict[str, int] = {}
        for drone_id, integrity, maximum in start.candidates:
            if end_candidates.get(drone_id) != (integrity, maximum):
                continue
            progress = state.ship.drones[drone_id].passive_repair_progress_s
            if not math.isfinite(progress) or progress < 0.0 or progress >= cadence:
                raise ValueError("passive repair progress is outside cadence")
            progress_before[drone_id] = progress
            maximum_by_id[drone_id] = maximum
            attempts[drone_id] = 0
            heapq.heappush(queue, (cadence - progress, drone_id))
        exhausted_at: float | None = None
        while queue and queue[0][0] <= proper_dt + tolerance:
            when, drone_id = heapq.heappop(queue)
            drone = state.ship.drones[drone_id]
            if drone.integrity >= maximum_by_id[drone_id]:
                continue
            if state.ship.cargo_scrap < start.scrap_cost:
                exhausted_at = when
                break
            state.ship.cargo_scrap -= start.scrap_cost
            state.ship.manifest_dirty = True
            attempts[drone_id] += 1
            if start.fail_p > 0.0 and self._rng(state).random() < start.fail_p:
                if not state.os.god_active:
                    drone.integrity = max(0.0, drone.integrity - start.fail_hit)
            else:
                gain = Balance.DRONE_REPAIR_INTEGRITY_PER_SCRAP * start.rate_mult
                drone.integrity = min(maximum_by_id[drone_id], drone.integrity + gain)
            if drone.integrity < maximum_by_id[drone_id]:
                heapq.heappush(queue, (when + cadence, drone_id))
            if state.ship.cargo_scrap < start.scrap_cost:
                exhausted_at = when
                break
        elapsed = min(proper_dt, exhausted_at) if exhausted_at is not None else proper_dt
        for drone_id, progress in progress_before.items():
            drone = state.ship.drones[drone_id]
            if drone.integrity >= maximum_by_id[drone_id]:
                drone.passive_repair_progress_s = 0.0
                continue
            remaining = progress + elapsed - attempts[drone_id] * cadence
            # A simultaneous opportunity that lost the last scrap is not banked.
            drone.passive_repair_progress_s = (
                0.0 if remaining >= cadence - tolerance
                else max(0.0, remaining))

    def _update_drone_maintenance(
        self, state: GameState, dt: float, *,
        repair_proper_dt: float | None = None,
        repair_start: _PassiveRepairContext | None = None,
    ) -> None:
        for drone in state.ship.drones.values():
            if drone.status == DroneStatus.DEPLOYED:
                self._drain_drone_battery(state, drone, Balance.DRONE_BATTERY_IDLE_DRAIN_DEPLOYED_PER_S * dt)
            if drone.status != DroneStatus.DOCKED and not state.os.god_active:
                decay_mult = self._drone_rad_decay_mult(drone.dose_rad)
                drone.integrity = max(
                    0.0,
                    drone.integrity - Balance.DRONE_BASE_DECAY_PER_S * decay_mult * dt,
                )
        support = self._drone_bay_support_snapshot(state)
        decon_rate = float(support["decon_rate"])
        for drone in state.ship.drones.values():
            if drone.status == DroneStatus.DOCKED:
                if decon_rate > 0.0:
                    drone.dose_rad = max(0.0, drone.dose_rad - decon_rate * dt)
        self._advance_passive_drone_repair(
            state, dt if repair_proper_dt is None else repair_proper_dt,
            repair_start if repair_start is not None else self._passive_repair_context(state))

    def _update_drone_battery_alerts(self, state: GameState, drone_id: str | None = None) -> list[Event]:
        events: list[Event] = []
        threshold = Balance.DRONE_LOW_BATTERY_THRESHOLD
        for drone in state.ship.drones.values():
            if drone_id is not None and drone.drone_id != drone_id:
                continue
            battery_ratio = self._drone_battery_ratio(state, drone)
            if battery_ratio <= threshold:
                if not drone.low_battery_warned:
                    event = self._make_event(
                        state,
                        EventType.DRONE_LOW_BATTERY,
                        Severity.WARN,
                        SourceRef(kind="drone", id=drone.drone_id),
                        f"Drone low battery: {drone.drone_id}",
                        data={
                                "message_key": "drone_low_battery",
                                "drone_id": drone.drone_id,
                                "battery": drone.battery,
                                "battery_ratio": battery_ratio,
                                "threshold": threshold,
                            },
                        )
                    events.append(event)
                    drone.low_battery_warned = True
                if drone.status == DroneStatus.DEPLOYED and drone.battery <= 0.0:
                    drone.status = DroneStatus.DISABLED
                    events.append(
                        self._make_event(
                            state,
                            EventType.DRONE_DISABLED,
                            Severity.WARN,
                            SourceRef(kind="drone", id=drone.drone_id),
                            f"Drone disabled: {drone.drone_id}",
                            data={
                                "message_key": "drone_disabled",
                                "reason": "battery_depleted",
                                "drone_id": drone.drone_id,
                            },
                        )
                    )
            else:
                if drone.low_battery_warned:
                    drone.low_battery_warned = False
            if (
                drone.status == DroneStatus.DEPLOYED
                and drone.autorecall_enabled
                and drone.battery <= self._drone_return_reserve(state, drone) + 1e-12
                and not self._drone_has_active_job(state, drone.drone_id, JobType.RECALL_DRONE)
            ):
                auto_recall_events = self._enqueue_drone_autorecall(state, drone)
                events.extend(auto_recall_events)
            elif not drone.autorecall_enabled or drone.status == DroneStatus.DOCKED or drone.battery > self._drone_return_reserve(state, drone) + 1e-12:
                drone.autorecall_block_reason = None
        return events

    def _has_active_jobs_for_owner(self, state: GameState, owner_id: str) -> bool:
        for job_id in state.jobs.active_job_ids:
            job = state.jobs.jobs.get(job_id)
            if not job:
                continue
            if job.owner_id != owner_id:
                continue
            if job.status in {JobStatus.QUEUED, JobStatus.RUNNING}:
                return True
        return False

    def _drone_has_active_job(self, state: GameState, drone_id: str, job_type: JobType) -> bool:
        for job_id in state.jobs.active_job_ids:
            job = state.jobs.jobs.get(job_id)
            if not job:
                continue
            if job.owner_id != drone_id:
                continue
            if job.job_type != job_type:
                continue
            if job.status in {JobStatus.QUEUED, JobStatus.RUNNING}:
                return True
        return False

    def _enqueue_drone_recall_job(
        self,
        state: GameState,
        drone: DroneState,
        *,
        reason: str,
        emergency: bool = False,
    ) -> Event:
        """Queues one return job at the front of the drone's queue.

        Shared by automatic return and emergency recall so both keep the same
        ETA, bay snapshot, two-phase job ids and recall completion path.
        """
        bay_state = self._drone_bay_state(state)
        eta = self._drone_return_eta(state, drone)
        params = {
            "drone_id": drone.drone_id,
            "bay_state_at_start": bay_state.value if bay_state else "",
        }
        if emergency:
            params["emergency_recall"] = True
        job_key, job_id = allocate_job_ids(state.jobs)
        job = Job(
            job_id=job_id,
            job_type=JobType.RECALL_DRONE,
            status=JobStatus.QUEUED,
            eta_s=eta,
            owner_id=drone.drone_id,
            target=TargetRef(kind="drone", id=drone.drone_id),
            params=params,
            internal_id=job_key,
        )
        state.jobs.jobs[job_key] = job
        state.jobs.active_job_ids.insert(0, job_key)
        data = {
            "job_id": job_id,
            "job_key": job_key,
            "job_type": JobType.RECALL_DRONE.value,
            "eta_s": eta,
            "target": {"kind": "drone", "id": drone.drone_id},
            "owner_id": drone.drone_id,
            "message_key": "job_queued",
            "reason": reason,
        }
        if emergency:
            data["emergency_recall"] = True
        return self._make_event(
            state,
            EventType.JOB_QUEUED,
            Severity.INFO,
            SourceRef(kind="drone", id=drone.drone_id),
            f"Job queued: recall_drone -> drone:{drone.drone_id} (ETA {int(eta)}s)",
            data=data,
        )

    def _enqueue_drone_autorecall(self, state: GameState, drone) -> list[Event]:
        if drone.status != DroneStatus.DEPLOYED:
            return []
        pre_events: list[Event] = []
        for key in list(state.jobs.active_job_ids):
            pending = state.jobs.jobs.get(key)
            if (pending and pending.owner_id == drone.drone_id and pending.job_type != JobType.RECALL_DRONE
                    and (pending.status == JobStatus.QUEUED or pending.params.get("awaiting_auto_move_confirmation"))):
                pre_events.extend(self._cancel_drone_task_for_return(state, pending))
        reason = None
        if not self._drone_has_min_integrity(state, drone, Balance.DRONE_RECALL_MIN_INTEGRITY):
            reason = "drone_autorecall_integrity"
        elif not self._drone_has_min_battery(state, drone, Balance.DRONE_MIN_BATTERY_FOR_RECALL):
            reason = "drone_autorecall_battery"
        elif drone.location.kind == "world_node" and state.ship.docked_node_id != drone.location.id:
            reason = "drone_autorecall_not_docked"
        if reason:
            if drone.autorecall_block_reason != reason:
                drone.autorecall_block_reason = reason
                pre_events.append(self._make_event(
                    state, EventType.BOOT_BLOCKED, Severity.WARN, SourceRef(kind="drone", id=drone.drone_id),
                    "Automatic drone return blocked",
                    data={"message_key": "boot_blocked", "reason": reason, "drone_id": drone.drone_id,
                          "required_battery_percent": Balance.DRONE_MIN_BATTERY_FOR_RECALL * 100,
                          "required_integrity_percent": Balance.DRONE_RECALL_MIN_INTEGRITY * 100}))
            return pre_events
        drone.autorecall_block_reason = None
        if self._drone_has_active_job(state, drone.drone_id, JobType.RECALL_DRONE):
            return pre_events
        support_warning = self._emit_drone_bay_support_warning(state, DroneRecall(drone_id=drone.drone_id))
        if support_warning:
            pre_events.append(support_warning)
        return pre_events + [
            self._enqueue_drone_recall_job(state, drone, reason="drone_autorecall")
        ]

    def _apply_recall_all(self, state: GameState, *, emergency: bool = False) -> list[Event]:
        deployed_ids = [
            drone.drone_id
            for drone in state.ship.drones.values()
            if drone.status == DroneStatus.DEPLOYED
        ]
        if not deployed_ids:
            event = self._make_event(
                state,
                EventType.BOOT_BLOCKED,
                Severity.WARN,
                SourceRef(kind="ship", id=state.ship.ship_id),
                "Recall blocked: no deployed drones",
                data={"message_key": "boot_blocked", "reason": "no_deployed_drones"},
            )
            self._record_event(state.events, event)
            return [event]

        events: list[Event] = []
        for drone_id in deployed_ids:
            if emergency:
                events.extend(
                    self._apply_emergency_recall_single(
                        state, DroneRecall(drone_id=drone_id, emergency=True), drone_id
                    )
                )
            else:
                events.extend(self._apply_recall_single(state, DroneRecall(drone_id=drone_id), drone_id))
        return events

    def _drone_recall_block_event(
        self,
        state: GameState,
        drone: DroneState,
        *,
        label: str = "Recall",
    ) -> Event | None:
        if drone.status != DroneStatus.DEPLOYED:
            return self._make_event(
                state,
                EventType.BOOT_BLOCKED,
                Severity.WARN,
                SourceRef(kind="drone", id=drone.drone_id),
                f"{label} blocked: {drone.drone_id} not deployed",
                data={"message_key": "boot_blocked", "reason": "drone_not_deployed", "drone_id": drone.drone_id},
            )
        if not self._drone_has_min_integrity(state, drone, Balance.DRONE_RECALL_MIN_INTEGRITY):
            return self._make_event(
                state,
                EventType.BOOT_BLOCKED,
                Severity.WARN,
                SourceRef(kind="drone", id=drone.drone_id),
                f"{label} blocked: {drone.drone_id} integrity too low",
                data={
                    "message_key": "boot_blocked",
                    "reason": "drone_too_damaged",
                    "drone_id": drone.drone_id,
                    "integrity": drone.integrity,
                },
            )
        if not self._drone_has_min_battery(state, drone, Balance.DRONE_MIN_BATTERY_FOR_RECALL):
            return self._make_event(
                state,
                EventType.BOOT_BLOCKED,
                Severity.WARN,
                SourceRef(kind="drone", id=drone.drone_id),
                f"{label} blocked: {drone.drone_id} battery too low",
                data={
                    "message_key": "boot_blocked",
                    "reason": "drone_low_battery",
                    "drone_id": drone.drone_id,
                    "battery": drone.battery,
                    "threshold": Balance.DRONE_MIN_BATTERY_FOR_RECALL,
                },
            )
        if drone.location.kind == "world_node" and state.ship.docked_node_id != drone.location.id:
            return self._make_event(
                state,
                EventType.BOOT_BLOCKED,
                Severity.WARN,
                SourceRef(kind="drone", id=drone.drone_id),
                f"{label} blocked: ship not docked at {drone.location.id}",
                data={"message_key": "boot_blocked", "reason": "recall_not_docked", "node_id": drone.location.id},
            )
        return None

    def _apply_emergency_recall_single(self, state: GameState, action: DroneRecall, drone_id: str) -> list[Event]:
        drone = state.ship.drones.get(drone_id)
        if not drone:
            event = self._make_event(
                state,
                EventType.BOOT_BLOCKED,
                Severity.WARN,
                SourceRef(kind="drone", id=drone_id),
                f"Emergency recall blocked: drone {drone_id} not found",
                data={"message_key": "boot_blocked", "reason": "drone_missing", "drone_id": drone_id},
            )
            self._record_event(state.events, event)
            return [event]
        blocked = self._drone_recall_block_event(state, drone, label="Emergency recall")
        if blocked is not None:
            self._record_event(state.events, blocked)
            return [blocked]

        events: list[Event] = []
        # Validate the return before cancelling anything: a blocked recall must
        # not strand a deployed drone with its work destroyed.
        for key in list(state.jobs.active_job_ids):
            job = state.jobs.jobs.get(key)
            if not job or job.owner_id != drone_id:
                continue
            if job.status in {JobStatus.COMPLETED, JobStatus.CANCELLED, JobStatus.FAILED}:
                continue
            if job.job_type == JobType.RECALL_DRONE:
                continue
            refunded = self._refund_reserved_repair_scrap(state, job)
            job.params.pop("awaiting_auto_move_confirmation", None)
            job.params.pop("defer_auto_move_confirmation", None)
            job = self._finalize_job(state.jobs, job, JobStatus.CANCELLED)
            event = self._make_job_outcome_event(
                state,
                job,
                EventType.JOB_FAILED,
                Severity.INFO,
                SourceRef(kind="drone", id=drone_id),
                f"Job cancelled for emergency recall: {job.job_id}",
                data={
                    "message_key": "job_cancelled_emergency_recall",
                    "drone_id": drone_id,
                    "job_type": job.job_type.value,
                    "scrap_refunded": refunded,
                    "reason": "emergency_recall",
                },
            )
            self._record_event(state.events, event)
            events.append(event)

        if self._drone_has_active_job(state, drone_id, JobType.RECALL_DRONE):
            return events

        support_warning = self._emit_drone_bay_support_warning(state, action)
        if support_warning:
            self._record_event(state.events, support_warning)
            events.append(support_warning)
        queued_event = self._enqueue_drone_recall_job(
            state,
            drone,
            reason="drone_emergency_recall",
            emergency=True,
        )
        self._record_event(state.events, queued_event)
        events.append(queued_event)
        return events

    def _apply_recall_single(self, state: GameState, action: DroneRecall, drone_id: str) -> list[Event]:
        drone = state.ship.drones.get(drone_id)
        if not drone:
            event = self._make_event(
                state,
                EventType.BOOT_BLOCKED,
                Severity.WARN,
                SourceRef(kind="drone", id=drone_id),
                f"Recall blocked: drone {drone_id} not found",
                data={"message_key": "boot_blocked", "reason": "drone_missing", "drone_id": drone_id},
            )
            self._record_event(state.events, event)
            return [event]
        blocked = self._drone_recall_block_event(state, drone)
        if blocked is not None:
            self._record_event(state.events, blocked)
            return [blocked]
        pre_events: list[Event] = []
        support_warning = self._emit_drone_bay_support_warning(state, action)
        if support_warning:
            self._record_event(state.events, support_warning)
            pre_events.append(support_warning)
        bay_state = self._drone_bay_state(state)
        profile = self._drone_profile(state, drone)
        eta = Balance.RECALL_TIME_S * self._drone_bay_eta_mult(state) * profile.move_time_mult_effective
        return pre_events + self._enqueue_job(
            state,
            JobType.RECALL_DRONE,
            TargetRef(kind="drone", id=drone.drone_id),
            owner_id=drone.drone_id,
            eta_s=eta,
            params={"drone_id": drone.drone_id, "bay_state_at_start": bay_state.value if bay_state else ""},
        )

    def _update_alerts(self, state: GameState, p_load: float, p_gen: float, power_quality: float) -> list[Event]:
        events: list[Event] = []
        active_keys: set[str] = set()

        if p_load > p_gen:
            events.extend(
                self._ensure_alert(
                    state,
                    EventType.POWER_NET_DEFICIT,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    "Power deficit detected",
                    data={"message_key": "power_net_deficit"},
                )
            )
            active_keys.add(EventType.POWER_NET_DEFICIT.value)

        power_core = state.ship.systems.get("power_core")
        if power_core and power_core.state in (SystemState.DAMAGED, SystemState.CRITICAL):
            events.extend(
                self._ensure_alert(
                    state,
                    EventType.POWER_CORE_DEGRADED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=power_core.system_id),
                    "Power core degraded",
                    data={"message_key": "power_core_degraded"},
                )
            )
            active_keys.add(EventType.POWER_CORE_DEGRADED.value)

        distribution = state.ship.systems.get("energy_distribution")
        if (
            distribution
            and distribution.state in (SystemState.DAMAGED, SystemState.CRITICAL)
            and state.clock.t >= Balance.BUS_INSTABILITY_AFTER_S
        ):
            events.extend(
                self._ensure_alert(
                    state,
                    EventType.POWER_BUS_INSTABILITY,
                    Severity.CRITICAL,
                    SourceRef(kind="ship_system", id=distribution.system_id),
                    "Power bus instability due to damaged distribution",
                    data={"message_key": "power_bus_instability"},
                )
            )
            active_keys.add(EventType.POWER_BUS_INSTABILITY.value)

        if power_quality < Balance.LOW_POWER_QUALITY_THRESHOLD:
            severity = Severity.CRITICAL if power_quality < Balance.POWER_QUALITY_COLLAPSE_THRESHOLD else Severity.WARN
            message = "Power quality critical" if severity == Severity.CRITICAL else "Low power quality"
            existing = state.events.alerts.get(EventType.LOW_POWER_QUALITY.value)
            if not existing or not existing.is_active:
                events.extend(
                    self._ensure_alert(
                        state,
                        EventType.LOW_POWER_QUALITY,
                        severity,
                        SourceRef(kind="ship", id=state.ship.ship_id),
                        message,
                        data={"power_quality": power_quality, "message_key": "low_power_quality"},
                    )
                )
            active_keys.add(EventType.LOW_POWER_QUALITY.value)

        soc = self._soc(state)
        if soc <= 0.0 and p_load <= p_gen:
            events.extend(
                self._ensure_alert(
                    state,
                    EventType.BATTERY_RESERVE_EXHAUSTED,
                    Severity.INFO,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    "Battery reserve exhausted",
                    data={"message_key": "battery_reserve_exhausted"},
                )
            )
            active_keys.add(EventType.BATTERY_RESERVE_EXHAUSTED.value)

        if soc < 0.10:
            events.extend(
                self._ensure_alert(
                    state,
                    EventType.LOW_SOC_WARNING,
                    Severity.WARN,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Battery critical: SoC={soc:.2f}. Heavy action may be unsafe.",
                    data={"soc": soc, "message_key": "low_soc_warning"},
                )
            )
            active_keys.add(EventType.LOW_SOC_WARNING.value)
        elif soc < 0.25 and p_load > p_gen:
            events.extend(
                self._ensure_alert(
                    state,
                    EventType.LOW_SOC_NOTICE,
                    Severity.INFO,
                    SourceRef(kind="ship", id=state.ship.ship_id),
                    f"Battery low: SoC={soc:.2f}. Consider reducing load.",
                    data={"soc": soc, "message_key": "low_soc_notice"},
                )
            )
            active_keys.add(EventType.LOW_SOC_NOTICE.value)

        if not state.os.god_active and distribution and distribution.state == SystemState.OFFLINE:
            events.extend(
                self._ensure_alert(
                    state,
                    EventType.DRONE_BAY_CHARGING_UNAVAILABLE,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="drone_bay"),
                    "Warning: drone bay charging unavailable while energy_distribution remains offline",
                    data={"message_key": "drone_bay_charging_unavailable"},
                )
            )
            active_keys.add(EventType.DRONE_BAY_CHARGING_UNAVAILABLE.value)

        maintenance_block_data = self._drone_bay_maintenance_block_data(state)
        if maintenance_block_data:
            events.extend(
                self._ensure_alert(
                    state,
                    EventType.DRONE_BAY_MAINTENANCE_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="drone_bay"),
                    "Drone bay maintenance blocked: docked drones cannot recover battery or integrity",
                    data=maintenance_block_data,
                )
            )
            active_keys.add(EventType.DRONE_BAY_MAINTENANCE_BLOCKED.value)

        for alert in state.events.alerts.values():
            if alert.alert_key not in active_keys:
                alert.is_active = False

        return events

    def _ensure_alert(
        self,
        state: GameState,
        event_type: EventType,
        severity: Severity,
        source: SourceRef,
        message: str,
        data: dict | None = None,
    ) -> list[Event]:
        events: list[Event] = []
        key = event_type.value
        alert = state.events.alerts.get(key)
        if alert and alert.is_active:
            alert.last_seen_t = int(state.clock.t)
            if severity == Severity.CRITICAL:
                alert.severity = Severity.CRITICAL
            if data:
                alert.data.update(data)
            return events

        event = self._make_event(state, event_type, severity, source, message, data=data)
        events.append(event)

        state.events.alerts[key] = AlertState(
            alert_key=key,
            severity=severity,
            first_seen_t=int(state.clock.t),
            last_seen_t=int(state.clock.t),
            data=data or {},
            is_active=True,
        )
        return events

    def _update_alert_timers(self, events: EventManagerState, dt: float) -> None:
        if not math.isfinite(dt) or dt < 0:
            raise ValueError("alert interval must be finite and nonnegative")
        if dt == 0:
            return
        for alert in events.alerts.values():
            if alert.is_active and not alert.acknowledged:
                alert.unacked_s = math.fsum((alert.unacked_s, dt))

    def _record_event(self, events: EventManagerState, event: Event) -> None:
        events.recent.append(event)
        if len(events.recent) > self._MAX_RECENT_EVENTS:
            events.recent.pop(0)

    def _make_event(
        self,
        state: GameState,
        event_type: EventType,
        severity: Severity,
        source: SourceRef,
        message: str,
        data: dict | None = None,
    ) -> Event:
        seq = state.events.next_event_seq
        state.events.next_event_seq += 1
        return Event(
            event_id=f"E{seq:05d}",
            t=int(state.clock.t),
            type=event_type,
            severity=severity,
            source=source,
            message=message,
            data=data or {},
        )

    def _resolve_job_key(self, jobs_state: JobManagerState, job_ref: str) -> str | None:
        return find_job_key(jobs_state, job_ref)

    def _finalize_job(self, jobs_state: JobManagerState, job: Job, status: JobStatus) -> Job:
        job_key = str(job.internal_id or job.job_id)
        finalized = finalize_job(jobs_state, job_key, status)
        return finalized or job

    def _make_job_outcome_event(
        self,
        state: GameState,
        job: Job,
        event_type: EventType,
        severity: Severity,
        source: SourceRef,
        message: str,
        data: dict | None = None,
    ) -> Event:
        if event_type == EventType.JOB_COMPLETED:
            status = JobStatus.COMPLETED
        elif job.status == JobStatus.CANCELLED:
            status = JobStatus.CANCELLED
        else:
            status = JobStatus.FAILED
        job_key = str(job.internal_id or job.job_id)
        if job.status != status or job.terminal_seq is None or job_key in state.jobs.active_job_ids:
            job = self._finalize_job(state.jobs, job, status)
        payload = {"job_id": job.job_id, "job_key": job.internal_id or job.job_id}
        if data:
            payload.update(data)
        return self._make_event(state, event_type, severity, source, message, data=payload)

    def _enqueue_job(
        self,
        state: GameState,
        job_type: JobType,
        target: TargetRef,
        owner_id: str | None,
        eta_s: float,
        params: dict,
        risk: RiskProfile | None = None,
        power_draw_kw: float = 0.0,
    ) -> list[Event]:
        candidate = Job("", job_type, JobStatus.QUEUED, eta_s, owner_id=owner_id, target=target, params=params)
        required = self._drone_task_reserve_requirement(state, candidate, include_pending=True)
        if required is not None:
            self._refund_reserved_repair_scrap(state, candidate)
            events = [self._drone_reserve_block_event(state, owner_id, required)]
            events.extend(self._enqueue_drone_autorecall(state, state.ship.drones[owner_id]))
            for event in events:
                self._record_event(state.events, event)
            return events
        job_key, job_id = allocate_job_ids(state.jobs)
        job = Job(
            job_id=job_id,
            job_type=job_type,
            status=JobStatus.QUEUED,
            eta_s=eta_s,
            owner_id=owner_id,
            target=target,
            params=params,
            power_draw_kw=power_draw_kw,
            internal_id=job_key,
        )
        if risk is not None:
            job.risk = risk
        state.jobs.jobs[job_key] = job
        state.jobs.active_job_ids.append(job_key)
        source = self._job_source(state, target, owner_id, params)
        data = {
            "job_id": job_id,
            "job_key": job_key,
            "job_type": job_type.value,
            "eta_s": eta_s,
            "target": {"kind": target.kind, "id": target.id},
            "owner_id": owner_id,
            "message_key": "job_queued",
        }
        if params.get("emergency"):
            data["emergency"] = True
        message = f"Job queued: {job_type.value} -> {target.kind}:{target.id} (ETA {int(eta_s)}s)"
        if job_type == JobType.SALVAGE_SCRAP:
            requested = params.get("requested")
            available = params.get("available")
            effective = params.get("effective")
            if requested is not None:
                data["requested"] = requested
            if available is not None:
                data["available"] = available
            if effective is not None:
                data["effective"] = effective
            message = (
                f"Job queued: salvage_scrap requested={requested} available={available} "
                f"will_recover={effective} (ETA {int(eta_s)}s)"
            )
        event = self._make_event(
            state,
            EventType.JOB_QUEUED,
            Severity.INFO,
            source,
            message,
            data=data,
        )
        self._record_event(state.events, event)
        return [event]

    def _resolve_drone_move_target_ref(
        self,
        state: GameState,
        drone: DroneState,
        requested_target_id: str,
    ) -> tuple[TargetRef | None, Event | None]:
        target_id = requested_target_id
        if requested_target_id == state.ship.ship_id:
            target_id = self._drone_bay_sector_id(state)
        elif requested_target_id not in state.world.space.nodes:
            target_id = canonical_ship_sector_id(requested_target_id)

        if target_id in state.ship.sectors:
            if drone.location.kind == "world_node":
                if state.ship.docked_node_id != drone.location.id:
                    event = self._make_event(
                        state,
                        EventType.BOOT_BLOCKED,
                        Severity.WARN,
                        SourceRef(kind="drone", id=drone.drone_id),
                        f"Drone move blocked: ship not docked at {drone.location.id}",
                        data={"message_key": "boot_blocked", "reason": "not_docked", "node_id": drone.location.id},
                    )
                    return None, event
            elif drone.location.kind != "ship_sector":
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="drone", id=drone.drone_id),
                    f"Drone move blocked: {drone.drone_id} not on ship",
                    data={"message_key": "boot_blocked", "reason": "not_on_ship", "drone_id": drone.drone_id},
                )
                return None, event
            return TargetRef(kind="ship_sector", id=target_id), None

        if requested_target_id in state.world.space.nodes:
            target_id = requested_target_id
            if state.ship.docked_node_id != target_id:
                event = self._make_event(
                    state,
                    EventType.BOOT_BLOCKED,
                    Severity.WARN,
                    SourceRef(kind="world", id=target_id),
                    f"Drone move blocked: ship not docked at {target_id}",
                    data={"message_key": "boot_blocked", "reason": "not_docked", "node_id": target_id},
                )
                return None, event
            return TargetRef(kind="world_node", id=target_id), None

        event = self._make_event(
            state,
            EventType.BOOT_BLOCKED,
            Severity.WARN,
            SourceRef(kind="drone", id=drone.drone_id),
            f"Drone move blocked: target {target_id} not found",
            data={"message_key": "boot_blocked", "reason": "target_missing", "target_id": target_id},
        )
        return None, event

    def _enqueue_drone_move_job(self, state: GameState, drone: DroneState, target: TargetRef) -> list[Event]:
        profile = self._drone_profile(state, drone)
        return self._enqueue_job(
            state,
            JobType.MOVE_DRONE,
            target,
            owner_id=drone.drone_id,
            eta_s=Balance.DEPLOY_TIME_S * profile.move_time_mult_effective,
            params={"drone_id": drone.drone_id},
        )

    def _has_active_drone_move_to_target(self, state: GameState, drone_id: str, target: TargetRef) -> bool:
        for active_job_id in list(state.jobs.active_job_ids):
            active_job = state.jobs.jobs.get(active_job_id)
            if not active_job:
                continue
            if active_job.job_type != JobType.MOVE_DRONE:
                continue
            if active_job.status not in {JobStatus.QUEUED, JobStatus.RUNNING}:
                continue
            if active_job.owner_id != drone_id:
                continue
            if not active_job.target:
                continue
            if active_job.target.kind == target.kind and active_job.target.id == target.id:
                return True
        return False

    def _job_source(
        self,
        state: GameState,
        target: TargetRef,
        owner_id: str | None,
        params: dict,
    ) -> SourceRef:
        if owner_id and owner_id in state.ship.drones:
            return SourceRef(kind="drone", id=owner_id)
        if target.kind == "ship_system":
            return SourceRef(kind="ship_system", id=target.id)
        if target.kind == "service":
            system_id = params.get("system_id")
            if system_id:
                return SourceRef(kind="ship_system", id=system_id)
            return SourceRef(kind="ship", id=state.ship.ship_id)
        if target.kind == "world_node":
            return SourceRef(kind="world", id=target.id)
        return SourceRef(kind="ship", id=state.ship.ship_id)

    def _drone_world_node(self, drone) -> str | None:
        if drone.location.kind == "world_node":
            return drone.location.id
        return None

    def _drone_profile(self, state: GameState, drone: DroneState) -> DroneEffectiveProfile:
        modules = load_modules()
        return compute_drone_effective_profile(drone, modules)

    def _drone_battery_ratio(self, state: GameState, drone: DroneState) -> float:
        profile = self._drone_profile(state, drone)
        max_battery = max(0.000001, float(profile.battery_max_effective))
        return self._clamp(drone.battery / max_battery)

    def _drone_integrity_ratio(self, state: GameState, drone: DroneState) -> float:
        profile = self._drone_profile(state, drone)
        max_integrity = max(0.000001, float(profile.integrity_max_effective))
        return self._clamp(drone.integrity / max_integrity)

    def _drone_has_min_battery(self, state: GameState, drone: DroneState, threshold_ratio: float) -> bool:
        return self._drone_battery_ratio(state, drone) >= threshold_ratio

    def _drone_has_min_integrity(self, state: GameState, drone: DroneState, threshold_ratio: float) -> bool:
        return self._drone_integrity_ratio(state, drone) >= threshold_ratio

    def _drone_slots_used(self, drone: DroneState, modules: dict[str, dict]) -> int:
        used = 0
        for module_id in list(drone.installed_modules or []):
            info = modules.get(module_id, {})
            if str(info.get("scope", "ship")) != "drone":
                continue
            used += int(info.get("slot_cost", 1) or 1)
        return used

    def _next_fleet_drone_id(self, state: GameState) -> str:
        max_idx = 0
        for drone_id in state.ship.drones.keys():
            if not drone_id.startswith("D"):
                continue
            suffix = drone_id[1:]
            if not suffix.isdigit():
                continue
            max_idx = max(max_idx, int(suffix))
        candidate = max_idx + 1
        while f"D{candidate}" in state.ship.drones:
            candidate += 1
        return f"D{candidate}"

    def _roll_salvaged_drone_stats(self, state: GameState) -> tuple[float, float, float]:
        rng = self._rng(state)
        integrity_min = self._clamp(Balance.SALVAGED_DRONE_INTEGRITY_MIN)
        integrity_max = self._clamp(Balance.SALVAGED_DRONE_INTEGRITY_MAX)
        if integrity_max < integrity_min:
            integrity_max = integrity_min
        battery_min = self._clamp(Balance.SALVAGED_DRONE_BATTERY_MIN)
        battery_max = self._clamp(Balance.SALVAGED_DRONE_BATTERY_MAX)
        if battery_max < battery_min:
            battery_max = battery_min
        dose_min = max(0.0, float(Balance.SALVAGED_DRONE_DOSE_MIN))
        dose_max = max(0.0, float(Balance.SALVAGED_DRONE_DOSE_MAX))
        if dose_max < dose_min:
            dose_max = dose_min
        integrity = rng.uniform(integrity_min, integrity_max)
        battery = rng.uniform(battery_min, battery_max)
        dose = rng.uniform(dose_min, dose_max)
        return integrity, battery, dose

    def _roll_salvaged_drone_modules(self, state: GameState, node_id: str, drone_id: str) -> list[str]:
        modules = load_modules()
        drone_module_ids = [
            mid for mid, info in modules.items() if str(info.get("scope", "ship")) == "drone"
        ]
        if not drone_module_ids:
            return []
        seed = self._hash64(state.meta.rng_seed, f"salvaged_drone_modules:{node_id}:{drone_id}")
        rng = random.Random(seed)

        roll = rng.random()
        if roll < 0.45:
            return []
        install_count = 1 if roll < 0.90 else 2

        single_presets = [
            "field_service_rig",
            "utility_cargo_frame",
            "rapid_maneuver_module",
            "high_density_cell",
            "reinforced_frame",
        ]
        dual_presets = [
            ("field_service_rig", "reinforced_frame"),     # repair-biased
            ("field_service_rig", "high_density_cell"),    # repair endurance
            ("utility_cargo_frame", "high_density_cell"),  # cargo-biased
            ("utility_cargo_frame", "reinforced_frame"),   # cargo survivability
            ("rapid_maneuver_module", "high_density_cell"),  # mobility-biased
            ("rapid_maneuver_module", "utility_cargo_frame"),
        ]

        if install_count == 1:
            candidates = [mid for mid in single_presets if mid in drone_module_ids] or drone_module_ids
            return [rng.choice(candidates)]

        preset = rng.choice(dual_presets)
        selected = [mid for mid in preset if mid in drone_module_ids]
        if len(selected) < 2:
            selected = rng.sample(drone_module_ids, k=min(2, len(drone_module_ids)))
        return selected[:2]

    def _find_system_by_service(
        self, systems: Iterable[ShipSystem], service_name: str
    ) -> ShipSystem | None:
        for system in systems:
            if system.service and system.service.service_name == service_name:
                return system
        return None

    def _available_services(self, state: GameState) -> list[str]:
        services = []
        for system in state.ship.systems.values():
            if system.service and system.service.is_installed:
                services.append(system.service.service_name)
        services.sort()
        return services

    def _ship_module_effect_totals(
        self,
        module_ids: list[str],
        modules_catalog: dict[str, dict],
    ) -> tuple[float, float, float]:
        quality_offset = 0.0
        p_gen_bonus_kw = 0.0
        e_batt_bonus_kwh = 0.0
        for module_id in module_ids:
            info = modules_catalog.get(module_id, {})
            if str(info.get("scope", "ship")) != "ship":
                continue
            effects = info.get("effects", {}) or {}
            quality_offset += float(effects.get("power_quality_offset", 0.0) or 0.0)
            p_gen_bonus_kw += float(effects.get("p_gen_bonus_kw", 0.0) or 0.0)
            e_batt_bonus_kwh += float(effects.get("e_batt_bonus_kwh", 0.0) or 0.0)
        return quality_offset, p_gen_bonus_kw, e_batt_bonus_kwh

    def _recompute_ship_module_effects(
        self,
        state: GameState,
        previous_installed_modules: list[str] | None = None,
    ) -> None:
        modules = load_modules()
        old_ids = list(previous_installed_modules) if previous_installed_modules is not None else list(state.ship.installed_modules or [])
        new_ids = list(state.ship.installed_modules or [])
        _, _, old_batt_bonus = self._ship_module_effect_totals(old_ids, modules)
        quality_offset, p_gen_bonus_kw, new_batt_bonus = self._ship_module_effect_totals(new_ids, modules)

        base_e_batt = float(state.ship.power.e_batt_max_kwh) - old_batt_bonus
        base_e_batt = max(0.000001, base_e_batt)
        state.ship.power.quality_offset = quality_offset
        state.ship.power.p_gen_bonus_kw = p_gen_bonus_kw
        state.ship.power.e_batt_max_kwh = max(0.000001, base_e_batt + new_batt_bonus)
        state.ship.power.e_batt_kwh = min(state.ship.power.e_batt_kwh, state.ship.power.e_batt_max_kwh)

    def _has_unlock(self, state: GameState, command_key: str) -> bool:
        modules = load_modules()
        for mod_id in state.ship.installed_modules:
            mod = modules.get(mod_id, {})
            effects = mod.get("effects", {})
            unlocks = effects.get("unlock_commands", [])
            if command_key in unlocks:
                return True
        return False

    def _suggest_service(self, service_name: str, candidates: list[str]) -> str | None:
        if not candidates:
            return None
        matches = difflib.get_close_matches(service_name, candidates, n=1, cutoff=0.6)
        return matches[0] if matches else None

    def _system_dependencies_for_gating(self, system: ShipSystem) -> list[Dependency]:
        deps = list(system.dependencies or [])
        if system.system_id != "drone_bay":
            return deps
        # Backward-compat with old saves/configs: drone_bay no longer depends on distribution nominal.
        filtered: list[Dependency] = []
        for dep in deps:
            if dep.dep_type == "system_state_at_least" and dep.target_id == "energy_distribution":
                continue
            filtered.append(dep)
        return filtered

    def _drone_bay_state(self, state: GameState) -> SystemState:
        drone_bay = state.ship.systems.get("drone_bay")
        if not drone_bay:
            return SystemState.OFFLINE
        if drone_bay.forced_offline or drone_bay.state == SystemState.OFFLINE:
            return SystemState.OFFLINE
        return drone_bay.state

    def _drone_bay_sector_id(self, state: GameState) -> str:
        return drone_bay_sector_id_for_ship(state.ship)

    def _drone_bay_charge_rate_mult(self, state: GameState) -> float:
        bay_state = self._drone_bay_state(state)
        if bay_state == SystemState.LIMITED:
            return Balance.DRONE_BAY_LIMITED_CHARGE_RATE_MULT
        if bay_state in {SystemState.DAMAGED, SystemState.CRITICAL}:
            return Balance.DRONE_BAY_DAMAGED_CHARGE_RATE_MULT
        if bay_state == SystemState.OFFLINE:
            return 0.0
        return 1.0

    def _drone_bay_eta_mult(self, state: GameState) -> float:
        bay_state = self._drone_bay_state(state)
        if bay_state == SystemState.LIMITED:
            return Balance.DRONE_BAY_LIMITED_ETA_MULT
        if bay_state in {SystemState.DAMAGED, SystemState.CRITICAL}:
            return Balance.DRONE_BAY_DAMAGED_ETA_MULT
        return 1.0

    def _drone_bay_repair_profile(self, state: GameState) -> tuple[float, float, float, float]:
        bay_state = self._drone_bay_state(state)
        if bay_state == SystemState.OFFLINE:
            return (0.0, 0.0, 0.0, 0.0)
        if bay_state == SystemState.LIMITED:
            return (Balance.DRONE_BAY_LIMITED_REPAIR_RATE_MULT, 1.0, 0.0, 0.0)
        if bay_state == SystemState.DAMAGED:
            return (
                Balance.DRONE_BAY_DAMAGED_REPAIR_RATE_MULT,
                Balance.DRONE_BAY_DAMAGED_REPAIR_SCRAP_MULT,
                0.0,
                0.0,
            )
        if bay_state == SystemState.CRITICAL:
            return (
                Balance.DRONE_BAY_CRITICAL_REPAIR_RATE_MULT,
                Balance.DRONE_BAY_CRITICAL_REPAIR_SCRAP_MULT,
                Balance.DRONE_BAY_CRITICAL_REPAIR_FAIL_P,
                Balance.DRONE_BAY_CRITICAL_REPAIR_FAIL_HIT,
            )
        return (1.0, 1.0, 0.0, 0.0)

    def _drone_bay_support_snapshot(self, state: GameState) -> dict[str, float | bool | int | SystemState]:
        bay_state = self._drone_bay_state(state)
        distribution = state.ship.systems.get("energy_distribution")
        distribution_offline = bool(not state.os.god_active and distribution and distribution.state == SystemState.OFFLINE)
        net_kw = (self._compute_p_gen(state) - self._compute_load_kw(state) if state.os.god_active
                  else state.ship.power.p_gen_kw - state.ship.power.p_load_kw)
        soc = (
            state.ship.power.e_batt_kwh / state.ship.power.e_batt_max_kwh
            if state.ship.power.e_batt_max_kwh > 0.0
            else 0.0
        )
        bay_mult = self._drone_bay_charge_rate_mult(state)
        charging = decide_drone_charging(state, self._compute_p_gen(state), self._compute_load_kw(state))
        charge_rate = charging.allocations[0].rate_per_s if charging.allocations else 0.0
        decon_rate = 0.0
        repair_rate_mult = 0.0
        repair_scrap_mult = 0.0
        repair_fail_p = 0.0
        repair_fail_hit = 0.0

        if bay_state != SystemState.OFFLINE and not distribution_offline:
            decon_rate = Balance.DRONE_DECON_RAD_PER_S * bay_mult
            repair_rate_mult, repair_scrap_mult, repair_fail_p, repair_fail_hit = self._drone_bay_repair_profile(state)

        repair_scrap_cost = max(1, int(round(repair_scrap_mult))) if repair_rate_mult > 0.0 else 0
        return {
            "bay_state": bay_state,
            "distribution_offline": distribution_offline,
            "net_kw": net_kw,
            "soc": soc,
            "bay_mult": bay_mult,
            "charge_rate": charge_rate,
            "decon_rate": decon_rate,
            "repair_rate_mult": repair_rate_mult,
            "repair_scrap_cost": repair_scrap_cost,
            "repair_fail_p": repair_fail_p,
            "repair_fail_hit": repair_fail_hit,
        }

    def _drone_bay_maintenance_block_data(self, state: GameState) -> dict[str, object] | None:
        support = self._drone_bay_support_snapshot(state)
        docked_in_bay = [
            drone
            for drone in state.ship.drones.values()
            if drone.status == DroneStatus.DOCKED
            and drone.location.kind == "ship_sector"
            and canonical_ship_sector_id(drone.location.id) == self._drone_bay_sector_id(state)
        ]
        needs_charge_count = 0
        needs_repair_count = 0
        for drone in docked_in_bay:
            profile = self._drone_profile(state, drone)
            if drone.battery < profile.battery_max_effective:
                needs_charge_count += 1
            if drone.integrity < profile.integrity_max_effective:
                needs_repair_count += 1
        if needs_charge_count <= 0 and needs_repair_count <= 0:
            return None

        charge_possible = float(support["charge_rate"]) > 0.0
        repair_scrap_cost = int(support["repair_scrap_cost"])
        repair_possible = float(support["repair_rate_mult"]) > 0.0 and state.ship.cargo_scrap >= repair_scrap_cost
        charge_blocked = needs_charge_count > 0 and not charge_possible
        repair_blocked = needs_repair_count > 0 and not repair_possible
        if not charge_blocked and not repair_blocked:
            return None

        charge_block_reason = ""
        if charge_blocked:
            bay_state = support["bay_state"]
            if bay_state == SystemState.OFFLINE:
                charge_block_reason = "drone_bay_offline"
            elif bool(support["distribution_offline"]):
                charge_block_reason = "energy_distribution_offline"
            else:
                charge_block_reason = "insufficient_net_power"

        repair_block_reason = ""
        if repair_blocked:
            bay_state = support["bay_state"]
            if bay_state == SystemState.OFFLINE:
                repair_block_reason = "drone_bay_offline"
            elif bool(support["distribution_offline"]):
                repair_block_reason = "energy_distribution_offline"
            else:
                repair_block_reason = "insufficient_scrap"

        bay_state = support["bay_state"]
        return {
            "message_key": "drone_bay_maintenance_blocked",
            "docked_in_bay": len(docked_in_bay),
            "needs_charge_count": needs_charge_count,
            "needs_repair_count": needs_repair_count,
            "charge_possible": charge_possible,
            "repair_possible": repair_possible,
            "decon_possible": float(support["decon_rate"]) > 0.0,
            "charge_block_reason": charge_block_reason,
            "repair_block_reason": repair_block_reason,
            "bay_state": bay_state.value if isinstance(bay_state, SystemState) else str(bay_state),
            "distribution_offline": bool(support["distribution_offline"]),
            "net_kw": float(support["net_kw"]),
            "soc": float(support["soc"]),
            "scrap_available": int(state.ship.cargo_scrap),
            "scrap_required_per_tick": repair_scrap_cost,
            "charge_kw_nominal": Balance.DRONE_CHARGE_KW,
            "charge_reserve_soc": Balance.DRONE_CHARGE_RESERVE_SOC,
        }

    def _is_drone_bay_support_required(self, action: Action) -> bool:
        return isinstance(action, (DroneDeploy, DroneRecall, Install, DroneReboot))

    def _emit_drone_bay_support_warning(self, state: GameState, action: Action) -> Event | None:
        if not self._is_drone_bay_support_required(action):
            return None
        bay_state = self._drone_bay_state(state)
        if bay_state == SystemState.LIMITED:
            return self._make_event(
                state,
                EventType.ACTION_WARNING,
                Severity.WARN,
                SourceRef(kind="ship_system", id="drone_bay"),
                "Warning: drone bay degraded; operation will be slower",
                data={"message_key": "drone_bay_degraded_slow"},
            )
        if bay_state in {SystemState.DAMAGED, SystemState.CRITICAL}:
            return self._make_event(
                state,
                EventType.ACTION_WARNING,
                Severity.WARN,
                SourceRef(kind="ship_system", id="drone_bay"),
                "Warning: drone bay damaged; operation will be slower and may cause minor drone integrity loss",
                data={"message_key": "drone_bay_damaged_risk"},
            )
        return None

    def _apply_drone_bay_damaged_integrity_risk(
        self, state: GameState, job: Job, drone, operation: str
    ) -> list[Event]:
        bay_state = str(job.params.get("bay_state_at_start") or "").lower()
        if bay_state not in {SystemState.DAMAGED.value, SystemState.CRITICAL.value}:
            return []
        rng = self._rng(state)
        if rng.random() >= Balance.DRONE_BAY_DAMAGED_INTEGRITY_RISK_P:
            return []
        if state.os.god_active:
            return []
        old_integrity = drone.integrity
        drone.integrity = max(0.0, drone.integrity - Balance.DRONE_BAY_DAMAGED_INTEGRITY_HIT)
        return [
            self._make_event(
                state,
                EventType.DRONE_DAMAGED,
                Severity.WARN,
                SourceRef(kind="drone", id=drone.drone_id),
                f"Drone integrity impacted during bay {operation}: {drone.drone_id} ({old_integrity:.2f}->{drone.integrity:.2f})",
                data={
                    "message_key": "drone_bay_damaged_integrity_hit",
                    "drone_id": drone.drone_id,
                    "operation": operation,
                    "integrity_before": old_integrity,
                    "integrity_after": drone.integrity,
                },
            )
        ]

    def _dependencies_blocked(
        self, systems: dict[str, ShipSystem], dependencies: list[Dependency], *, unlimited_power: bool = False
    ) -> bool:
        for dep in dependencies:
            if dep.dep_type != "system_state_at_least":
                continue
            if unlimited_power and dep.target_id in {"energy_distribution", "power_core"}:
                continue
            target = systems.get(dep.target_id)
            if not target or target.forced_offline:
                return True
            required = self._state_rank(SystemState(dep.value))
            if self._state_rank(target.state) < required:
                return True
        return False

    def _first_unmet_dependency(
        self, systems: dict[str, ShipSystem], dependencies: list[Dependency], *, unlimited_power: bool = False
    ) -> tuple[str, str, str] | None:
        for dep in dependencies:
            if dep.dep_type != "system_state_at_least":
                continue
            if unlimited_power and dep.target_id in {"energy_distribution", "power_core"}:
                continue
            target = systems.get(dep.target_id)
            if not target:
                return (dep.target_id, str(dep.value), "missing")
            if target.forced_offline:
                return (dep.target_id, str(dep.value), SystemState.OFFLINE.value)
            required = SystemState(dep.value)
            if self._state_rank(target.state) < self._state_rank(required):
                return (dep.target_id, required.value, target.state.value)
        return None

    def _state_rank(self, state: SystemState) -> int:
        order = {
            SystemState.OFFLINE: 0,
            SystemState.CRITICAL: 1,
            SystemState.DAMAGED: 2,
            SystemState.LIMITED: 3,
            SystemState.NOMINAL: 4,
            SystemState.UPGRADED: 5,
        }
        return order[state]

    def _boot_owner_unavailable(self, system: ShipSystem) -> bool:
        if system.forced_offline or system.health <= Balance.SYSTEM_HEALTH_MIN_ON:
            return True
        if system.service and getattr(system.service, "requires_active_owner", False):
            return self._state_rank(system.state) < self._state_rank(SystemState.LIMITED)
        # Legacy sensord boot also activates its initially unforced OFFLINE owner.
        return False

    def _service_power_unavailable(self, state: GameState, system: ShipSystem) -> bool:
        return bool(state.os.terminal_lock or (
            not state.os.god_active and self._is_noncritical_system(system) and (
                is_critical_power_state(state)
                or state.ship.power.power_quality < Balance.POWER_QUALITY_CRITICAL_THRESHOLD
            )
        ))

    def _service_activation_notices(self, state: GameState, system_id: str) -> list[Event]:
        events = []
        for owner in state.ship.systems.values():
            if owner.system_id != system_id and not any(d.target_id == system_id for d in owner.dependencies):
                continue
            svc = owner.service
            if svc is None or svc.is_running:
                continue
            status = "stopped"
            if not svc.is_installed:
                status = "not_installed"
            elif (self._boot_owner_unavailable(owner)
                  or self._dependencies_blocked(state.ship.systems, owner.dependencies, unlimited_power=state.os.god_active)
                  or self._service_power_unavailable(state, owner)):
                status = "blocked"
            events.append(self._make_event(
                state, EventType.ACTION_WARNING, Severity.INFO,
                SourceRef(kind="ship_system", id=owner.system_id),
                f"Service {svc.service_name}: {status}",
                data={"message_key": "service_activation_notice", "service": svc.service_name,
                      "owner": owner.system_id, "service_status": status},
            ))
        return events

    def _compute_env_radiation_rad_per_s(self, state: GameState) -> float:
        fallback = max(0.0, float(state.ship.radiation_env_rad_per_s))
        nodes = state.world.space.nodes
        if state.ship.in_transit:
            from_node = nodes.get(state.ship.transit_from)
            to_node = nodes.get(state.ship.transit_to)
            if from_node and to_node:
                from_rad = max(0.0, float(from_node.radiation_rad_per_s))
                to_rad = max(0.0, float(to_node.radiation_rad_per_s))
                start_t = float(state.ship.transit_start_t)
                end_t = float(state.ship.arrival_t)
                if end_t > start_t:
                    progress = self._clamp((state.clock.t - start_t) / (end_t - start_t))
                else:
                    progress = 1.0
                return max(0.0, from_rad + (to_rad - from_rad) * progress)
            if from_node:
                return max(0.0, float(from_node.radiation_rad_per_s))
            if to_node:
                return max(0.0, float(to_node.radiation_rad_per_s))
            return fallback
        current_id = state.world.current_node_id or state.ship.current_node_id
        node = nodes.get(current_id) if current_id else None
        if node:
            return max(0.0, float(node.radiation_rad_per_s))
        return fallback

    def _compute_internal_radiation_rad_per_s(self, state: GameState, env_rad: float) -> float:
        return internal_radiation_rate(env_rad, state.ship.hull_integrity)

    def _apply_hull_degradation(
        self, state: GameState, dt_ship: float, env_rad: float,
        *, in_transit: bool | None = None,
    ) -> None:
        """Ordinary hull ageing in proper seconds, distinct from instantaneous damage."""
        moving = state.ship.in_transit if in_transit is None else in_transit
        amount = hull_decay_rate(env_rad, in_transit=moving,
                                 hibernating=state.ship.is_hibernating) * dt_ship
        self._damage_hull(state, amount)

    def _damage_hull(self, state: GameState, amount: float) -> None:
        if amount <= 0.0 or state.os.god_active:
            return
        state.ship.hull_integrity = self._clamp(state.ship.hull_integrity - amount)

    def _radiation_level(self, value: float, elevated: float, high: float, extreme: float) -> str:
        v = max(0.0, float(value))
        if v >= extreme:
            return "extreme"
        if v >= high:
            return "high"
        if v >= elevated:
            return "elevated"
        return "low"

    def _env_radiation_level(self, env_rad: float) -> str:
        return self._radiation_level(
            env_rad,
            Balance.RAD_LEVEL_ENV_ELEVATED,
            Balance.RAD_LEVEL_ENV_HIGH,
            Balance.RAD_LEVEL_ENV_EXTREME,
        )

    def _internal_radiation_level(self, internal_rad: float) -> str:
        return self._radiation_level(
            internal_rad,
            Balance.RAD_LEVEL_INTERNAL_ELEVATED,
            Balance.RAD_LEVEL_INTERNAL_HIGH,
            Balance.RAD_LEVEL_INTERNAL_EXTREME,
        )

    def _drone_dose_level(self, dose: float) -> str:
        return self._radiation_level(
            dose,
            Balance.RAD_LEVEL_DRONE_DOSE_ELEVATED,
            Balance.RAD_LEVEL_DRONE_DOSE_HIGH,
            Balance.RAD_LEVEL_DRONE_DOSE_EXTREME,
        )

    def _radiation_alert_severity(self, level: str) -> Severity:
        if level == "extreme":
            return Severity.CRITICAL
        if level in {"high", "elevated"}:
            return Severity.WARN
        return Severity.INFO

    def _emit_radiation_level_change_alert(
        self,
        state: GameState,
        *,
        source: SourceRef,
        target_kind: str,
        target_id: str,
        metric: str,
        from_level: str,
        to_level: str,
        value: float,
    ) -> Event | None:
        if not from_level or from_level == "unknown" or from_level == to_level:
            return None
        severity = self._radiation_alert_severity(to_level)
        message = f"Radiation level changed ({metric}) {from_level} -> {to_level}"
        return self._make_event(
            state,
            EventType.ACTION_WARNING,
            severity,
            source,
            message,
            data={
                "message_key": "radiation_level_changed",
                "metric": metric,
                "target_kind": target_kind,
                "target_id": target_id,
                "from_level": from_level,
                "to_level": to_level,
                "value": max(0.0, float(value)),
            },
        )

    def _update_ship_radiation_level_alerts(self, state: GameState, env_rad: float, internal_rad: float) -> list[Event]:
        events: list[Event] = []
        ship = state.ship

        env_level = self._env_radiation_level(env_rad)
        env_event = self._emit_radiation_level_change_alert(
            state,
            source=SourceRef(kind="ship", id=ship.ship_id),
            target_kind="ship",
            target_id=ship.ship_id,
            metric="env",
            from_level=ship.radiation_env_level,
            to_level=env_level,
            value=env_rad,
        )
        ship.radiation_env_level = env_level
        if env_event:
            events.append(env_event)

        internal_level = self._internal_radiation_level(internal_rad)
        internal_event = self._emit_radiation_level_change_alert(
            state,
            source=SourceRef(kind="ship", id=ship.ship_id),
            target_kind="ship",
            target_id=ship.ship_id,
            metric="internal",
            from_level=ship.radiation_internal_level,
            to_level=internal_level,
            value=internal_rad,
        )
        ship.radiation_internal_level = internal_level
        if internal_event:
            events.append(internal_event)

        return events

    def _update_drone_radiation_level_alerts(self, state: GameState) -> list[Event]:
        events: list[Event] = []
        for drone in state.ship.drones.values():
            current = self._drone_dose_level(drone.dose_rad)
            alert = self._emit_radiation_level_change_alert(
                state,
                source=SourceRef(kind="drone", id=drone.drone_id),
                target_kind="drone",
                target_id=drone.drone_id,
                metric="drone_dose",
                from_level=drone.radiation_level,
                to_level=current,
                value=drone.dose_rad,
            )
            drone.radiation_level = current
            if alert:
                events.append(alert)
        return events

    def _drone_rad_decay_mult(self, dose: float) -> float:
        if dose >= Balance.DRONE_RAD_DOSE_CRITICAL:
            return Balance.DRONE_RAD_DECAY_MULT_CRITICAL
        if dose >= Balance.DRONE_RAD_DOSE_HIGH:
            return Balance.DRONE_RAD_DECAY_MULT_HIGH
        if dose >= Balance.DRONE_RAD_DOSE_WARN:
            return Balance.DRONE_RAD_DECAY_MULT_WARN
        return 1.0

    def _clamp(self, value: float, lo: float = 0.0, hi: float = 1.0) -> float:
        if value < lo:
            return lo
        if value > hi:
            return hi
        return value

    def _soc(self, state: GameState) -> float:
        if state.ship.power.e_batt_max_kwh > 0:
            return state.ship.power.e_batt_kwh / state.ship.power.e_batt_max_kwh
        return 0.0

    def _is_noncritical_system(self, system: ShipSystem) -> bool:
        if "critical" in system.tags:
            return False
        if system.system_id in {"core_os", "life_support", "power_core", "energy_distribution"}:
            return False
        return True

    def _auto_shed_one_noncritical(self, state: GameState) -> list[Event]:
        if state.os.god_active:
            return []
        events: list[Event] = []
        systems_sorted = sorted(
            state.ship.systems.values(),
            key=lambda s: s.priority,
            reverse=True,
        )
        for system in systems_sorted:
            if system.forced_offline or system.state == SystemState.OFFLINE:
                continue
            if not self._is_noncritical_system(system):
                continue
            prev_load = system.p_effective_kw()
            old_state = system.state
            system.state = SystemState.OFFLINE
            system.forced_offline = True
            system.auto_offline_reason = "load_shed"
            events.append(
                self._make_event(
                    state,
                    EventType.SYSTEM_STATE_CHANGED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    f"Load shedding: {system.system_id} -> OFFLINE",
                    data={
                        "from": old_state.value,
                        "to": system.state.value,
                        "cause": "load_shed",
                        "health": system.health,
                    },
                )
            )
            state.ship.power.p_load_kw = max(0.0, state.ship.power.p_load_kw - prev_load)
            break
        return events

    def _shed_all_noncritical(self, state: GameState) -> list[Event]:
        if state.os.god_active:
            return []
        events: list[Event] = []
        systems_sorted = sorted(
            state.ship.systems.values(),
            key=lambda s: s.priority,
            reverse=True,
        )
        for system in systems_sorted:
            if system.forced_offline or system.state == SystemState.OFFLINE:
                continue
            if not self._is_noncritical_system(system):
                continue
            old_state = system.state
            system.state = SystemState.OFFLINE
            system.forced_offline = True
            system.auto_offline_reason = "load_shed"
            if system.service:
                system.service.is_running = False
            events.append(
                self._make_event(
                    state,
                    EventType.SYSTEM_STATE_CHANGED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    f"Load shedding: {system.system_id} -> OFFLINE",
                    data={
                        "from": old_state.value,
                        "to": system.state.value,
                        "cause": "load_shed",
                        "health": system.health,
                    },
                )
            )
        return events

    def _apply_critical_system_consequences(
        self, state: GameState, dt: float, *, report_grace_start: bool = True,
    ) -> list[Event]:
        events: list[Event] = []
        core_os = state.ship.systems.get("core_os")
        life_support = state.ship.systems.get("life_support")

        entered_life_support_offline = (
            life_support is not None
            and life_support.state == SystemState.OFFLINE
            and state.ship.life_support_offline_s <= 0.0
        )

        if life_support and life_support.state == SystemState.OFFLINE:
            state.ship.life_support_offline_s += dt
        else:
            state.ship.life_support_offline_s = 0.0

        # Compatibility: old saves may carry a lock reason based on CRITICAL state.
        # Under current rules, lock is tied to OFFLINE grace expiry.
        if (
            state.os.terminal_lock
            and state.os.terminal_reason == "life_support_critical"
            and (not life_support or life_support.state != SystemState.OFFLINE)
        ):
            state.os.terminal_lock = False
            state.os.terminal_reason = None

        if entered_life_support_offline and report_grace_start:
            events.append(
                self._make_event(
                    state,
                    EventType.ACTION_WARNING,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id="life_support"),
                    f"Life support offline: viability grace countdown started ({int(Balance.LIFE_SUPPORT_CRITICAL_GRACE_S)}s)",
                    data={
                        "message_key": "life_support_offline_grace_started",
                        "grace_s": Balance.LIFE_SUPPORT_CRITICAL_GRACE_S,
                    },
                )
            )

        if not state.os.terminal_lock:
            if core_os and core_os.state == SystemState.OFFLINE:
                state.os.terminal_lock = True
                state.os.terminal_reason = "core_os_offline"
            elif (
                life_support
                and life_support.state == SystemState.OFFLINE
                and state.ship.life_support_offline_s >= Balance.LIFE_SUPPORT_CRITICAL_GRACE_S
            ):
                state.os.terminal_lock = True
                state.os.terminal_reason = "life_support_offline"

        return events

    def _enforce_distribution_collapse(self, state: GameState) -> list[Event]:
        events: list[Event] = []
        distribution = state.ship.systems.get("energy_distribution")
        if state.os.god_active or not distribution or distribution.state != SystemState.OFFLINE:
            for system in state.ship.systems.values():
                if system.auto_offline_reason != "energy_distribution_offline" and not (
                    state.os.god_active and system.auto_offline_reason == "load_shed"
                ):
                    continue
                system.auto_offline_reason = None
                system.forced_offline = False
                # Restore only if health allows.
                self._apply_health_state(system, state, events, cause="distribution_restored")
            return events

        for system in state.ship.systems.values():
            if not self._is_noncritical_system(system):
                continue
            if system.forced_offline and system.auto_offline_reason is None:
                continue
            if system.state == SystemState.OFFLINE and system.auto_offline_reason == "energy_distribution_offline":
                continue
            old_state = system.state
            system.state = SystemState.OFFLINE
            system.forced_offline = True
            system.auto_offline_reason = "energy_distribution_offline"
            if system.service:
                system.service.is_running = False
            events.append(
                self._make_event(
                    state,
                    EventType.SYSTEM_STATE_CHANGED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    f"Power collapse: {system.system_id} -> OFFLINE",
                    data={
                        "from": old_state.value,
                        "to": system.state.value,
                        "cause": "energy_distribution_offline",
                        "health": system.health,
                    },
                )
            )
        return events

    def _power_blocked_event(
        self,
        state: GameState,
        message: str,
        reason: str,
        data: dict | None = None,
    ) -> Event:
        payload = {"message_key": "boot_blocked", "reason": reason}
        if data:
            payload.update(data)
        event = self._make_event(
            state,
            EventType.BOOT_BLOCKED,
            Severity.WARN,
            SourceRef(kind="ship", id=state.ship.ship_id),
            message,
            data=payload,
        )
        self._record_event(state.events, event)
        return event

    def _check_power_action_block(self, state: GameState, action: Action) -> Event | None:
        power_quality = 1.0 if state.os.god_active else state.ship.power.power_quality

        if state.os.terminal_lock:
            return self._power_blocked_event(
                state,
                "Action blocked: terminal state active",
                "terminal_state",
            )

        if isinstance(action, AuthRecover) and power_quality < Balance.POWER_QUALITY_BLOCK_THRESHOLD:
            return self._power_blocked_event(
                state,
                f"Action blocked: power quality too low (requires Q >= {Balance.POWER_QUALITY_BLOCK_THRESHOLD:.2f})",
                "power_quality_low",
                data={"q": power_quality, "required": Balance.POWER_QUALITY_BLOCK_THRESHOLD},
            )

        if (
            isinstance(action, DroneDeploy)
            and not action.emergency
            and self._drone_bay_state(state) == SystemState.OFFLINE
        ):
            return self._power_blocked_event(
                state,
                "Action blocked: drone bay offline; use 'drone deploy!' for emergency launch",
                "drone_bay_deploy_offline",
            )

        if is_critical_power_state(state) and not is_action_allowed_in_critical_state(state, action):
            return self._power_blocked_event(
                state,
                "Action blocked: non-essential operations disabled during critical power state",
                "critical_power_state",
            )

        if power_quality < Balance.POWER_QUALITY_CRITICAL_THRESHOLD:
            if isinstance(action, Hibernate):
                return self._power_blocked_event(
                    state,
                    "Hibernate blocked: power quality too low",
                    "power_quality_critical",
                    data={"q": power_quality, "required": Balance.POWER_QUALITY_CRITICAL_THRESHOLD},
                )
            if isinstance(action, Boot):
                system = self._find_system_by_service(state.ship.systems.values(), action.service_name)
                if system and self._is_noncritical_system(system):
                    return self._power_blocked_event(
                        state,
                        "Boot blocked: power quality too low",
                        "power_quality_critical",
                        data={
                            "q": power_quality,
                            "required": Balance.POWER_QUALITY_CRITICAL_THRESHOLD,
                            "service": action.service_name,
                        },
                    )

        if power_quality < Balance.POWER_QUALITY_BLOCK_THRESHOLD:
            if isinstance(action, (RouteSolve, Scan)):
                return self._power_blocked_event(
                    state,
                    "Action blocked: power quality too low",
                    "power_quality_low",
                    data={"q": power_quality, "required": Balance.POWER_QUALITY_BLOCK_THRESHOLD},
                )

        return None

    def _integrate_power_interval(
        self, state: GameState, dt_ship: float, *, defer_terminal_shed: bool = False,
        causal_regulation: bool = False,
    ) -> list[Event]:
        """Integrate ordinary ship electricity and regulation in onboard seconds.

        Generation has been sampled by the caller for this electrical segment.
        This advances only drone charging, not clocks, jobs, other maintenance,
        wear, or narrative schedulers.
        """
        if not math.isfinite(dt_ship) or dt_ship < 0.0:
            raise ValueError("electrical interval must be finite and nonnegative")
        if dt_ship == 0.0:
            events, _, _ = self._integrate_power_slice(
                state, 0.0, causal_regulation=causal_regulation)
            return events
        events: list[Event] = []
        remaining = dt_ship
        timed_shed_used = False
        while remaining > 0.0:
            slice_events, step, timed_shed = self._integrate_power_slice(
                state, remaining, timed_shed_used=timed_shed_used,
                defer_terminal_shed=defer_terminal_shed,
                causal_regulation=causal_regulation)
            if step <= 0.0 or remaining - step == remaining:
                raise RuntimeError("electrical charging cut cannot advance")
            if defer_terminal_shed and timed_shed and step < remaining:
                raise OrdinaryCausalBlocked("timed shedding preceded the selected ordinary boundary")
            events.extend(slice_events)
            timed_shed_used |= timed_shed
            remaining = max(0.0, remaining - step)
        return events

    def _integrate_power_slice(
        self, state: GameState, dt_ship: float, *, timed_shed_used: bool = False,
        defer_terminal_shed: bool = False, causal_regulation: bool = False,
    ) -> tuple[list[Event], float, bool]:
        """Regulate once, then cut and integrate the resulting allocation."""
        events: list[Event] = []
        base_load = self._compute_load_kw(state)
        if state.os.god_active:
            state.ship.power.p_gen_kw = self._compute_p_gen(state)
        p_gen = state.ship.power.p_gen_kw
        charging = decide_drone_charging(state, p_gen, base_load)
        p_load = base_load + charging.power_kw
        p_discharge_max = state.ship.power.p_discharge_max_kw
        soc = self._soc(state)
        available_discharge_kw = p_discharge_max if soc > 0.0 else 0.0
        p_capacity = p_gen + available_discharge_kw

        def causal_limit(kind: str) -> bool:
            snapshot = capture_power_snapshot(state, p_gen, base_load)
            return any(limit.kind == kind for limit in power_limits(snapshot))

        if p_load > p_capacity:
            events.extend(self._auto_load_shed(state, p_capacity, p_load))
            base_load = self._compute_load_kw(state)
            charging = decide_drone_charging(state, p_gen, base_load)
            p_load = base_load + charging.power_kw

        low_soc_regulation = (causal_limit("low_soc_regulation") if causal_regulation
                              else 0.0 < soc < 0.10)
        if low_soc_regulation and p_load > p_gen:
            events.extend(self._auto_load_shed(state, p_gen, p_load))
            base_load = self._compute_load_kw(state)
            charging = decide_drone_charging(state, p_gen, base_load)
            p_load = base_load + charging.power_kw

        power_quality_pre = self._compute_power_quality(state, p_gen, p_load)
        collapse_regulation = (causal_limit("quality_collapse_regulation")
                               if causal_regulation else
                               power_quality_pre < Balance.POWER_QUALITY_COLLAPSE_THRESHOLD)
        if collapse_regulation:
            events.extend(self._shed_all_noncritical(state))
            base_load = self._compute_load_kw(state)
            charging = decide_drone_charging(state, p_gen, base_load)
            p_load = base_load + charging.power_kw
            power_quality_pre = self._compute_power_quality(state, p_gen, p_load)
        power = state.ship.power
        shedding_timer_active = (not timed_shed_used and
            (causal_limit("low_quality_shed_timer") if causal_regulation else
             power_quality_pre < Balance.POWER_QUALITY_CRITICAL_THRESHOLD
             and (p_load > p_gen or p_load > p_capacity)))
        if not shedding_timer_active:
            power.low_q_shed_timer_s = 0.0
        shed_threshold = Balance.POWER_QUALITY_SHED_INTERVAL_S
        timer_tolerance = (0.0 if causal_regulation else
            16 * max(math.ulp(max(1.0, shed_threshold)),
                     math.ulp(max(1.0, state.clock.t))))
        immediate_timed_shed = False
        if shedding_timer_active and shed_threshold - power.low_q_shed_timer_s <= timer_tolerance:
            if causal_regulation and defer_terminal_shed:
                raise OrdinaryCausalBlocked("timed shedding is already due before the ordinary leg")
            events.extend(self._auto_shed_one_noncritical(state))
            power.low_q_shed_timer_s = 0.0
            immediate_timed_shed = True
            base_load = self._compute_load_kw(state)
            charging = decide_drone_charging(state, p_gen, base_load)
            p_load = base_load + charging.power_kw
            shedding_timer_active = False

        step = dt_ship
        reaches_floor = False
        for allocation in charging.allocations:
            until_full = allocation.remaining / allocation.rate_per_s
            if 0.0 < until_full < step:
                step = until_full
        if charging.allocations and not state.os.god_active:
            net = p_gen - p_load
            if net >= 0:
                rate = min(net, power.p_charge_max_kw) * power.eta_charge / 3600.0
            else:
                rate = -min(-net, power.p_discharge_max_kw) / max(power.eta_discharge, 1e-6) / 3600.0
            floor = Balance.DRONE_CHARGE_RESERVE_SOC * power.e_batt_max_kwh
            if rate < 0.0 and power.e_batt_kwh > floor:
                until_floor = (power.e_batt_kwh - floor) / -rate
                if 0.0 < until_floor <= step:
                    step, reaches_floor = until_floor, True
            elif rate > 0.0 and power.e_batt_kwh < floor:
                until_floor = (floor - power.e_batt_kwh) / rate
                if 0.0 < until_floor <= step:
                    step, reaches_floor = until_floor, True
        timed_shed = False
        if shedding_timer_active and dt_ship > 0.0:
            until_shed = shed_threshold - power.low_q_shed_timer_s
            if 0.0 < until_shed <= step:
                step, timed_shed = until_shed, True
        state.ship.power.p_load_kw = p_load

        self._update_battery(state, step, p_gen, p_load)
        if reaches_floor and not timed_shed:
            # This snap only removes roundoff after the *regulated* net reached
            # the floor. A stale forecast must never change stored energy.
            floor_tolerance = 16 * math.ulp(max(1.0, abs(floor)))
            if abs(power.e_batt_kwh - floor) <= floor_tolerance:
                power.e_batt_kwh = floor
        for allocation in charging.allocations:
            drone = state.ship.drones[allocation.drone_id]
            drone.battery = min(drone.battery + allocation.rate_per_s * step,
                                drone.battery + allocation.remaining)
        if shedding_timer_active:
            power.low_q_shed_timer_s += step
        if timed_shed and not defer_terminal_shed:
            events.extend(self._auto_shed_one_noncritical(state))
            power.low_q_shed_timer_s = 0.0
            base_load = self._compute_load_kw(state)
            charging = decide_drone_charging(state, p_gen, base_load)
            p_load = base_load + charging.power_kw
            power.p_load_kw = p_load
        power_quality = self._compute_power_quality(state, p_gen, p_load)
        state.ship.power.power_quality = power_quality
        soc = self._soc(state)
        available_discharge_kw = p_discharge_max if soc > 0.0 else 0.0
        state.ship.power.brownout = not state.os.god_active and p_load > (p_gen + available_discharge_kw)
        if state.ship.power.brownout:
            state.ship.power.brownout_sustained_s += step
        else:
            state.ship.power.brownout_sustained_s = 0.0

        return events, step, timed_shed or immediate_timed_shed

    def _update_battery(self, state: GameState, dt_ship: float, p_gen: float, p_load: float) -> None:
        if state.os.god_active:
            return
        power = state.ship.power
        power.e_batt_kwh = battery_energy_after(
            power.e_batt_kwh, power.e_batt_max_kwh,
            power.p_charge_max_kw, power.p_discharge_max_kw,
            power.eta_charge, power.eta_discharge, p_gen, p_load, dt_ship,
        )

    def _compute_power_quality(self, state: GameState, p_gen: float, p_load: float) -> float:
        distribution = state.ship.systems.get("energy_distribution")
        quality, deficit_ratio = power_quality_components(
            state.ship.power.e_batt_kwh, state.ship.power.e_batt_max_kwh,
            p_gen, p_load, state.ship.power.p_discharge_max_kw,
            distribution.state if distribution else None,
            state.ship.power.quality_offset, god_active=state.os.god_active,
        )
        state.ship.power.deficit_ratio = deficit_ratio
        return quality

    def _compute_p_gen(self, state: GameState) -> float:
        if state.os.god_active:
            return self._compute_load_kw(state) + max(0.0, state.ship.power.p_charge_max_kw, Balance.DRONE_CHARGE_KW)
        base = state.ship.power.p_gen_base_kw + state.ship.power.p_gen_bonus_kw
        core = state.ship.systems.get("power_core")
        if not core or core.forced_offline or core.state == SystemState.OFFLINE:
            mult = Balance.POWER_CORE_MULT_OFFLINE
        elif core.state == SystemState.CRITICAL:
            mult = Balance.POWER_CORE_MULT_CRITICAL
        elif core.state == SystemState.DAMAGED:
            mult = Balance.POWER_CORE_MULT_DAMAGED
        elif core.state == SystemState.LIMITED:
            mult = Balance.POWER_CORE_MULT_LIMITED
        else:
            mult = Balance.POWER_CORE_MULT_NOMINAL
        return max(0.0, base * mult)

    def _apply_health_state(
        self,
        system: ShipSystem,
        state: GameState,
        events: list[Event],
        cause: str,
    ) -> None:
        if system.forced_offline:
            if system.service:
                system.service.is_running = False
            system.state = SystemState.OFFLINE
            # Preserve visible radio hardware damage while electrically isolated.
            # Repair restores recoverability; power on remains a separate action.
            if system.system_id == "comms" and 0 < system.health < Balance.SYSTEM_HEALTH_DAMAGED:
                system.state = (SystemState.DAMAGED if system.health >= Balance.SYSTEM_HEALTH_CRITICAL
                                else SystemState.CRITICAL)
            return
        if system.state_locked and system.system_id != "engines":
            return
        old_state = system.state
        h = system.health
        # Wear cannot boot equipment that was deliberately left offline.
        # Its health still decays; an explicit boot or repair may restore it.
        if (cause == "degradation" and old_state == SystemState.OFFLINE
                and system.system_id != "engines"):
            if system.service:
                system.service.is_running = False
            return
        if system.system_id == "engines":
            new_state = state.ship.engine_operating_state()
        elif h <= Balance.SYSTEM_HEALTH_OFFLINE:
            new_state = SystemState.OFFLINE
        elif h < Balance.SYSTEM_HEALTH_CRITICAL:
            new_state = SystemState.CRITICAL
        elif h < Balance.SYSTEM_HEALTH_DAMAGED:
            new_state = SystemState.DAMAGED
        elif h < Balance.SYSTEM_HEALTH_LIMITED:
            new_state = SystemState.LIMITED
        else:
            new_state = SystemState.NOMINAL

        if new_state != old_state:
            system.state = new_state
            events.append(
                self._make_event(
                    state,
                    EventType.SYSTEM_STATE_CHANGED,
                    Severity.WARN,
                    SourceRef(kind="ship_system", id=system.system_id),
                    f"System state changed: {system.system_id}",
                    data={
                        "from": old_state.value,
                        "to": new_state.value,
                        "cause": cause,
                        "health": system.health,
                        "message_key": "system_state_changed",
                    },
                )
            )
            if (cause in {"manual_restore", "repair"} and (
                old_state == SystemState.OFFLINE or (
                    self._state_rank(old_state) < self._state_rank(SystemState.LIMITED)
                    <= self._state_rank(new_state)
                )
            )):
                events.extend(self._service_activation_notices(state, system.system_id))
        if system.state == SystemState.OFFLINE or system.health <= 0.0:
            if system.service:
                system.service.is_running = False

    def _maybe_fail_emergency_job(self, state: GameState, job: Job) -> Event | None:
        if job.status != JobStatus.RUNNING:
            return None
        threshold = job.emergency_hazard_threshold
        if threshold is None:
            return None
        if (self._emergency_hazard_rate(job) != math.inf
                and job.emergency_hazard_accumulated
                < threshold - 16 * math.ulp(max(
                    threshold, job.emergency_hazard_accumulated))):
            return None

        job.status = JobStatus.FAILED
        source = SourceRef(kind="ship", id=state.ship.ship_id)
        if job.owner_id:
            drone = state.ship.drones.get(job.owner_id)
            if drone:
                source = SourceRef(kind="drone", id=drone.drone_id)
            if drone and not state.os.god_active:
                drone.status = DroneStatus.DISABLED
                drone.integrity = max(0.0, drone.integrity - 0.25)
                damaged_event = self._make_event(
                    state,
                    EventType.DRONE_DAMAGED,
                    Severity.WARN,
                    source,
                    f"Drone damaged: {drone.drone_id}",
                    data={"drone_id": drone.drone_id, "message_key": "drone_damaged"},
                )
                self._record_event(state.events, damaged_event)
                disabled_event = self._make_event(
                    state,
                    EventType.DRONE_DISABLED,
                    Severity.WARN,
                    source,
                    f"Drone disabled: {drone.drone_id}",
                    data={"drone_id": drone.drone_id, "message_key": "drone_disabled"},
                )
                self._record_event(state.events, disabled_event)
        return self._make_job_outcome_event(
            state,
            job,
            EventType.JOB_FAILED,
            Severity.WARN,
            source,
            f"Emergency job failed: {job.job_type.value}",
            data={
                "emergency": True,
                "job_type": job.job_type.value,
                "message_key": "job_failed",
            },
        )

    def _job_rng(self, state: GameState, job: Job) -> random.Random:
        job_num = job_id_numeric_suffix(str(job.internal_id or job.job_id))
        seed = state.meta.rng_seed + int(state.clock.t * 1000.0) + job_num
        return random.Random(seed)

    def _rng(self, state: GameState) -> random.Random:
        r = random.Random(state.meta.rng_seed + state.meta.rng_counter)
        state.meta.rng_counter += 1
        return r

    def _weighted_choice(self, rng: random.Random, items: list[dict]) -> str | None:
        total = sum(float(i.get("weight", 0)) for i in items)
        if total <= 0:
            return None
        r = rng.random() * total
        upto = 0.0
        for item in items:
            w = float(item.get("weight", 0))
            upto += w
            if r <= upto:
                return item.get("id")
        return None
