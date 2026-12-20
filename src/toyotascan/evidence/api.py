"""Recorded-evidence routes. Authentication is supplied by the application's guard."""
from pathlib import Path
from typing import Literal

from fastapi import HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from . import derive_trip, write_sidecar
from .cases import CaseStore, WindowSpec, make_case
from .timeline import split_segments, held, battery_series
from .trip import read_evidence
from .engine_records import EngineInvestigation, EngineScope
from .events import EventStore, case_event_links, event_evidence, validate_case_link
from .battery_records import BatteryScope, BatteryInvestigation, BatteryCaseEvidence
from .battery_store import BatteryStore, make_battery_case
from toyotascan.session.events import digest


class CaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sessions: list[str] = Field(min_length=1, max_length=50)
    title: str = Field(min_length=1, max_length=160)
    complaint: str = Field(min_length=1, max_length=2000)
    hypothesis: str = Field(default="", max_length=2000)
    next_test: str = Field(default="", max_length=2000)
    windows: list[WindowSpec] = Field(min_length=2, max_length=2)
    events: dict[Literal["symptom", "comparison"], str] = Field(default_factory=dict, max_length=2)


class EventMarkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(default="Manual event", min_length=1, max_length=120)


class BatteryAttachRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


def install_routes(app, hub, recording):
    from .longitudinal_api import install_longitudinal_routes
    from .longitudinal_store import HistoryStore
    from .maintenance_api import install_maintenance_routes
    from .investigation_api import install_investigation_routes
    history = HistoryStore(hub.sessions_dir)
    install_longitudinal_routes(app, hub, recording, history_store=history)
    install_maintenance_routes(app, hub, recording, history_store=history)
    install_investigation_routes(app, hub, recording, history_store=history)
    store = CaseStore(hub.sessions_dir / "cases")
    event_store = EventStore(hub.sessions_dir)
    battery_store = BatteryStore(hub.sessions_dir)

    @app.get("/api/v1/sessions/{session_id}/engine-investigation", response_model=EngineInvestigation)
    def engine_investigation(session_id: str, connection_epoch: int = Query(ge=1),
                             start_ns: int = Query(ge=0), end_ns: int = Query(gt=0),
                             expected_sha256: str = Query(pattern=r"^[a-f0-9]{64}$")):
        from .engine import investigate_engine
        current = hub.current
        if current is not None and current.id == session_id and current.active:
            raise HTTPException(409, "stop the recording before engine analysis")
        try:
            scope = EngineScope(session_id=session_id, connection_epoch=connection_epoch,
                                start_ns=start_ns, end_ns=end_ns)
            return investigate_engine(hub.session_path(session_id), scope, expected_sha256)
        except (KeyError, FileNotFoundError):
            raise HTTPException(404, "recording no longer available") from None
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from None
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.get("/api/v1/sessions/{session_id}/battery-investigation", response_model=BatteryInvestigation)
    def battery_investigation(session_id: str, connection_epoch: int = Query(ge=1),
                              start_ns: int | None = Query(None, ge=0), end_ns: int | None = Query(None, ge=0),
                              expected_sha256: str | None = Query(None, pattern=r"^[a-f0-9]{64}$"),
                              max_intervals: int = Query(2000, ge=1, le=4000)):
        from .battery import investigate_battery
        recording(session_id)
        if (start_ns is None) != (end_ns is None):
            raise HTTPException(422, "specify both battery scope bounds or neither")
        path = hub.session_path(session_id)
        try:
            # Resolve defaults from the same bound snapshot the engine must read.
            rec, sha = read_evidence(path, expected_sha256)
            segment = next((s for s in split_segments(session_id, rec.records) if s.epoch == connection_epoch), None)
            if segment is None:
                raise ValueError("no such connection epoch")
            scope = BatteryScope(session_id=session_id, connection_epoch=connection_epoch,
                                 start_ns=segment.start_ns if start_ns is None else start_ns,
                                 end_ns=segment.end_ns if end_ns is None else end_ns)
            return investigate_battery(path, scope, sha, max_intervals=max_intervals)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.post("/api/v1/cases/{case_id}/battery-investigation", response_model=BatteryCaseEvidence, status_code=201)
    def attach_battery(case_id: str, body: BatteryAttachRequest):
        try:
            case = store.read(case_id)
            paths = {}
            for window in case.windows:
                sid = window.spec.session_id
                recording(sid)
                paths[sid] = hub.session_path(sid)
            result = make_battery_case(case, paths)
            with history._lock():
                battery_store.save(case, result)
            return result
        except FileNotFoundError:
            raise HTTPException(404, "no such case") from None
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.get("/api/v1/cases/{case_id}/battery-investigation")
    def case_battery(case_id: str):
        try:
            case = store.read(case_id)
            return {"analyses": [e.model_dump(mode="json") for e in battery_store.read(case)]}
        except FileNotFoundError:
            raise HTTPException(404, "no such case") from None
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.get("/api/v1/sessions/{session_id}/capture-status")
    def capture_status(session_id: str):
        try:
            with hub.acquisition_operation(session_id) as session:
                return {"session_id": session_id, "capture": session.capture_status(),
                        "events": session.event_capture.status()}
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from None

    @app.post("/api/v1/sessions/{session_id}/events", status_code=201)
    def mark_event(session_id: str, body: EventMarkRequest):
        try:
            with hub.acquisition_operation(session_id) as session:
                if hub.current.path is None:
                    raise RuntimeError("event capture requires recording to preserve evidence")
                return session.mark_event(body.label)
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from None
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.post("/api/v1/cases", status_code=201)
    def create_case(body: CaseRequest):
        for sid in body.sessions:
            recording(sid)
        paths = {sid: hub.session_path(sid) for sid in body.sessions}
        if any(w.session_id not in paths for w in body.windows):
            raise HTTPException(422, "window session must be among selected recordings")
        try:
            man = derive_trip(list(paths.values()))
            case = make_case(man, paths, body.windows, title=body.title, complaint=body.complaint,
                             hypothesis=body.hypothesis, next_test=body.next_test)
            links = case_event_links(case, paths, body.events)
            write_sidecar(man, hub.sessions_dir / "derived")
            with history._lock():
                store.save(case)
                for link in links:
                    event_store.save_link(link)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        return case.model_dump(mode="json")

    @app.get("/api/v1/cases")
    def list_cases():
        try:
            return {"cases": store.list()}
        except ValueError as e:
            raise HTTPException(409, f"case integrity check failed: {e}") from None

    @app.get("/api/v1/cases/{case_id}")
    def get_case(case_id: str):
        try:
            return store.read(case_id).model_dump(mode="json")
        except FileNotFoundError:
            raise HTTPException(404, "no such case") from None
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.get("/api/v1/cases/{case_id}/events")
    def case_events(case_id: str):
        try:
            case = store.read(case_id)
            links = event_store.links(case_id)
            for link in links:
                validate_case_link(case, link)
            return {"links": [link.model_dump(mode="json") for link in links]}
        except FileNotFoundError:
            raise HTTPException(404, "no such case") from None
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.get("/api/v1/sessions/{session_id}/events")
    def session_events(session_id: str):
        # A running/replay source is read under its own lock; raw SHA is supplied
        # only after the file is closed. Replay retains original event markers.
        rs = hub.current
        if rs is not None and rs.id == session_id and rs.mode == "replay":
            try:
                return {"mode": "replay", "pending": [], "events": [
                    e.model_dump(mode="json") for e in event_evidence(hub.session_path(rs.detail["source_session"]))]}
            except ValueError as e:
                raise HTTPException(422, str(e)) from None
        if rs is not None and rs.id == session_id and rs.active:
            try:
                with hub.acquisition_operation(session_id) as session:
                    state = session.event_capture.status()
                    state["events"] = [{"window": w, "raw_sha256": None, "raw_integrity": "recording",
                                        "event_sha256": digest(w), "health_claim_allowed": False}
                                       for w in state["events"]]
                    return {"mode": "simulation", **state}
            except RuntimeError as e:
                raise HTTPException(409, str(e)) from None
        recording(session_id)
        try:
            events = event_evidence(hub.session_path(session_id))
            for event in events:
                event_store.save_event(event)
            return {"mode": "recorded", "pending": [], "events": [e.model_dump(mode="json") for e in events]}
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.get("/api/v1/sessions/{session_id}/drive-series")
    def drive_series(session_id: str, max_points: int = Query(1200, ge=200, le=5000)):
        recording(session_id)
        path: Path = hub.session_path(session_id)
        try:
            man = derive_trip([path])  # validate input integrity, identity and units before plotting
            rec, _ = read_evidence(path, man.raw[0].sha256)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        data = []
        for seg in split_segments(session_id, rec.records):
            signals = {sid: held(seg.samples.get(sid, []), seg) for sid in (
                "engine.coolant_temperature", "engine.speed_rpm", "vehicle.speed_kph",
                "hv_battery.current", "hv_battery.soc", "hybrid.ready")}
            signals["battery.spread"] = battery_series(seg, "spread")
            for sid, pieces in signals.items():
                # Consecutive piece endpoints give a faithful step trace. Gap markers are
                # retained even when extrema buckets reduce display density.
                points = []
                for i, p in enumerate(pieces):
                    if i and p.t0 > pieces[i - 1].t1:
                        points.append([(pieces[i - 1].t1 + p.t0) / 2e9, None])
                    points.append([p.t0 / 1e9, p.value])
                    points.append([p.t1 / 1e9, p.value])
                if len(points) > max_points:
                    width = max(1, (len(points) + max_points // 4 - 1) // (max_points // 4))
                    reduced = []
                    for n in range(0, len(points), width):
                        bucket = points[n:n + width]
                        valid = [i for i, point in enumerate(bucket) if point[1] is not None]
                        keep = {0, len(bucket) - 1, *(i for i, point in enumerate(bucket) if point[1] is None)}
                        if valid:
                            keep.update((min(valid, key=lambda i: bucket[i][1]), max(valid, key=lambda i: bucket[i][1])))
                        reduced.extend(bucket[i] for i in sorted(keep))
                    points = reduced
                data.append({"signal_id": sid, "connection_epoch": seg.epoch, "points": points})
        return {"session_id": session_id, "raw_sha256": man.raw[0].sha256, "series": data,
                "note": "Display reduction preserves extrema and gaps; calculations use original eligible intervals."}
