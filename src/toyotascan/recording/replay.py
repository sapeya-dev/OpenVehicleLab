"""Deterministic re-normalization of recorded exchanges.

This is the decoding core that B08 replay will build on. It reads recorded
exchanges and runs them through the same normalizer. There is deliberately
no transport here: replay cannot instantiate an adapter or send anything.
"""

from __future__ import annotations

from toyotascan.contracts import Exchange, Provenance, SourceMode, VehicleProfile
from toyotascan.pipeline import DECODER_VERSION, Normalized, Normalizer

from .session_file import SessionRecording


class ProfileMismatch(ValueError):
    pass


def renormalize(
    recording: SessionRecording,
    profile: VehicleProfile,
    *,
    as_replay: bool = True,
) -> list[Normalized]:
    """Re-decode every recorded exchange.

    With ``as_replay=False`` provenance matches the original acquisition, so a
    deterministic pipeline reproduces the recorded measurements exactly.
    """
    h = recording.header
    if profile.profile_hash != h.profile_hash:
        raise ProfileMismatch(
            f"recording used profile {h.profile_id} {h.profile_hash}; given {profile.profile_id} {profile.profile_hash}"
        )
    prov = Provenance(
        session_id=h.session_id,
        source_mode=SourceMode.REPLAY if as_replay else h.source_mode,
        origin_mode=h.source_mode,
        epoch=1,
        profile_id=h.profile_id,
        profile_hash=h.profile_hash,
        decoder_version=DECODER_VERSION,
        adapter=h.adapter.identity,
    )
    normalizer = Normalizer(profile, prov)
    return [normalizer.normalize(r) for r in recording.records if isinstance(r, Exchange)]


class ReplaySession:
    """Replays a recorded session through the current decoders.

    Recorded exchanges are re-normalized (so decoder changes are visible),
    recorded events (connection, epoch, freshness, scans) are re-emitted as
    recorded, and derived records stored in the file are not trusted or
    re-emitted. Order and epochs follow the recording; gaps stay gaps.

    There is no transport and no way to construct one from here.
    """

    def __init__(self, recording: SessionRecording, profile: VehicleProfile, rules=None):
        """``rules``: an ``analysis.rules.RuleEngine`` re-evaluated over the
        replayed records (recorded findings are not trusted)."""
        self.rules = rules
        self.recording = recording
        self.profile = profile
        h = recording.header
        if profile.profile_hash != h.profile_hash:
            raise ProfileMismatch(
                f"recording used profile {h.profile_id} {h.profile_hash}; given {profile.profile_id} {profile.profile_hash}"
            )
        self.session_id = h.session_id
        self._normalizer = Normalizer(
            profile,
            Provenance(
                session_id=h.session_id,
                source_mode=SourceMode.REPLAY,
                origin_mode=h.source_mode,
                epoch=1,
                profile_id=h.profile_id,
                profile_hash=h.profile_hash,
                decoder_version=DECODER_VERSION,
                adapter=h.adapter.identity,
            ),
        )
        self.stopped = False

    def timeline(self):
        """Yield ``(monotonic_ns, record)`` in recorded order."""
        from toyotascan.contracts import SessionEvent

        for rec in self.recording.records:
            if isinstance(rec, Exchange):
                t = rec.timestamps.response_completed_monotonic_ns
                yield t, rec
                for derived in self._normalizer.normalize(rec).records():
                    yield t, derived
                    yield from self._findings(t, derived)
            elif isinstance(rec, SessionEvent):
                yield rec.monotonic_ns, rec
                yield from self._findings(rec.monotonic_ns, rec)

    def _findings(self, t, rec):
        if self.rules is not None:
            for f in self.rules.observe(rec):
                yield t, f

    def run(self, sinks, clock=None) -> int:
        """Emit the timeline to ``sinks``. With a (paced) clock, wait for each
        record's recorded time. Returns the number of records emitted."""
        n = 0
        for t, rec in self.timeline():
            if self.stopped:
                break
            if clock is not None:
                clock.sleep_until(t)
                if self.stopped:
                    break
            for sink in sinks:
                sink(rec)
            n += 1
        return n

    def stop(self) -> None:
        self.stopped = True
