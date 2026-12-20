"""B09: local API and live stream.

Security model (docs/04-architecture.md, "Local security"):

* binds to loopback by default (see ``serve``);
* every ``/api`` request needs the per-process session token, either as
  ``X-ToyotaScan-Token`` / ``Authorization: Bearer`` or, for WebSockets
  (browsers cannot set headers there), a ``token`` query parameter;
* the ``Host`` header must be an allowed local name and any ``Origin`` an
  allowed origin, which blocks DNS-rebinding and cross-site requests from
  other web pages;
* there is no raw adapter or vehicle request route. Scans name reviewed
  profile queries only and still pass the request policy.
"""

from __future__ import annotations

import asyncio
import contextlib
import gzip
import hmac
import os
import secrets
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field

from toyotascan import __version__
from toyotascan.contracts import VehicleProfile, load_profile
from toyotascan.policy import PolicyDenied
from toyotascan.simulator import SCENARIOS

from toyotascan.evidence.monitor import FileMonitor
from toyotascan.evidence.monitor_records import VehicleMonitor
from toyotascan.evidence.vehicle_records import RecordedVehicleSnapshot
from toyotascan.evidence.vehicle_snapshot import read_snapshot

from .live import Hub

TOKEN_HEADER = "x-toyotascan-token"


class PlanRequest(BaseModel):
    plan_id: str = Field(max_length=80)


class BoostRequest(BaseModel):
    group: str = Field(max_length=60)
    rate_hz: float = Field(gt=0, le=20)
    duration_s: float = Field(gt=0, le=600)


class SimulationRequest(BaseModel):
    mode: Literal["simulation"] = "simulation"
    scenario: str = "normal"
    seed: int = 1
    speed: float = Field(default=1.0, gt=0, le=100)
    framing: Literal["direct", "elm"] | None = None
    """None: ELM framing for scenarios with ELM faults, otherwise direct."""
    duration_s: float | None = Field(default=None, gt=0, le=86400)
    record: bool = True


class ReplayRequest(BaseModel):
    mode: Literal["replay"]
    source_session: str
    speed: float = Field(default=1.0, gt=0, le=100)


class BookmarkRequest(BaseModel):
    t_ns: int = Field(ge=0)
    label: str = Field(min_length=1, max_length=120)
    note: str | None = Field(default=None, max_length=2000)


class ScanRequest(BaseModel):
    preset: Literal["dtc", "supported_pids"] | None = None
    queries: list[str] = Field(default_factory=list, max_length=16)


