"""Authenticated local investigation routes; plans never invoke acquisition."""
from fastapi import HTTPException

from .investigation_records import (
    InvestigationCatalogue, InvestigationCreate, InvestigationIndex, InvestigationUpdate, InvestigationView,
)
from .investigation_runtime import InvestigationRuntime
from .workspace import WorkspaceRuntime
from .workspace_records import WorkspaceEvidence

PREFIX = "/api/v1/investigations"


def install_investigation_routes(app, hub, recording, *, history_store):
    def recorded_path(identity):
        current = hub.current
        if current is not None and current.active and (
            current.id == identity or current.mode == "replay" and current.detail.get("source_session") == identity
        ):
            raise RuntimeError("recording is active or being replayed; stop it before selecting new investigation evidence")
        try:
            recording(identity)
        except HTTPException as exc:
            if exc.status_code == 404:
                raise FileNotFoundError(str(exc.detail)) from None
            raise RuntimeError(str(exc.detail)) from None
        return hub.session_path(identity)

    runtime = InvestigationRuntime(hub.sessions_dir, recording_path=recorded_path, history_store=history_store)
    workspace = WorkspaceRuntime(runtime)

    def call(action, *args):
        try:
            return action(*args)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from None
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from None
        except (ValueError, OSError) as exc:
            raise HTTPException(422, str(exc)) from None

    @app.get(PREFIX + "/catalogue", response_model=InvestigationCatalogue)
    def catalogue():
        return call(runtime.catalogue)

    @app.get(PREFIX, response_model=InvestigationIndex)
    def index():
        return call(runtime.index)

    @app.post(PREFIX, response_model=InvestigationView, status_code=201)
    def create(body: InvestigationCreate):
        return call(runtime.create, body)

    @app.get(PREFIX + "/{identity}", response_model=InvestigationView)
    def view(identity: str):
        return call(runtime.view, identity)

    @app.get(PREFIX + "/{identity}/revisions/{revision_id}", response_model=InvestigationView)
    def revision(identity: str, revision_id: str):
        return call(runtime.view, identity, revision_id)

    @app.get(PREFIX + "/{identity}/revisions/{revision_id}/workspace/{evidence_id}", response_model=WorkspaceEvidence)
    def evidence(identity: str, revision_id: str, evidence_id: str):
        return call(workspace.view, identity, revision_id, evidence_id)

    @app.post(PREFIX + "/{identity}/revisions", response_model=InvestigationView, status_code=201)
    def update(identity: str, body: InvestigationUpdate):
        return call(runtime.update, identity, body)

    return runtime
