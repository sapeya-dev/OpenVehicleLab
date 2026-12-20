"""Named, deterministic simulator scenarios.

Each scenario is vehicle conditions plus injected faults. Faults reproduce
the failure behaviours the pipeline must expose truthfully (see
docs/05-battery-monitoring.md and docs/07-validation-and-hardware.md).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .model import VehicleConditions


@dataclass(frozen=True)
class Window:
    start_s: float
    end_s: float

    def contains(self, t_s: float) -> bool:
        return self.start_s <= t_s < self.end_s


@dataclass(frozen=True)
class Faults:
    missing_blocks: tuple[int, ...] = ()
    """1-based block positions answered with the not-available sentinel."""
    declared_block_count: int | None = None
    """Answer with a different topology (e.g. 14 blocks) instead of 17."""
    no_data_requests: dict[str, Window] = field(default_factory=dict)
    """Request payload hex -> window during which the ECU answers NO DATA."""
    disconnects: tuple[Window, ...] = ()
    """Windows during which the adapter link is down."""
    truncate_every_nth: dict[str, int] = field(default_factory=dict)
    """Request payload hex -> every Nth response is cut short and flagged truncated."""
    dtcs: dict[str, dict[str, tuple[str, ...]]] = field(default_factory=dict)
    """ECU id -> {"stored"|"pending"|"permanent": codes}."""
    vehicle_off: tuple[Window, ...] = ()
    """Windows during which every ECU is silent while the adapter link stays up."""
    calibration_ids: dict[str, str] = field(default_factory=dict)
    """ECU id -> calibration id override (default: the profile's expected id)."""
    reversed_current: bool = False
    """Battery ECU reports current with the opposite sign convention."""
    swapped_blocks: tuple[int, int] | None = None
    """Two block positions reported in each other's place."""
    block_steps: dict[int, tuple[Window, float]] = field(default_factory=dict)
    """Original transient voltage offsets, by 1-based block, for evidence-window comparisons."""
    sensor_steps: dict[str, tuple[Window, float]] = field(default_factory=dict)
    """Thermal channel (TB1..TB4, intake) -> (window, offset degC) step change."""
    incomplete_monitors: int = 0
    """Mode 01 PID 01 byte D: readiness monitors not yet complete."""
    elm_chunking: bool = False
    """ELM emulator splits every reply into small random TCP-like chunks."""
    elm_stopped_every_nth: int | None = None
    """ELM emulator answers STOPPED to every Nth request."""
    elm_buffer_full_every_nth: dict[str, int] = field(default_factory=dict)
    """Request payload hex -> ELM emulator overflows (BUFFER FULL) every Nth reply."""
    elm_late_reply_every_nth: int | None = None
    """ELM emulator delivers every Nth request's reply late (after the host timeout)."""
    elm_late_reply_delay_s: float = 2.5
    """How late those replies arrive, measured from the request."""


@dataclass(frozen=True)
class Scenario:
    name: str
    description: str
    conditions: VehicleConditions = field(default_factory=VehicleConditions)
    faults: Faults = field(default_factory=Faults)
    default_duration_s: float = 60.0


SCENARIOS: dict[str, Scenario] = {
    s.name: s
    for s in (
        Scenario("normal", "Warm vehicle in a stop-go loop; every signal valid"),
        Scenario(
            "cold_start",
            "Cold ambient start; coolant warms from near ambient",
            VehicleConditions(ambient_c=2.0, coolant_start_c=2.0, battery_temp_start_c=3.0, soc_start_pct=55.0),
            default_duration_s=180.0,
        ),
        Scenario(
            "hot",
            "Hot ambient; elevated coolant and battery temperatures",
            VehicleConditions(ambient_c=38.0, coolant_start_c=86.0, coolant_target_c=96.0, battery_temp_start_c=40.0),
        ),
        Scenario(
            "block_deviation",
            "Block 9 sags under load (higher resistance, lower rest voltage)",
            VehicleConditions(weak_blocks={9: (0.030, -0.06)}),
            default_duration_s=120.0,
        ),
        Scenario(
            "missing_block_15",
            "Block 15 is answered with the not-available sentinel",
            faults=Faults(missing_blocks=(15,)),
        ),
        Scenario(
            "wrong_topology_14",
            "Battery ECU declares 14 blocks (Prius-like); must fail the 17-block topology check",
            faults=Faults(declared_block_count=14),
        ),
        Scenario(
            "stale_thermal",
            "Thermal query stops answering at 20 s; temperatures must turn stale",
            faults=Faults(no_data_requests={"22FD02": Window(20.0, 1e9)}),
        ),
        Scenario(
            "disconnect",
            "Adapter link drops from 20 s to 26 s; epoch closes and reconnect starts a new one",
            faults=Faults(disconnects=(Window(20.0, 26.0),)),
        ),
        Scenario(
            "full_trip",
            "Whole synthetic drive: cold start, engine-stopped READY, changing load, an adapter drop "
            "from 150 s to 160 s, and an invented block-9 deviation from 240 s to 295 s",
            VehicleConditions(ambient_c=8.0, coolant_start_c=9.0, battery_temp_start_c=9.0, soc_start_pct=60.0),
            faults=Faults(disconnects=(Window(150.0, 160.0),),
                          block_steps={9: (Window(240.0, 295.0), -0.40)}),
            default_duration_s=300.0,
        ),
        Scenario(
            "stored_dtcs",
            "Engine ECU holds a stored and a pending code; battery ECU a stored code (generic SAE codes)",
            faults=Faults(dtcs={
                "SIM-ENGINE": {"stored": ("P0128",), "pending": ("P0171",)},  # MIL on via mode 01 PID 01
                "SIM-HV": {"stored": ("P0A80",), "permanent": ("P0A80",)},
            }),
        ),
        Scenario(
            "elm_adversarial",
            "ELM framing stress: split TCP chunks, periodic STOPPED and BUFFER FULL on the battery sweep",
            faults=Faults(elm_chunking=True, elm_stopped_every_nth=17, elm_buffer_full_every_nth={"22FD01": 7}),
            default_duration_s=30.0,
        ),
        Scenario(
            "overheat",
            "Coolant keeps climbing past 100 degC while the engine runs (illustrative advisory)",
            VehicleConditions(ambient_c=35.0, coolant_start_c=92.0, coolant_target_c=112.0, engine_always_on=True),
            default_duration_s=180.0,
        ),
        Scenario(
            "ignition_off",
            "Vehicle switched off from 25 s to 40 s while the adapter stays connected",
            faults=Faults(vehicle_off=(Window(25.0, 40.0),)),
        ),
        Scenario(
            "unknown_calibration",
            "Battery ECU reports an unexpected calibration id; its enhanced reads must be disabled",
            faults=Faults(calibration_ids={"SIM-HV": "SIMCAL-HV-9999"}),
        ),
        Scenario(
            "reversed_current",
            "Battery current reported with the opposite sign; SOC trend disagrees with current",
            default_duration_s=180.0,
            faults=Faults(reversed_current=True),
        ),
        Scenario(
            "swapped_blocks",
            "Weak block 9 reported at position 10 and vice versa (undetectable without a reference)",
            VehicleConditions(weak_blocks={9: (0.030, -0.06)}),
            faults=Faults(swapped_blocks=(9, 10)),
            default_duration_s=120.0,
        ),
        Scenario(
            "sensor_discontinuity",
            "TB2 jumps by +25 degC for 6 s at 20 s (sensor or decoding fault)",
            faults=Faults(sensor_steps={"TB2": (Window(20.0, 26.0), 25.0)}),
        ),
        Scenario(
            "readiness_incomplete",
            "Catalyst and evaporative readiness monitors not complete (e.g. after a battery disconnect)",
            faults=Faults(incomplete_monitors=0x05),
        ),
        Scenario(
            "truncated_reply",
            "Every 5th battery sweep response is cut short",
            faults=Faults(truncate_every_nth={"22FD01": 5}),
        ),
    )
}


def get_scenario(name: str) -> Scenario:
    try:
        return SCENARIOS[name]
    except KeyError:
        raise KeyError(f"unknown scenario {name!r}; choose from {', '.join(SCENARIOS)}") from None