def create_app(
    profile: VehicleProfile | str | Path,
    sessions_dir: str | Path = "sessions",
    *,
    token: str | None = None,
    port: int = 8765,
    allowed_hosts: tuple[str, ...] = (),
    allowed_origins: tuple[str, ...] = (),
) -> FastAPI:
    if not isinstance(profile, VehicleProfile):
        profile = load_profile(profile)
    token = token or secrets.token_urlsafe(24)
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}", "127.0.0.1", "localhost", *allowed_hosts}
    origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}", *allowed_origins}
    hub = Hub(profile, Path(sessions_dir))

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        task = asyncio.create_task(hub.flush_loop())
        try:
            yield
        finally:
            task.cancel()
            hub.shutdown()

    app = FastAPI(title="ToyotaScan local API", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None)
    app.state.hub = hub
    app.state.token = token

    def _token_ok(presented: str | None) -> bool:
        return presented is not None and hmac.compare_digest(presented.encode(), token.encode())

    def _origin_ok(host: str | None, origin: str | None) -> bool:
        return host in hosts and (origin is None or origin in origins)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if not _origin_ok(request.headers.get("host"), request.headers.get("origin")):
            return JSONResponse({"detail": "host or origin not allowed"}, status_code=403)
        if request.url.path.startswith("/api/"):
            presented = request.headers.get(TOKEN_HEADER)
            auth = request.headers.get("authorization", "")
            if presented is None and auth.lower().startswith("bearer "):
                presented = auth[7:]
            if not _token_ok(presented):
                return JSONResponse({"detail": "missing or invalid session token"}, status_code=401)
        response = await call_next(request)
        if not request.url.path.startswith("/assets/"):
            # The API and the page (which carries the token) are never cached; hashed assets set their own policy.
            response.headers["Cache-Control"] = "no-store"
        return response

    # -- read endpoints --------------------------------------------------------
    @app.get("/api/v1/status")
    def status():
        return {"version": __version__, **hub.status()}

    @app.get("/api/v1/signals")
    def signals():
        return {"signals": hub.signal_catalog}

    folder = os.environ.get("TOYOTASCAN_MONITOR_DIR")
    monitor = FileMonitor(Path(folder), Path(sessions_dir)) if folder else None

    @app.get("/api/v1/vehicle-monitor", response_model=VehicleMonitor)
    def vehicle_monitor(request: Request):
        if request.query_params:
            raise HTTPException(400, "This view accepts no inputs")
        if monitor is None:
            raise HTTPException(404, "No recording directory configured")
        try:
            return monitor.read()
        except (ValueError, OSError, RuntimeError, OverflowError, TypeError):
            raise HTTPException(409, "Recording unavailable or incompatible") from None

    capture = os.environ.get("TOYOTASCAN_VEHICLE_CAPTURE")
    digest = os.environ.get("TOYOTASCAN_VEHICLE_SHA256")

    @app.get("/api/v1/vehicle-readings", response_model=RecordedVehicleSnapshot)
    def vehicle_readings(request: Request):
        if request.query_params:
            raise HTTPException(400, "This view accepts no inputs")
        if not capture and not digest:
            raise HTTPException(404, "No recorded vehicle capture configured")
        try:
            return read_snapshot(Path(capture or ""), digest or "", Path(sessions_dir))
        except (ValueError, OSError, RuntimeError, OverflowError):
            raise HTTPException(409, "The recorded vehicle capture could not be verified") from None

    @app.get("/api/v1/capabilities")
    def capabilities():
        simulation = profile.kind.value == "simulation"
        systems: dict[str, list[str]] = {}
        for s in hub.signal_catalog:
            systems.setdefault(s["system"], []).append(s["id"])
        return {
            "profile_kind": profile.kind.value,
            "vehicle_evidence": "none: simulation profile" if simulation else "per signal",
            "systems": systems,
            "scans": [{"query_id": q.id, "codec": q.codec, "ecu": q.ecu}
                      for q in profile.queries if q.schedule == "on_demand"],
            "scenarios": [{"name": s.name, "description": s.description} for s in SCENARIOS.values()],
            "live_vehicle_acquisition": False,
            "vehicle_monitor": monitor is not None,
            "recorded_vehicle": bool(capture or digest),
            "write_operations": [],
        }

    @app.get("/api/v1/sessions")
    def sessions():
        cur = hub.status()["session"]
        return {"current": cur, "recorded": hub.list_sessions()}

    @app.get("/api/v1/sessions/{session_id}/samples")
    def samples(session_id: str, signal: str, start_ns: int | None = Query(None, ge=0),
                end_ns: int | None = Query(None, ge=0), max_points: int = Query(500, ge=1, le=5000)):
        try:
            return hub.samples(session_id, signal, start_ns, end_ns, max_points)
        except KeyError as e:
            raise HTTPException(404, f"not found: {e}") from None

    @app.get("/api/v1/rules")
    def rules():
        from toyotascan.analysis.rules import DEFAULT_RULES, load_rules

        rs = load_rules(DEFAULT_RULES)
        return {**rs.model_dump(mode="json"), "hash": rs.hash}

    @app.get("/api/v1/live")
    def live_snapshot():
        """Latest value per signal plus latest reports/findings for the
        current session, so a (re)loaded page starts from known state."""
        try:
            return hub.snapshot()
        except KeyError:
            return {"session_id": None}

    # -- B16: recorded sessions ----------------------------------------------------
    def _recording(session_id: str):
        try:
            return hub.recording(session_id)
        except KeyError:
            raise HTTPException(404, "no such recorded session") from None
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from None

    def _condition(abs_current_below: float | None):
        return ("abs_current_below", abs_current_below) if abs_current_below is not None else None

    @app.get("/api/v1/sessions/{session_id}/summary")
    def session_summary(session_id: str, abs_current_below: float | None = Query(None, gt=0)):
        from toyotascan.analysis.summary import summarize

        return summarize(_recording(session_id), condition=_condition(abs_current_below)).to_dict()

    @app.get("/api/v1/compare")
    def compare_sessions(a: str, b: str, abs_current_below: float | None = Query(None, gt=0)):
        from toyotascan.analysis.summary import compare

        return compare(_recording(a), _recording(b), condition=_condition(abs_current_below))

    @app.get("/api/v1/trips")
    def derive_trip_view(sessions: str = Query(..., min_length=1, max_length=2000), save: bool = False):
        """AR01–AR04: derive one trip from recorded sessions (comma-separated ids).
        Raw files are only read; ``save`` writes the derived sidecar beside them."""
        from toyotascan.evidence import TripMixError, derive_trip, write_sidecar

        ids = [s for s in sessions.split(",") if s]
        if len(ids) > 50:
            raise HTTPException(422, "at most 50 sessions per trip")
        for sid in ids:
            _recording(sid)  # 404 for unknown ids, 409 while a session is still running
        try:
            man = derive_trip([hub.session_path(sid) for sid in ids])
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        if save:
            write_sidecar(man, hub.sessions_dir / "derived")
        return man.model_dump(mode="json")

    from toyotascan.evidence.api import install_routes as install_evidence_routes
    install_evidence_routes(app, hub, _recording)

    @app.get("/api/v1/sessions/{session_id}/report", response_class=HTMLResponse)
    def session_report(session_id: str, compare_to: str | None = None,
                       abs_current_below: float | None = Query(None, gt=0)):
        from toyotascan.analysis.report import render_report
        from toyotascan.analysis.rules import DEFAULT_RULES, load_rules
        from toyotascan.analysis.summary import compare, summarize

        rec = _recording(session_id)
        cond = _condition(abs_current_below)
        rules = load_rules(DEFAULT_RULES)
        cmp = compare(rec, _recording(compare_to), condition=cond) if compare_to else None
        html = render_report(summarize(rec, condition=cond), rule_set=(rules.rule_set_id, rules.version, rules.hash),
                             bookmarks=hub.index.bookmarks(session_id), comparison=cmp)
        return HTMLResponse(html, headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})

    @app.get("/api/v1/sessions/{session_id}/export")
    def session_export(session_id: str, format: Literal["csv", "json", "session"] = "csv", redact: bool = True):
        from toyotascan.recording.export import RedactionError, export_csv, export_json, redact_recording

        rec = _recording(session_id)
        if not redact and rec.contains_vin:
            raise HTTPException(403, "this session contains a VIN; unredacted export is only available from the CLI")
        name = f"{session_id}{'-redacted' if redact else ''}"
        try:
            if format == "csv":
                body, media, ext = export_csv(rec, redact), "text/csv", "csv"
            elif format == "json":
                body, media, ext = export_json(rec, redact), "application/json", "json"
            else:
                import io

                from toyotascan.recording.session_file import SessionWriter

                header, records = redact_recording(rec) if redact else (rec.header, rec.records)
                buf = io.BytesIO()
                w = SessionWriter.to_stream(buf, header)
                for r in records:
                    w.write(r)
                w.close(end_reason="export")
                body, media, ext = buf.getvalue(), "application/x-ndjson", "jsonl"
        except RedactionError as e:
            raise HTTPException(500, f"export refused: {e}") from None
        return Response(body, media_type=media,
                        headers={"Content-Disposition": f'attachment; filename="{name}.{ext}"'})

    @app.get("/api/v1/sessions/{session_id}/bookmarks")
    def list_bookmarks(session_id: str):
        try:
            sid = hub.bookmark_session_id(session_id)
        except KeyError:
            raise HTTPException(404, "no such session") from None
        return {"bookmarks": hub.index.bookmarks(sid)}

    @app.post("/api/v1/sessions/{session_id}/bookmarks", status_code=201)
    def add_bookmark(session_id: str, body: BookmarkRequest):
        try:
            sid = hub.bookmark_session_id(session_id)
        except KeyError:
            raise HTTPException(404, "no such session") from None
        return hub.index.add_bookmark(sid, body.t_ns, body.label, body.note)

    @app.delete("/api/v1/sessions/{session_id}/bookmarks/{bookmark_id}", status_code=204)
    def delete_bookmark(session_id: str, bookmark_id: int):
        if not hub.index.delete_bookmark(session_id, bookmark_id):
            raise HTTPException(404, "no such bookmark")
        return Response(status_code=204)

    # -- actions ---------------------------------------------------------------
    @app.post("/api/v1/sessions", status_code=201)
    def start_session(body: SimulationRequest | ReplayRequest):
        try:
            if isinstance(body, ReplayRequest):
                rs = hub.start_replay(body.source_session, body.speed)
            else:
                rs = hub.start_simulation(body.scenario, body.seed, body.speed, body.framing, body.duration_s,
                                          body.record)
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from None
        except KeyError as e:
            raise HTTPException(404, f"not found: {e}") from None
        return {"id": rs.id, "mode": rs.mode, "state": rs.state, "recording": rs.path.name if rs.path else None}

    @app.post("/api/v1/sessions/{session_id}/stop")
    def stop_session(session_id: str):
        try:
            rs = hub.stop(session_id)
        except KeyError:
            raise HTTPException(404, "no such running session") from None
        return {"id": rs.id, "state": rs.state}

    @app.post("/api/v1/scans", status_code=202)
    def scans(body: ScanRequest):
        ids = list(body.queries)
        if body.preset == "dtc":
            ids += [q.id for q in profile.queries if q.codec == "obd_dtcs"]
        elif body.preset == "supported_pids":
            ids += [q.id for q in profile.queries if q.codec == "obd_supported_pids"]
        if not ids:
            raise HTTPException(422, "name a preset or reviewed on-demand query ids")
        try:
            jobs = hub.scan(ids)
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from None
        except (KeyError, ValueError, PolicyDenied) as e:
            raise HTTPException(422, str(e)) from None
        return {"jobs": [{"id": j, "query_id": q} for j, q in zip(jobs, ids)]}

    @app.get("/api/v1/scans/{job_id}")
    def scan_status(job_id: str):
        try:
            state = hub.acquisition().job_status(job_id)
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from None
        if state is None:
            raise HTTPException(404, "unknown job")
        return {"id": job_id, "state": state}

    # -- live stream -------------------------------------------------------------
    @app.websocket("/api/v1/stream")
    async def stream(ws: WebSocket, token_param: str | None = Query(None, alias="token")):
        if not _origin_ok(ws.headers.get("host"), ws.headers.get("origin")) or not _token_ok(token_param):
            await ws.close(code=1008)
            return
        await ws.accept()
        client = hub.add_client()
        await ws.send_json({"type": "hello", "client_id": client.id, **hub.status()})

        async def sender():
            while True:
                await ws.send_json(await client.next_message())

        send_task = asyncio.create_task(sender())
        try:
            while True:
                msg = await ws.receive_json()
                if msg.get("type") == "subscribe":
                    try:
                        hub.subscribe(client, msg.get("signals", []), msg.get("rate_hz"))
                        client.offer({"type": "subscribed", "signals": sorted(client.signals or ())})
                    except (KeyError, ValueError) as e:
                        client.offer({"type": "error", "detail": str(e)})
                elif msg.get("type") == "unsubscribe":
                    client.signals = None
                    rs = hub.current
                    if rs is not None and rs.active and rs.mode == "simulation":
                        rs.session.unsubscribe(client.id)
                else:
                    client.offer({"type": "error", "detail": "unknown message type"})
        except WebSocketDisconnect:
            pass
        finally:
            send_task.cancel()
            hub.remove_client(client)

    # -- AR05: capture plans, applied through the running session's coordinator ----------
    def _plans():
        from toyotascan.session.capture import load_plans

        from toyotascan.resources import CAPTURE_PLANS

        return load_plans(CAPTURE_PLANS)

    @app.get("/api/v1/capture-plans")
    def capture_plans():
        from toyotascan.session.capture import check_plan

        out = []
        for p in _plans().values():
            out.append({**p.model_dump(mode="json"), "problems": check_plan(p, hub.profile, {}, 0.8)})
        return {"plans": out}

    @app.post("/api/v1/capture-plan")
    @app.post("/api/v1/sessions/{session_id}/capture-plan")
    def apply_plan(req: PlanRequest, session_id: str | None = None):
        from toyotascan.session.capture import PlanRejected

        plan = _plans().get(req.plan_id)
        if plan is None:
            raise HTTPException(404, "no such capture plan")
        try:
            with hub.acquisition_operation(session_id) as session:
                rates = session.apply_capture_plan(plan)
                return {"plan_id": plan.plan_id, "session_id": session.session_id,
                        "activation_id": session.capture_activation.activation_id, "planned_hz": rates}
        except PlanRejected as e:
            raise HTTPException(422, str(e)) from None
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from None

    @app.post("/api/v1/capture-plan/boost")
    @app.post("/api/v1/sessions/{session_id}/capture-plan/boost")
    def boost_plan(req: BoostRequest, session_id: str | None = None):
        from toyotascan.session.capture import PlanRejected

        try:
            with hub.acquisition_operation(session_id) as session:
                return {"session_id": session.session_id,
                        "planned_hz": session.boost_capture(req.group, req.rate_hz, req.duration_s)}
        except PlanRejected as e:
            raise HTTPException(422, str(e)) from None
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from None

    @app.delete("/api/v1/capture-plan", status_code=204)
    @app.delete("/api/v1/sessions/{session_id}/capture-plan", status_code=204)
    def clear_plan(session_id: str | None = None):
        try:
            with hub.acquisition_operation(session_id) as session:
                session.clear_capture_plan()
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from None

    _mount_ui(app, token)
    return app



