"""Turn transport exchanges into normalized measurements and battery sweeps.

This is the single normalization path shared by simulation, replay and
(later) live acquisition. It never clamps a bad value into range and never
reports an incomplete or wrong-topology sweep as a complete pack.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from toyotascan.contracts import (
    BatterySweep,
    BlockArrayDecoder,
    Exchange,
    ExchangeStatus,
    Measurement,
    MeasurementKind,
    Provenance,
    Quality,
    QueryDefinition,
    ScalarDecoder,
    SignalDefinition,
    SourceMode,
    VehicleProfile,
)

from toyotascan.contracts import DtcReport, IdentityReport, Monitor, MonitorStatusReport, SupportedPidReport
from toyotascan.contracts.profile import FUNCTIONAL
from toyotascan.diagnostics.obd import (
    DTC_SERVICES,
    parse_calibration_ids,
    parse_dtc_response,
    parse_monitor_status,
    parse_supported_pids,
    parse_vin,
)

from .decode import Decoded, decode_block_array, decode_scalar

# Provisional engineering limit from docs/05-battery-monitoring.md.
MAX_COHERENT_SWEEP_SPAN_MS = 500.0


@dataclass
class Normalized:
    measurements: list[Measurement] = field(default_factory=list)
    sweep: BatterySweep | None = None
    reports: list = field(default_factory=list)

    def records(self) -> list:
        return ([self.sweep] if self.sweep else []) + list(self.measurements) + list(self.reports)


def _quality_for(reason: str) -> Quality:
    return Quality.MISSING if reason.startswith("sentinel_not_available") else Quality.INVALID


class Normalizer:
    def __init__(self, profile: VehicleProfile, provenance_template: Provenance):
        self.profile = profile
        self._prov = provenance_template

    def _kind(self) -> MeasurementKind:
        if self._prov.origin_mode is SourceMode.SIMULATION:
            return MeasurementKind.SYNTHETIC
        return MeasurementKind.ECU_REPORTED

    def _measurement(
        self,
        ex: Exchange,
        query: QueryDefinition,
        sig: SignalDefinition,
        signal_id: str,
        decoded: Decoded | None,
        reasons: tuple[str, ...],
        quality: Quality | None = None,
        sweep_id: str | None = None,
    ) -> Measurement:
        value = decoded.value if decoded else None
        if quality is None:
            if reasons:
                quality = _quality_for(reasons[0])
            else:
                quality = Quality.VALID
        if quality is not Quality.VALID:
            value = None
        return Measurement(
            signal_id=signal_id,
            value=value,
            unit=sig.unit,
            kind=self._kind(),
            quality=quality,
            quality_reasons=reasons,
            evidence=sig.evidence,
            ecu_id=ex.ecu_id,
            query_id=query.id,
            exchange_seq=ex.seq,
            sweep_id=sweep_id,
            freshness_deadline_ms=sig.freshness_ms,
            timestamps=ex.timestamps,
            provenance=self._prov.model_copy(update={"epoch": ex.epoch}),
        )

    def _expected_responder(self, query: QueryDefinition) -> str | None:
        if query.ecu == FUNCTIONAL:
            return None  # any ECU may answer a functional request; attribution is by responder id
        try:
            rid = self.profile.ecu(query.ecu).response_id
        except KeyError:
            return None
        return rid.upper() if rid else None

    def normalize(self, ex: Exchange) -> Normalized:
        query = self.profile.query(ex.query_id)
        out = Normalized()

        if ex.status is ExchangeStatus.DISCONNECTED:
            # Absence is handled by the session coordinator (epoch close + stale).
            return out

        payload = bytes.fromhex(ex.response_payload) if ex.response_payload else b""
        common: list[str] = []
        if ex.status in (ExchangeStatus.NO_DATA, ExchangeStatus.TIMEOUT, ExchangeStatus.ADAPTER_ERROR):
            common.append(f"no_response: {ex.status.value}" + (f" ({ex.detail})" if ex.detail else ""))
        elif ex.status is ExchangeStatus.NEGATIVE_RESPONSE:
            common.append(f"negative_response: {ex.response_payload}")
        else:
            if ex.status is ExchangeStatus.TRUNCATED:
                common.append("transport_reported_truncation")
            if not ex.response_payload.startswith(query.response_prefix):
                common.append(f"unexpected_response_prefix: {ex.response_payload[: len(query.response_prefix)]}")
            expected = self._expected_responder(query)
            if expected and ex.responder_id and ex.responder_id.upper() != expected:
                # Only the adapter's receive filter would otherwise stop another
                # ECU's answer being attributed to this one.
                common.append(f"unexpected_responder: {ex.responder_id} (expected {expected})")

        if query.codec != "signals":
            out.reports.append(self._report(ex, query, payload, common))
            return out

        no_payload = ex.status in (
            ExchangeStatus.NO_DATA,
            ExchangeStatus.TIMEOUT,
            ExchangeStatus.ADAPTER_ERROR,
            ExchangeStatus.NEGATIVE_RESPONSE,
        )
        prefix_bad = any(r.startswith("unexpected_") for r in common)

        for sig in query.signals:
            if isinstance(sig.decoder, BlockArrayDecoder):
                out.sweep, block_measurements = self._sweep(ex, query, sig, payload, common, no_payload or prefix_bad)
                out.measurements.extend(block_measurements)
                continue
            assert isinstance(sig.decoder, ScalarDecoder)
            if no_payload:
                out.measurements.append(
                    self._measurement(ex, query, sig, sig.id, None, tuple(common), Quality.MISSING)
                )
                continue
            if prefix_bad:
                out.measurements.append(
                    self._measurement(ex, query, sig, sig.id, None, tuple(common), Quality.INVALID)
                )
                continue
            decoded = decode_scalar(payload, sig.decoder)
            reasons = tuple(([decoded.reason] if decoded.reason else []) + common)
            quality = None
            if not decoded.reason and common:
                # Value decoded but the transport flagged the frame: do not trust it.
                quality = Quality.INVALID
            out.measurements.append(self._measurement(ex, query, sig, sig.id, decoded, reasons, quality))
        return out

    def _sweep(
        self,
        ex: Exchange,
        query: QueryDefinition,
        sig: SignalDefinition,
        payload: bytes,
        common: list[str],
        unusable: bool,
    ) -> tuple[BatterySweep, list[Measurement]]:
        dec = sig.decoder
        assert isinstance(dec, BlockArrayDecoder)
        topology = self.profile.topology.battery
        assert topology is not None
        expected = topology.block_count
        sweep_id = f"{self._prov.session_id}:{ex.epoch}:{ex.seq}"
        span_ms = (ex.timestamps.response_completed_monotonic_ns - ex.timestamps.request_started_monotonic_ns) / 1e6
        atomicity = "synthetic_scenario" if self._prov.origin_mode is SourceMode.SIMULATION else "single_response"

        def sweep(**kw) -> BatterySweep:
            return BatterySweep(
                sweep_id=sweep_id,
                exchange_seq=ex.seq,
                expected_blocks=expected,
                span_ms=span_ms,
                source_atomicity=atomicity,
                timestamps=ex.timestamps,
                provenance=self._prov.model_copy(update={"epoch": ex.epoch}),
                **kw,
            )

        all_positions = tuple(range(1, expected + 1))
        if unusable:
            quality = Quality.MISSING if not any(r.startswith("unexpected") for r in common) else Quality.INVALID
            return (
                sweep(
                    received_blocks=0,
                    missing_positions=all_positions,
                    complete=False,
                    quality=quality,
                    quality_reasons=tuple(common),
                ),
                [],
            )

        arr = decode_block_array(payload, dec)
        if arr.declared_count != expected:
            # Positions cannot be trusted; emit no per-block values at all.
            reason = (
                f"topology_mismatch: expected {expected} blocks, response declares {arr.declared_count}"
                if arr.declared_count is not None
                else arr.reason or "no_block_count"
            )
            return (
                sweep(
                    declared_blocks=arr.declared_count,
                    received_blocks=0,
                    missing_positions=all_positions,
                    complete=False,
                    quality=Quality.INVALID,
                    quality_reasons=(reason, *common),
                ),
                [],
            )

        measurements: list[Measurement] = []
        missing: list[int] = []
        block_reasons: list[str] = []
        sweep_flagged = bool(common) or arr.reason is not None
        for n, item in enumerate(arr.items, start=1):
            signal_id = dec.signal_id_template.format(n=n)
            reasons = tuple(([item.reason] if item.reason else []) + common + ([arr.reason] if arr.reason else []))
            quality = None
            if item.reason is None and sweep_flagged:
                quality = Quality.INVALID
            m = self._measurement(ex, query, sig, signal_id, item, reasons, quality, sweep_id)
            measurements.append(m)
            if m.quality is not Quality.VALID:
                missing.append(n)
                block_reasons.append(f"block_{n:02d}: {m.quality_reasons[0]}")

        received = expected - len(missing)
        complete = not missing
        reasons: list[str] = []
        if complete:
            quality = Quality.VALID
        else:
            quality = Quality.INCOMPLETE if received else Quality.INVALID
            reasons.extend(common)
            if arr.reason:
                reasons.append(arr.reason)
            reasons.extend(block_reasons)
        if span_ms > MAX_COHERENT_SWEEP_SPAN_MS:
            reasons.append(f"time_skewed: span {span_ms:.0f} ms exceeds {MAX_COHERENT_SWEEP_SPAN_MS:.0f} ms")
        return (
            sweep(
                declared_blocks=arr.declared_count,
                received_blocks=received,
                missing_positions=tuple(missing),
                complete=complete,
                quality=quality,
                quality_reasons=tuple(dict.fromkeys(reasons)),
            ),
            measurements,
        )

    def _report(self, ex: Exchange, query: QueryDefinition, payload: bytes, common: list[str]):
        base = dict(
            query_id=query.id,
            exchange_seq=ex.seq,
            ecu_id=ex.ecu_id,
            responder_id=ex.responder_id,
            timestamps=ex.timestamps,
            provenance=self._prov.model_copy(update={"epoch": ex.epoch}),
        )
        no_reply = ex.status in (ExchangeStatus.NO_DATA, ExchangeStatus.TIMEOUT, ExchangeStatus.ADAPTER_ERROR)
        bad = (Quality.MISSING if no_reply else Quality.INVALID) if common else None
        request = bytes.fromhex(query.request_payload)

        def invalid(cls, reason: str, **kw):
            return cls(quality=Quality.INVALID, quality_reasons=(reason,), **kw, **base)

        if query.codec == "obd_dtcs":
            kind = DTC_SERVICES[request[0]]
            if bad:
                return DtcReport(service=kind, quality=bad, quality_reasons=tuple(common), **base)
            try:
                parsed = parse_dtc_response(payload)
            except ValueError as e:
                return invalid(DtcReport, str(e), service=kind)
            if parsed.problem:
                return invalid(DtcReport, parsed.problem, service=kind, declared_count=parsed.declared_count)
            return DtcReport(service=kind, codes=parsed.codes, declared_count=parsed.declared_count,
                             quality=Quality.VALID, **base)
        if query.codec == "obd_supported_pids":
            pid_base = request[1]
            if bad:
                return SupportedPidReport(base=pid_base, quality=bad, quality_reasons=tuple(common), **base)
            try:
                got_base, pids = parse_supported_pids(payload)
            except ValueError as e:
                return invalid(SupportedPidReport, str(e), base=pid_base)
            return SupportedPidReport(base=got_base, pids=pids, quality=Quality.VALID, **base)
        if query.codec == "obd_monitor_status":
            if bad:
                return MonitorStatusReport(quality=bad, quality_reasons=tuple(common), **base)
            try:
                st = parse_monitor_status(payload)
            except ValueError as e:
                return invalid(MonitorStatusReport, str(e))
            return MonitorStatusReport(
                mil_on=st.mil_on, dtc_count=st.dtc_count, ignition=st.ignition,
                monitors=tuple(Monitor(name=n, supported=sup, complete=c) for n, sup, c in st.monitors),
                quality=Quality.VALID, **base,
            )
        kind = "vin" if query.codec == "obd_vin" else "calibration_id"
        if bad:
            return IdentityReport(kind=kind, quality=bad, quality_reasons=tuple(common), **base)
        try:
            values = (parse_vin(payload),) if kind == "vin" else parse_calibration_ids(payload)
        except ValueError as e:
            return invalid(IdentityReport, str(e), kind=kind)
        return IdentityReport(kind=kind, values=values, quality=Quality.VALID, **base)
