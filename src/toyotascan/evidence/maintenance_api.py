"""Authenticated AR11 routes; no acquisition or vehicle service commands."""
from typing import Literal

from fastapi import HTTPException

from .maintenance_records import (
    MaintenanceCatalogue, MaintenanceContext, MaintenanceMutation, MaintenanceView,
    TransitionAccept, TransitionPreview, TransitionRequest,
)
from .maintenance_runtime import MaintenanceRuntime

PREFIX = "/api/v1/maintenance"


def install_maintenance_routes(app, hub, recording, *, history_store):
    def recorded_path(session_id):
        current = hub.current
        if current is not None and current.active and (
            current.id == session_id or current.mode == "replay" and current.detail.get("source_session") == session_id
        ):
            raise RuntimeError("recording is active or being replayed; stop it before maintenance evidence selection")
        try:
            recording(session_id)
        except HTTPException as exc:
            if exc.status_code == 404:
                raise FileNotFoundError(str(exc.detail)) from None
            raise RuntimeError(str(exc.detail)) from None
        return hub.session_path(session_id)

    runtime = MaintenanceRuntime(hub.sessions_dir, recording_path=recorded_path, history_store=history_store)

    def call(action, *args):
        try:
            return action(*args)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from None
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from None
        except (ValueError, OSError) as exc:
            raise HTTPException(422, str(exc)) from None

    @app.get(PREFIX + "/catalogue", response_model=MaintenanceCatalogue)
    def catalogue():
        return call(runtime.catalogue)

    @app.get(PREFIX + "/vehicles/{vehicle_ref}", response_model=MaintenanceView)
    def view(vehicle_ref: str):
        return call(runtime.view, vehicle_ref)

    @app.post(PREFIX + "/vehicles/{vehicle_ref}/entries", response_model=MaintenanceView, status_code=201)
    def mutate(vehicle_ref: str, body: MaintenanceMutation):
        return call(runtime.mutate, vehicle_ref, body)

    @app.post(PREFIX + "/vehicles/{vehicle_ref}/transitions/preview", response_model=TransitionPreview)
    def preview(vehicle_ref: str, body: TransitionRequest):
        return call(runtime.preview, vehicle_ref, body)

    @app.post(PREFIX + "/vehicles/{vehicle_ref}/transitions", response_model=MaintenanceView, status_code=201)
    def accept(vehicle_ref: str, body: TransitionAccept):
        return call(runtime.accept, vehicle_ref, body)

    @app.get(PREFIX + "/context", response_model=MaintenanceContext)
    def context(kind: Literal["baseline", "comparison"], ref_id: str):
        return call(runtime.context, kind, ref_id)

    return runtime
