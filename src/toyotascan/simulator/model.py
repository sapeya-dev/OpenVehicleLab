"""Original deterministic vehicle model for the simulator.

Everything here is invented to exercise the pipeline. The numbers are
plausible-looking shapes, not Toyota data and not health thresholds.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

SIMULATOR_VERSION = "sim-0.3.0"


@dataclass(frozen=True)
class VehicleConditions:
    ambient_c: float = 24.0
    coolant_start_c: float = 70.0
    coolant_target_c: float = 88.0
    battery_temp_start_c: float = 26.0
    soc_start_pct: float = 60.0
    engine_always_on: bool = False
    # Block index (1-based) -> (extra resistance ohm, open-circuit offset V)
    weak_blocks: dict[int, tuple[float, float]] = field(default_factory=dict)


@dataclass
class VehicleState:
    t_s: float
    speed_kph: float
    rpm: float
    engine_on: bool
    coolant_c: float
    current_a: float  # positive = discharge
    soc_pct: float
    block_voltages: tuple[float, ...]
    battery_temps_c: tuple[float, float, float, float]
    intake_c: float


_CYCLE_S = 120.0
# (time in cycle s, speed km/h): an original stop-go loop.
_PROFILE = ((0, 0), (20, 0), (35, 50), (60, 60), (80, 60), (95, 20), (105, 0), (120, 0))


def _speed_at(t_s: float) -> float:
    c = t_s % _CYCLE_S
    for (t0, v0), (t1, v1) in zip(_PROFILE, _PROFILE[1:]):
        if t0 <= c <= t1:
            return v0 + (v1 - v0) * (c - t0) / (t1 - t0) if t1 > t0 else v1
    return 0.0


class VehicleModel:
    """Integrates a simple synthetic hybrid at a fixed internal step."""

    STEP_S = 0.1
    BLOCKS = 17
    BLOCK_RESISTANCE_OHM = 0.020
    CAPACITY_AH = 6.5

    def __init__(self, conditions: VehicleConditions, seed: int):
        self.c = conditions
        self._rng = random.Random(seed)
        self._t = 0.0
        self._coolant = conditions.coolant_start_c
        self._soc = conditions.soc_start_pct
        self._bat_heat = 0.0
        self._prev_speed = 0.0
        self._sensor_bias = tuple(self._rng.uniform(-0.6, 0.9) for _ in range(4))
        self._block_ocv_spread = tuple(self._rng.gauss(0, 0.006) for _ in range(self.BLOCKS))
        self.state = self._snapshot(0.0, False, 0.0)

    def _snapshot(self, current: float, engine_on: bool, rpm: float) -> VehicleState:
        ocv = 15.0 + 0.012 * self._soc
        volts = []
        for i in range(self.BLOCKS):
            r_extra, ocv_off = self.c.weak_blocks.get(i + 1, (0.0, 0.0))
            v = ocv + self._block_ocv_spread[i] + ocv_off - current * (self.BLOCK_RESISTANCE_OHM + r_extra)
            volts.append(v + self._rng.gauss(0, 0.002))
        base = self.c.battery_temp_start_c + self._bat_heat
        temps = tuple(base + b + self._rng.gauss(0, 0.1) for b in self._sensor_bias)
        return VehicleState(
            t_s=self._t,
            speed_kph=self._prev_speed,
            rpm=rpm,
            engine_on=engine_on,
            coolant_c=self._coolant + self._rng.gauss(0, 0.15),
            current_a=current,
            soc_pct=self._soc,
            block_voltages=tuple(volts),
            battery_temps_c=temps,  # type: ignore[arg-type]
            intake_c=self.c.ambient_c + 1.0 + self._rng.gauss(0, 0.1),
        )

    def advance_to(self, t_s: float) -> VehicleState:
        while self._t + self.STEP_S <= t_s + 1e-9:
            self._step()
        return self.state

    def _step(self) -> None:
        dt = self.STEP_S
        self._t += dt
        speed = _speed_at(self._t)
        accel = (speed - self._prev_speed) / 3.6 / dt  # m/s^2
        self._prev_speed = speed

        engine_on = self.c.engine_always_on or speed > 40 or self._coolant < 50 or self._soc < 50
        rpm = (1000 + 22 * speed) if engine_on else 0.0

        if accel > 0.05:
            current = 4.0 + 28.0 * accel * (0.4 if engine_on else 1.0)
        elif accel < -0.05:
            current = 30.0 * accel  # regeneration charges the pack
        else:
            current = 3.0 - (6.0 if engine_on and self._soc < 58 else 0.0)
        current += self._rng.gauss(0, 0.4)

        self._soc = min(80.0, max(40.0, self._soc - current * dt / (self.CAPACITY_AH * 3600) * 100))
        heat_target = 0.04 * abs(current)
        self._bat_heat += (heat_target - self._bat_heat * 0.02) * dt * 0.05

        if engine_on:
            self._coolant += (self.c.coolant_target_c - self._coolant) * dt / 90.0
        else:
            self._coolant += (self.c.ambient_c - self._coolant) * dt / 900.0

        self.state = self._snapshot(current, engine_on, rpm)


def _clamp_u(x: int, bits: int) -> int:
    return max(0, min((1 << bits) - 1, x))


def encode_u8_offset40(c: float) -> int:
    return _clamp_u(int(round(c + 40)), 8)


def block_millivolts(v: float) -> int:
    """Encode a block voltage; 0xFFFF is reserved as the not-available sentinel."""
    if math.isnan(v):
        return 0xFFFF
    return min(0xFFFE, _clamp_u(int(round(v * 1000)), 16))
