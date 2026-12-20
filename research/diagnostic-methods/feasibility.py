"""Original, deterministic arithmetic experiments for diagnostic-method selection.

Run with Python 3.11+: python3 research/diagnostic-methods/feasibility.py
No application imports, vehicle interface, external data, or automotive thresholds.
These constructed signals demonstrate failure modes; they validate no car diagnosis.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path


def close(actual: float, expected: float) -> None:
    assert math.isclose(actual, expected, rel_tol=1e-10, abs_tol=1e-10), (actual, expected)


def experiments() -> dict:
    # M01: the same piecewise signal, with a different polling frequency per phase.
    phases = [(300.0, 60.0, 10.0), (2700.0, 90.0, 1.0)]  # seconds, degrees C, Hz
    elapsed = sum(duration for duration, _, _ in phases)
    time_mean = sum(duration * value for duration, value, _ in phases) / elapsed
    count_mean = sum(duration * rate * value for duration, value, rate in phases) / sum(
        duration * rate for duration, _, rate in phases
    )
    close(time_mean, 87.0)
    close(count_mean, 74.21052631578948)

    # M02: identical ideal blocks read sequentially across one abrupt current step.
    # This is NOT a claim that Camry measures or transmits its blocks sequentially.
    times = [i * 0.02 for i in range(17)]
    voltages = [15.6 - 0.02 * (0.0 if t < 0.1 else 20.0) for t in times]
    serial_spread = max(voltages) - min(voltages)
    coherent = [15.6 - 0.02 * 20.0] * 17
    coherent_spread = max(coherent) - min(coherent)
    close(serial_spread, 0.4)
    close(coherent_spread, 0.0)

    # M03: sensitivity of Q/dSOC to SOC uncertainty; none of these is measured SOH.
    throughput_ah = 0.6
    capacity_proxy = {str(delta): throughput_ah / delta for delta in (0.08, 0.10, 0.12)}
    close(capacity_proxy['0.08'], 7.5)
    close(capacity_proxy['0.1'], 6.0)
    close(capacity_proxy['0.12'], 5.0)

    # M04: an absent interval is not observed energy. Power is kW, time is seconds.
    pts = [(0.0, 1.0), (10.0, 1.0), (70.0, 1.0), (80.0, 1.0)]
    all_energy_kwh = observed_energy_kwh = covered_s = 0.0
    for (ta, pa), (tb, pb) in zip(pts, pts[1:]):
        dt = tb - ta
        integral = 0.5 * (pa + pb) * dt / 3600
        all_energy_kwh += integral
        if dt <= 10:  # fixture's declared continuity rule, not a production limit
            observed_energy_kwh += integral
            covered_s += dt
    close(all_energy_kwh * 1000, 22.22222222222222)
    close(observed_energy_kwh * 1000, 5.555555555555555)
    close(covered_s / 80, 0.25)

    # M05: identical condition-specific behavior, different mix of operating states.
    low_load, high_load = 0.05, 0.20
    before = 0.9 * low_load + 0.1 * high_load
    after = 0.1 * low_load + 0.9 * high_load
    matched_before = matched_after = 0.5 * low_load + 0.5 * high_load
    close(after - before, 0.12)
    close(matched_after - matched_before, 0.0)

    return {
        'kind': 'synthetic-method-feasibility-results',
        'method_version': '1.0',
        'source_mode': 'synthetic',
        'vehicle_data_used': False,
        'health_claim_allowed': False,
        'source_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'experiments': [
            {'id': 'M01', 'question': 'Can adaptive polling bias a sample-count mean?',
             'phases_duration_s_value_degC_poll_hz': phases,
             'sample_count_mean_degC': count_mean, 'time_weighted_mean_degC': time_mean,
             'duration_s': elapsed, 'interpretation': 'Weight eligible intervals by covered time; retain peaks separately.'},
            {'id': 'M02', 'question': 'Can timing skew mimic battery imbalance?',
             'model': {'unloaded_voltage_v': 15.6, 'effective_resistance_ohm': 0.02,
                       'current_step_a': 20.0, 'current_step_at_s': 0.1,
                       'block_read_interval_s': 0.02},
             'block_count': 17, 'sweep_span_s': times[-1] - times[0],
             'sequential_spread_v': serial_spread, 'coherent_spread_v': coherent_spread,
             'sample_times_s': times, 'sequential_voltages_v': voltages,
             'interpretation': 'Completeness and a fixed span limit do not establish simultaneity or comparability.'},
            {'id': 'M03', 'question': 'How sensitive is a capacity proxy to reported SOC change?',
             'throughput_ah': throughput_ah, 'capacity_proxy_ah_by_soc_fraction': capacity_proxy,
             'interpretation': 'A partial SOC-window calculation is not independently measured capacity or remaining life.'},
            {'id': 'M04', 'question': 'What happens if integration bridges a missing interval?',
             'samples_time_s_power_kw': pts, 'maximum_continuous_interval_s': 10.0,
             'gap_bridged_energy_wh': all_energy_kwh * 1000,
             'observed_interval_energy_wh': observed_energy_kwh * 1000,
             'eligible_duration_s': covered_s, 'record_span_s': 80.0, 'time_coverage_fraction': covered_s / 80,
             'interpretation': 'Report energy over observed intervals with coverage; total-trip energy is unknown.'},
            {'id': 'M05', 'question': 'Can drive mix mimic a worsening battery metric?',
             'low_load_spread_v': low_load, 'high_load_spread_v': high_load,
             'before_condition_weights': [0.9, 0.1], 'after_condition_weights': [0.1, 0.9],
             'matched_condition_weights': [0.5, 0.5],
             'before_unmatched_mean_v': before, 'after_unmatched_mean_v': after,
             'unmatched_change_v': after - before, 'matched_change_v': matched_after - matched_before,
             'interpretation': 'Match operating conditions and expose overlap before comparing trips.'},
        ],
        'validation': 'All 12 numerical invariants passed; arithmetic only, no application or vehicle qualification.',
    }


if __name__ == '__main__':
    print(json.dumps(experiments(), indent=2, sort_keys=True, allow_nan=False))
