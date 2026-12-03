from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Severity(str, Enum):
    INFO = "info"
    WARN = "warn"
    CRITICAL = "critical"


class EventType(str, Enum):
    POWER_NET_DEFICIT = "power_net_deficit"
    POWER_CORE_DEGRADED = "power_core_degraded"
    POWER_BUS_INSTABILITY = "power_bus_instability"
    LOW_POWER_QUALITY = "low_power_quality"
    BATTERY_RESERVE_EXHAUSTED = "battery_reserve_exhausted"
    LOW_SOC_WARNING = "low_soc_warning"
    LOW_SOC_NOTICE = "low_soc_notice"
    DRONE_BAY_CHARGING_UNAVAILABLE = "drone_bay_charging_unavailable"
    DRONE_BAY_MAINTENANCE_BLOCKED = "drone_bay_maintenance_blocked"
    SYSTEM_STATE_CHANGED = "system_state_changed"
    SYSTEM_POWER_RESTORED = "system_power_restored"
    ENGINE_SPEED_SET = "engine_speed_set"
    JOB_COMPLETED = "job_completed"
    JOB_FAILED = "job_failed"
    BOOT_BLOCKED = "boot_blocked"
    SIGNAL_DETECTED = "signal_detected"
    JOB_QUEUED = "job_queued"
    DOCKED = "docked"
    UNDOCKED = "undocked"
    SALVAGE_SCRAP_GAINED = "salvage_scrap_gained"
    SALVAGE_MODULE_FOUND = "salvage_module_found"
    NODE_DEPLETED = "node_depleted"
    MODULE_INSTALLED = "module_installed"
    DRONE_DISABLED = "drone_disabled"
    DRONE_DAMAGED = "drone_damaged"
    DRONE_LOW_BATTERY = "drone_low_battery"
    TRAVEL_STARTED = "travel_started"
    TRAVEL_PROFILE_SET = "travel_profile_set"
    TRAVEL_ABORTED = "travel_aborted"
    ARRIVED = "arrived"
    PHYSICAL_STOPPED = "physical_stopped"
    PROPULSION_LOST = "propulsion_lost"
    BRAKING_RECOVERED = "braking_recovered"
    BRAKING_DISTANCE_INSUFFICIENT = "braking_distance_insufficient"
    DESTINATION_OVERSHOT = "destination_overshot"
    HIBERNATION_STARTED = "hibernation_started"
    HIBERNATION_ENDED = "hibernation_ended"
    SERVICE_ALREADY_RUNNING = "service_already_running"
    UPLINK_COMPLETE = "uplink_complete"
    UPLINK_TRACE_RECEIVED = "uplink_trace_received"
    DATA_SALVAGED = "data_salvaged"
    MAIL_RECEIVED = "mail_received"
    SIGNAL_CAPTURED = "signal_captured"
    BROADCAST_RECEIVED = "broadcast_received"
    ACTION_WARNING = "action_warning"


@dataclass(slots=True)
class SourceRef:
    # Referencias simples; ampliable
    kind: str  # "ship_system", "drone", "ship", "world"
    id: str    # system_id, drone_id, etc.


@dataclass(slots=True)
class Event:
    event_id: str
    t: int
    type: EventType
    severity: Severity
    source: SourceRef
    message: str
    data: dict[str, Any] = field(default_factory=dict)
    acknowledged: bool = False


@dataclass(slots=True)
class AlertState:
    alert_key: str                 # normalmente EventType.value
    severity: Severity
    first_seen_t: int
    last_seen_t: int
    unacked_s: float = 0.0
    acknowledged: bool = False
    data: dict[str, Any] = field(default_factory=dict)
    is_active: bool = True


@dataclass(slots=True)
class EventManagerState:
    # Mantén esto pequeño al principio; no necesitas persistir histórico infinito.
    recent: list[Event] = field(default_factory=list)
    alerts: dict[str, AlertState] = field(default_factory=dict)
    next_event_seq: int = 1
