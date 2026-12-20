"""Deterministic simulation sessions (direct or ELM-framed)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Literal

from toyotascan.contracts import SourceMode, VehicleProfile
from toyotascan.diagnostics.clock import VirtualClock
from toyotascan.diagnostics.scheduler import QueryScheduler
from toyotascan.pipeline import DECODER_VERSION
from toyotascan.recording import (
    AdapterInfo,
    PrivacyInfo,
    SessionHeader,
    SessionWriter,
    SimulatorInfo,
    VehicleInfo,
)
from toyotascan.simulator import SIMULATOR_VERSION, Scenario, SimulatedTransport

from .coordinator import DEFAULT_WALL_ORIGIN, AcquisitionSession, SessionSummary

Framing = Literal["direct", "elm"]


def build_transport(scenario: Scenario, seed: int, clock, framing: Framing):
    sim = SimulatedTransport(scenario, seed, clock)
    if framing == "direct":
        return sim
    from toyotascan.diagnostics.elm import ElmTransport
    from toyotascan.simulator.elm_emulator import ElmEmulator, EmulatorStream

    emulator = ElmEmulator(sim, seed=seed)
    return ElmTransport(EmulatorStream(emulator), clock)


class SimulationSession(AcquisitionSession):
    def __init__(
        self,
        profile: VehicleProfile,
        scenario: Scenario,
        *,
        seed: int = 1,
        session_id: str | None = None,
        wall_origin: datetime = DEFAULT_WALL_ORIGIN,
        framing: Framing = "direct",
        clock=None,
        rules: bool = True,
    ):
        from toyotascan.analysis.rules import DEFAULT_RULES, RuleEngine, load_rules

        clock = clock or VirtualClock()
        self.scenario = scenario
        self.seed = seed
        self.framing = framing
        super().__init__(
            profile,
            build_transport(scenario, seed, clock, framing),
            clock,
            mode=SourceMode.SIMULATION,
            session_id=session_id or f"sim-{scenario.name}-{seed}" + ("-elm" if framing == "elm" else ""),
            wall_origin=wall_origin,
            # The simulator's own latency model is known, so start from it
            # instead of the conservative live default.
            scheduler=QueryScheduler(profile, initial_tx_ms=50.0),
            rules=RuleEngine(load_rules(DEFAULT_RULES), profile.profile_id) if rules else None,
        )

    @property
    def simulated(self) -> SimulatedTransport:
        t = self.transport
        return t if isinstance(t, SimulatedTransport) else t.stream.emulator.sim

    def header(self) -> SessionHeader:
        return SessionHeader(
            session_id=self.session_id,
            source_mode=SourceMode.SIMULATION,
            created_utc=self.wall(0),
            wall_clock_origin_utc=self.wall(0),
            profile_id=self.profile.profile_id,
            profile_version=self.profile.profile_version,
            profile_hash=self.profile.profile_hash,
            decoder_version=DECODER_VERSION,
            adapter=AdapterInfo(kind=f"simulated-{self.framing}", identity=self.transport.capabilities.identity),
            simulator=SimulatorInfo(scenario=self.scenario.name, seed=self.seed, version=SIMULATOR_VERSION),
            vehicle=VehicleInfo(pseudonym="synthetic-vehicle", synthetic=True),
            privacy=PrivacyInfo(contains_vin=False),
        )

    def run(self, duration_s: float, writer: SessionWriter | None = None, scans: dict[float, list[str]] | None = None) -> SessionSummary:
        """Run for ``duration_s`` of virtual time. ``scans`` maps a time (s) to
        on-demand query ids requested at that moment."""
        summary = SessionSummary(self.session_id, self.scenario.name, duration_s)
        if writer is not None:
            self.sinks.append(writer.write)
        self.sinks.append(summary.observe)
        self.start(f"scenario={self.scenario.name} seed={self.seed} framing={self.framing}")
        end_ns = int(duration_s * 1e9)
        for at_s, qids in sorted((scans or {}).items()):
            self.run_until(int(at_s * 1e9))
            if self.epoch_open:
                self.request_scan(qids)
        self.run_until(end_ns)
        self.stop("duration reached")
        summary.epochs = self.epoch
        summary.transport_sends = len(self.simulated.sent_requests)
        return summary


def run_to_file(
    profile: VehicleProfile,
    scenario: Scenario,
    out: str | Path,
    *,
    duration_s: float | None = None,
    seed: int = 1,
    framing: Framing = "direct",
    scans: dict[float, list[str]] | None = None,
) -> SessionSummary:
    session = SimulationSession(profile, scenario, seed=seed, framing=framing)
    with SessionWriter(out, session.header()) as writer:
        return session.run(duration_s or scenario.default_duration_s, writer, scans)
