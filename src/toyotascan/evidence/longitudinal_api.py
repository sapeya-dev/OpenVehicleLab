"""Authenticated, recorded-only AR10 APIs; never issue acquisition commands."""
from datetime import datetime, timezone

from fastapi import HTTPException

from toyotascan.api.live import read_header

from .battery import investigate_battery
from .longitudinal_records import (
    AcceptedBaseline, HistoryBaselineRequest, HistoryCatalogue, HistoryComparison,
    HistoryComparisonRequest, HistoryIndex, HistoryPartition, HistoryPartitionRequest,
)
from .longitudinal_store import (
    LIMITATIONS, HistoryStore, inspect_source, make_history_window, source_candidates,
)
from .trip import configuration_of

PREFIX = "/api/v1/drive-history"


def _now():
    return datetime.now(timezone.utc).isoformat()


def install_longitudinal_routes(app, hub, recording, *, history_store=None):
    store = history_store or HistoryStore(hub.sessions_dir)

    def recorded_source(session_id):
        current = hub.current
        if (current is not None and current.active and current.mode == "replay"
                and current.detail.get("source_session") == session_id):
            raise HTTPException(409, "source recording is being replayed; stop replay before history analysis")
        return recording(session_id)

    def path_for(selection):
        recorded_source(selection.scope.session_id)
        return hub.session_path(selection.scope.session_id)

    @app.get(PREFIX + "/catalogue", response_model=HistoryCatalogue)
    def catalogue():
        candidates, excluded = [], {}
        try:
            partitions = store.partitions()
            for path in sorted(hub.sessions_dir.glob("*.jsonl*")):
                if not path.name.endswith((".jsonl", ".jsonl.gz")):
                    continue
                try:
                    current = hub.current
                    if current is not None and current.active and current.path == path:
                        recorded_source(current.id)  # also identifies a still-buffered header
                    header = read_header(path)
                    if header is None:
                        raise ValueError("recording has no readable header")
                    recorded_source(header.session_id)
                    candidates.extend(source_candidates(path, store))
                except HTTPException as e:
                    excluded[path.name] = str(e.detail)
                except (ValueError, OSError, RuntimeError, KeyError) as e:
                    excluded[path.name] = str(e)
            return HistoryCatalogue(candidates=tuple(sorted(candidates, key=lambda c: (
                int(c.recording_start_utc_ns), c.source.session_id, c.scope.connection_epoch))),
                excluded=excluded, partitions=partitions, limitations=LIMITATIONS)
        except (ValueError, OSError) as e:
            raise HTTPException(422, str(e)) from None

    @app.get(PREFIX, response_model=HistoryIndex)
    def index():
        try:
            return store.index()
        except (ValueError, OSError) as e:
            raise HTTPException(422, str(e)) from None

    @app.post(PREFIX + "/partitions", response_model=HistoryPartition, status_code=201)
    def declare_partition(body: HistoryPartitionRequest):
        try:
            path = path_for(body.anchor)
            snapshot = inspect_source(path, body.anchor.expected_sha256)
            investigate_battery(path, body.anchor.scope, snapshot.sha256, max_intervals=1)
            result = HistoryPartition(configuration=configuration_of(snapshot.recording), label=body.label,
                                      declared_by=body.declared_by, rationale=body.rationale, created_utc=_now())
            store.save_partition(result)
            return result
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.post(PREFIX + "/baselines", response_model=AcceptedBaseline, status_code=201)
    def accept_references(body: HistoryBaselineRequest):
        from .longitudinal import accept_baseline
        try:
            partition = store.read_partition(body.partition_id)
            windows = tuple(make_history_window(path_for(s), s, partition) for s in body.references)
            result = accept_baseline(partition, windows, title=body.title, accepted_by=body.accepted_by,
                                     rationale=body.rationale, accepted_utc=_now())
            store.save_baseline(result)
            return result
        except FileNotFoundError:
            raise HTTPException(404, "no such history partition") from None
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.get(PREFIX + "/baselines/{baseline_id}", response_model=AcceptedBaseline)
    def baseline(baseline_id: str):
        try:
            return store.read_baseline(baseline_id)
        except FileNotFoundError:
            raise HTTPException(404, "no such saved baseline or linked declaration") from None
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.post(PREFIX + "/baselines/{baseline_id}/comparisons", response_model=HistoryComparison, status_code=201)
    def compare(baseline_id: str, body: HistoryComparisonRequest):
        from .longitudinal import compare_history
        try:
            baseline = store.read_baseline(baseline_id)
            if body.partition_id != baseline.partition.partition_id:
                raise ValueError("target manual partition differs from the accepted reference")
            windows = tuple(make_history_window(path_for(s), s, baseline.partition) for s in body.targets)
            result = compare_history(baseline, windows, title=body.title, created_by=body.created_by, created_utc=_now())
            store.save_comparison(result)
            return result
        except FileNotFoundError:
            raise HTTPException(404, "no such saved baseline or linked declaration") from None
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.get(PREFIX + "/comparisons/{comparison_id}", response_model=HistoryComparison)
    def comparison(comparison_id: str):
        try:
            return store.read_comparison(comparison_id)
        except FileNotFoundError:
            raise HTTPException(404, "no such saved comparison or linked evidence") from None
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