WEB_DIR = Path(__file__).resolve().parents[1] / "web"
_UI_TYPES = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png",
             ".woff2": "font/woff2", ".ico": "image/x-icon", ".json": "application/json"}


def _mount_ui(app: FastAPI, token: str, web_dir: Path | None = None) -> None:
    """B17: serve the built dashboard. The page receives the session token in
    a meta tag; static assets need no token (they hold no data), but the
    Host/Origin guard still applies to every request."""
    import html

    root = web_dir or WEB_DIR
    index = root / "index.html"

    def page() -> Response:
        if not index.is_file():
            return HTMLResponse(
                "<!doctype html><meta charset='utf-8'><title>ToyotaScan</title><p>The dashboard has not been "
                "built. Run <code>npm --prefix apps/web run build</code>, or use the API directly.</p>", status_code=503)
        text = index.read_text(encoding="utf-8").replace(
            "<!-- toyotascan:token -->", f'<meta name="toyotascan-token" content="{html.escape(token)}">')
        csp = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
               "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        return HTMLResponse(text, headers={"Content-Security-Policy": csp, "X-Content-Type-Options": "nosniff",
                                           "Referrer-Policy": "no-referrer"})

    @app.get("/", include_in_schema=False)
    def ui_index():
        return page()

    gz_cache: dict[Path, bytes] = {}

    @app.get("/assets/{name}", include_in_schema=False)
    def ui_asset(name: str, request: Request):
        path = (root / "assets" / name).resolve()
        if path.parent != (root / "assets").resolve() or not path.is_file() or path.suffix not in _UI_TYPES:
            raise HTTPException(404)
        # Asset names carry a content hash, so they never change: cache them for good.
        headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "public, max-age=31536000, immutable",
                   "Vary": "Accept-Encoding"}
        body = path.read_bytes()
        if "gzip" in request.headers.get("accept-encoding", ""):
            if path not in gz_cache:
                gz_cache[path] = gzip.compress(body, 9, mtime=0)
            body = gz_cache[path]
            headers["Content-Encoding"] = "gzip"
        return Response(body, media_type=_UI_TYPES[path.suffix], headers=headers)


def serve(profile: str | Path, sessions_dir: str | Path, host: str = "127.0.0.1", port: int = 8765,
          allow_origin: tuple[str, ...] = ()) -> None:
    import uvicorn

    if host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("refusing to bind beyond loopback: LAN/tablet mode needs authentication and TLS first (B29)")
    app = create_app(profile, sessions_dir, port=port, allowed_origins=allow_origin)
    print(f"ToyotaScan dashboard on http://{host}:{port}/  (loopback only)", flush=True)
    print(f"API token (for scripts): {app.state.token}", flush=True)
    uvicorn.run(app, host=host, port=port, log_level="warning")
