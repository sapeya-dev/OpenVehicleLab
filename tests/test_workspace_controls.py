"""Independent AR13 identity, absence and exact-time controls.

Fixtures create synthetic recordings only. Trace expectations are authored from
timestamps and deadlines here, never calculated with the projection's helpers.
Saved AR07/AR10/AR12 fixture builders supply immutable input artifacts, not the
workspace oracle. No existing recordings are modified.
"""
from __future__ import annotations

import hashlib
import importlib
import os
from pathlib import Path
import subprocess
import threading
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from toyotascan.api.app import create_app
from toyotascan.contracts import Quality
from toyotascan.evidence.battery_records import BatteryScope
from toyotascan.evidence.battery_store import make_battery_case
from toyotascan.evidence.cases import CaseStore, WindowSpec, make_case
from toyotascan.evidence.investigation_records import (
    ArtifactSelection, EvidenceChoice, InvestigationDraft,
)
from toyotascan.evidence.investigation_runtime import InvestigationRuntime
from toyotascan.evidence.longitudinal import compare_history
from toyotascan.evidence.longitudinal_records import HistorySelection
from toyotascan.evidence.longitudinal_store import HistoryStore, make_history_window
from toyotascan.evidence.maintenance_store import MaintenanceStore
from toyotascan.evidence.trip import derive_trip, write_sidecar
from toyotascan.evidence.workspace_records import (
    WorkspaceDrive, WorkspaceEvidence, WorkspaceTrace,
)

from .conftest import SIM_PROFILE
from .test_api import H, TOKEN
from .test_battery_controls import Recording
from .test_investigation_controls import (
    STAMP, add_maintenance, create_investigation, history_fixture,
    inconclusive_draft, legacy_source, runtime_fixture, update_request,
)

NS = 1_000_000_000
PAYLOADS = ('legacy_case', 'battery_case', 'baseline', 'comparison', 'maintenance_entry')
FIELDS = {'case': 'legacy_case', 'battery_case': 'battery_case', 'baseline': 'baseline',
          'comparison': 'comparison', 'maintenance_entry': 'maintenance_entry'}
CHANNELS = (
    ('engine.speed_rpm', 'rpm'), ('engine.coolant_temperature', 'degC'), ('vehicle.speed_kph', 'km/h'),
    ('hv_battery.current', 'A'), ('hv_battery.soc', '%'), ('hv_battery.intake_temperature', 'degC'),
    ('hv_battery.temperature.TB1', 'degC'), ('hv_battery.temperature.TB2', 'degC'),
)


@pytest.fixture
def workspace_class():
    # Missing implementation is a real collection/use failure, never a skip.
    return importlib.import_module('toyotascan.evidence.workspace').WorkspaceRuntime


def file_sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in folder.rglob('*') if p.is_file()}


def selected(view, evidence_id):
    revision = next(r for r in view.ledger.revisions if r.revision_id == view.selected_revision_id)
    return revision.origin if evidence_id == '$origin' else next(
        e.artifact for e in revision.content.evidence if e.evidence_id == evidence_id)


def hidden(projection, status=None):
    assert projection.status == status if status else projection.status in {'missing', 'changed', 'unavailable', 'incompatible'}
    assert projection.drives == ()
    assert all(getattr(projection, name) is None for name in PAYLOADS)
    disclosure, = [e for e in projection.investigation.context.evidence if e.evidence_id == projection.evidence_id]
    assert (disclosure.status, disclosure.detail) == (projection.status, projection.detail)
    assert projection.detail and not projection.health_claim_allowed and not projection.execution_allowed


def project(workspace_class, fixture, view, evidence_id):
    return workspace_class(fixture.runtime).view(view.ledger.head.investigation_id, view.selected_revision_id, evidence_id)


def all_kinds(folder):
    fixture = runtime_fixture(folder)
    history = history_fixture(fixture)
    target = legacy_source(folder, sid='later-workspace-drive', day=4)
    target_window = make_history_window(target.raw, HistorySelection(scope=BatteryScope(
        session_id=target.manifest.raw[0].session_id, connection_epoch=1, start_ns=0, end_ns=60 * NS),
        expected_sha256=file_sha(target.raw)), history.partition)
    comparison = compare_history(history.baseline, (target_window,), title='Later original recording',
        created_by='Independent owner', created_utc=STAMP)
    comparison_path = fixture.history.save_comparison(comparison)
    battery = make_battery_case(fixture.case, {fixture.manifest.raw[0].session_id: fixture.raw})
    battery_path = fixture.runtime.battery.save(fixture.case, battery)
    maintenance = add_maintenance(fixture).entries[-1]
    maintenance_path, = fixture.maintenance.directory.glob(f'*.{maintenance.entry_id}.maintenance.json')
    refs = {
        'recording': (fixture.manifest.raw[0].session_id, fixture.raw, None),
        'case': (fixture.case.case_id, fixture.case_path, fixture.case),
        'battery_case': (battery_path.name.removesuffix('.battery-case.json'), battery_path, battery),
        'baseline': (history.baseline.baseline_id, history.path, history.baseline),
        'comparison': (comparison.comparison_id, comparison_path, comparison),
        'maintenance_entry': (maintenance.entry_id, maintenance_path, maintenance),
    }
    choices = tuple(EvidenceChoice(kind=kind, ref_id=identity, expected_sha256=file_sha(path),
        evidence_id=kind) for kind, (identity, path, _) in refs.items())
    fixture.draft = InvestigationDraft(title='One exact question', question='Which recorded observations support it?', evidence=choices)
    fixture.first = create_investigation(fixture, partition_id=history.partition.partition_id)
    fixture.refs, fixture.history_data, fixture.target = refs, history, target
    return fixture


def valid_contract(folder):
    fixture = runtime_fixture(folder)
    view = create_investigation(fixture)
    artifact = selected(view, '$origin')
    state = next(e for e in view.context.evidence if e.evidence_id == '$origin')
    response = WorkspaceEvidence(investigation=view, evidence_id='$origin', artifact=artifact,
        status=state.status, detail=state.detail, legacy_case=fixture.case,
        drives=tuple(WorkspaceDrive(span=s, traces=tuple(WorkspaceTrace(signal_id=n, unit=u, intervals=()) for n, u in CHANNELS))
                     for s in artifact.spans))
    return fixture, response


@pytest.mark.parametrize('fault', ['evidence-id', 'artifact', 'status', 'detail', 'captured-head',
                                  'selected-revision', 'missing-payload', 'foreign-payload', 'missing-drive', 'wrong-span'])
def test_contract_rejects_unbound_response_components(tmp_path, fault):
    fixture, response = valid_contract(tmp_path)
    data = response.model_dump(mode='json')
    if fault == 'evidence-id':
        data['evidence_id'] = 'absent-link'
    elif fault == 'artifact':
        data['artifact']['sha256'] = 'a' * 64
    elif fault == 'status':
        data['status'] = 'changed'
    elif fault == 'detail':
        data['detail'] = 'A different current availability statement'
    elif fault == 'captured-head':
        data['investigation']['context']['captured_head_id'] = 'mh-' + 'a' * 64
    elif fault == 'selected-revision':
        data['investigation']['selected_revision_id'] = 'ir-' + 'a' * 64
    elif fault == 'missing-payload':
        data['legacy_case'] = None
    elif fault == 'foreign-payload':
        data['legacy_case'] = legacy_source(tmp_path, sid='another-source', day=2).case.model_dump(mode='json')
    elif fault == 'missing-drive':
        data['drives'].pop()
    else:
        data['drives'][0]['span']['end_ns'] -= 1
    with pytest.raises(ValueError):
        WorkspaceEvidence.model_validate(data)
    assert fixture.case_path.read_bytes()


@pytest.mark.parametrize('status', ['missing', 'changed', 'unavailable', 'incompatible'])
def test_contract_absence_cannot_carry_even_a_valid_old_payload(tmp_path, status):
    _, response = valid_contract(tmp_path)
    data = response.model_dump(mode='json')
    data['status'] = status
    for row in data['investigation']['context']['evidence']:
        if row['evidence_id'] == '$origin':
            row['status'] = status
    with pytest.raises(ValueError):
        WorkspaceEvidence.model_validate(data)
    data.update(legacy_case=None, drives=[])
    assert WorkspaceEvidence.model_validate(data).status == status


@pytest.mark.parametrize('fault', ['overlap', 'reverse-order', 'before-span', 'after-span', 'duplicate-channel', 'nonfinite'])
def test_contract_trace_scope_and_order_are_not_cosmetic(tmp_path, fault):
    _, response = valid_contract(tmp_path)
    drive = response.drives[0].model_dump(mode='json')
    drive['traces'][0]['intervals'] = [dict(start_ns=0, end_ns=NS, value=1000), dict(start_ns=NS, end_ns=2 * NS, value=1200)]
    if fault == 'overlap':
        drive['traces'][0]['intervals'][1]['start_ns'] = NS - 1
    elif fault == 'reverse-order':
        drive['traces'][0]['intervals'].reverse()
    elif fault == 'before-span':
        drive['span']['start_ns'] = 1
    elif fault == 'after-span':
        drive['traces'][0]['intervals'][-1]['end_ns'] = drive['span']['end_ns'] + 1
    elif fault == 'duplicate-channel':
        drive['traces'][1]['signal_id'] = drive['traces'][0]['signal_id']
    else:
        drive['traces'][0]['intervals'][0]['value'] = float('nan')
    with pytest.raises(ValueError):
        WorkspaceDrive.model_validate(drive)


@pytest.mark.parametrize('kind', ['recording', *FIELDS])
def test_all_six_kinds_return_only_the_exact_selected_payload_and_spans(tmp_path, workspace_class, kind):
    fixture = all_kinds(tmp_path)
    before = snapshot(tmp_path)
    value = project(workspace_class, fixture, fixture.first, kind)
    assert value.evidence_id == kind and value.status == 'verified'
    assert value.investigation == fixture.first
    assert value.artifact == selected(fixture.first, kind)
    assert value.artifact.sha256 == file_sha(fixture.refs[kind][1])
    assert tuple(d.span for d in value.drives) == value.artifact.spans
    assert all(tuple((t.signal_id, t.unit) for t in d.traces) == CHANNELS for d in value.drives)
    assert {name for name in PAYLOADS if getattr(value, name) is not None} == ({FIELDS[kind]} if kind in FIELDS else set())
    if kind in FIELDS:
        assert getattr(value, FIELDS[kind]) == fixture.refs[kind][2]
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize('kind', ['battery_case', 'baseline', 'comparison', 'maintenance_entry'])
def test_contract_rejects_a_different_valid_payload_of_the_same_kind(tmp_path, workspace_class, kind):
    fixture = all_kinds(tmp_path)
    value = project(workspace_class, fixture, fixture.first, kind)
    field = FIELDS[kind]
    payload = getattr(value, field)
    if kind == 'battery_case':
        changed = {'case_sha256': 'a' * 64}
    elif kind == 'maintenance_entry':
        changed = {'entry_id': '', 'actor': 'Another attributed reporter'}
    else:
        changed = {kind + '_id': '', 'title': 'A different content-addressed result'}
    other = type(payload).model_validate(payload.model_copy(update=changed).model_dump())
    assert other != payload
    data = value.model_dump()
    data[field] = other
    with pytest.raises(ValueError, match='payload'):
        WorkspaceEvidence.model_validate(data)


@pytest.mark.parametrize('difference', ['vehicle', 'configuration'])
def test_wrong_resolver_source_cannot_replace_captured_vehicle_or_configuration(tmp_path, workspace_class, monkeypatch, difference):
    fixture = runtime_fixture(tmp_path)
    first = create_investigation(fixture)
    other = legacy_source(tmp_path, sid='foreign-source', vehicle='foreign-vehicle' if difference == 'vehicle' else fixture.case.vehicle_ref,
        decoder='foreign-decoder' if difference == 'configuration' else 'independent-control-1')
    original = fixture.raw.read_bytes()
    monkeypatch.setattr(fixture.runtime, 'recording_path', lambda _identity: other.raw)
    value = project(workspace_class, fixture, first, '$origin')
    hidden(value, 'changed')
    assert value.artifact == first.ledger.revisions[0].origin
    assert value.investigation.ledger.revisions[0].scope == first.ledger.revisions[0].scope
    assert fixture.raw.read_bytes() == original


def test_old_revision_and_local_link_remain_pinned_after_later_save(tmp_path, workspace_class):
    fixture = all_kinds(tmp_path)
    old = fixture.first
    new_draft = InvestigationDraft(title='A later question', question='Different recorded reasoning',
        evidence=(fixture.draft.evidence[0].model_copy(update={'evidence_id': 'new-local-id'}),))
    latest = fixture.runtime.update(old.ledger.head.investigation_id,
        update_request(fixture, old, draft=new_draft), recorded_utc=STAMP)
    value = project(workspace_class, fixture, old, 'comparison')
    assert value.investigation.selected_revision_id == old.selected_revision_id
    assert value.investigation.ledger.head == latest.ledger.head
    assert value.investigation.ledger.revisions[0] == old.ledger.revisions[0]
    assert value.artifact == selected(old, 'comparison') and value.comparison == fixture.refs['comparison'][2]
    with pytest.raises(FileNotFoundError):
        project(workspace_class, fixture, latest, 'comparison')
    with pytest.raises(FileNotFoundError):
        project(workspace_class, fixture, old, 'new-local-id')


@pytest.mark.parametrize('part', ['investigation', 'revision', 'evidence'])
def test_unknown_navigation_identity_never_falls_back_to_latest(tmp_path, workspace_class, part):
    fixture = runtime_fixture(tmp_path)
    first = create_investigation(fixture)
    identity, rid, eid = first.ledger.head.investigation_id, first.selected_revision_id, '$origin'
    if part == 'investigation':
        identity = 'inv-' + 'a' * 32
    elif part == 'revision':
        other = create_investigation(fixture)
        rid = other.selected_revision_id
    else:
        eid = 'not-saved-in-this-revision'
    with pytest.raises(FileNotFoundError):
        workspace_class(fixture.runtime).view(identity, rid, eid)


@pytest.mark.parametrize('kind', ['recording', *FIELDS])
@pytest.mark.parametrize('fault', ['missing', 'changed'])
def test_unavailable_exact_artifacts_never_return_another_payload(tmp_path, workspace_class, kind, fault):
    fixture = all_kinds(tmp_path)
    first = fixture.first
    _, path, _ = fixture.refs[kind]
    if fault == 'missing':
        path.unlink()
    else:
        path.write_bytes(path.read_bytes() + b'\n')
    before = snapshot(tmp_path)
    value = project(workspace_class, fixture, first, kind)
    hidden(value)
    assert value.artifact == selected(first, kind)
    assert value.investigation.ledger == first.ledger and value.investigation.selected_revision_id == first.selected_revision_id
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize('kind', ['case', 'battery_case', 'baseline', 'comparison'])
def test_missing_raw_dependency_suppresses_intact_derived_payload(tmp_path, workspace_class, kind):
    fixture = all_kinds(tmp_path)
    fixture.raw.unlink()
    assert fixture.refs[kind][1].exists()
    value = project(workspace_class, fixture, fixture.first, kind)
    hidden(value, 'missing')
    assert value.artifact == selected(fixture.first, kind)


def test_later_group_assignment_discloses_incompatible_without_rebinding(tmp_path, workspace_class):
    fixture = runtime_fixture(tmp_path)
    first = create_investigation(fixture)
    history_fixture(fixture)
    value = project(workspace_class, fixture, first, '$origin')
    hidden(value, 'incompatible')
    assert value.artifact == first.ledger.revisions[0].origin
    assert value.investigation.ledger.revisions[0].scope.partition is None


@pytest.mark.parametrize('operation,status', [('correct', 'superseded'), ('retract', 'retracted')])
def test_reported_context_keeps_exact_historical_maintenance_entry(tmp_path, workspace_class, operation, status):
    fixture = all_kinds(tmp_path)
    entry = fixture.refs['maintenance_entry'][2]
    add_maintenance(fixture, 'Later correction', operation=operation, target_entry_id=entry.entry_id,
        reason='Explicit revised report', **({'observation': None} if operation == 'retract' else {}))
    before = snapshot(tmp_path)
    value = project(workspace_class, fixture, fixture.first, 'maintenance_entry')
    assert value.status == status and value.maintenance_entry == entry
    assert value.artifact.maintenance_entry == entry and value.drives == ()
    assert value.investigation.context.maintenance_status == 'extended'
    assert value.investigation.ledger == fixture.first.ledger
    assert snapshot(tmp_path) == before


def recorded_case(folder, recording, specs, *, end_ns, end_epoch=1):
    folder.mkdir(parents=True, exist_ok=True)
    path = recording.write(folder, end_ns, epoch=end_epoch)
    manifest = derive_trip([path])
    write_sidecar(manifest, folder / 'derived')
    case = make_case(manifest, {recording.sid: path}, specs, title='Authored trace windows', complaint='Synthetic trace boundary control')
    case_path = CaseStore(folder / 'cases').save(case)
    history = HistoryStore(folder)
    fixture = SimpleNamespace(raw=path, case=case, case_path=case_path, history=history, manifest=manifest,
        runtime=InvestigationRuntime(folder, history_store=history), maintenance=MaintenanceStore(folder, history_store=history))
    fixture.selection = ArtifactSelection(kind='case', ref_id=case.case_id, expected_sha256=file_sha(case_path))
    fixture.draft = InvestigationDraft(title='Exact authored trace', question='Which intervals were observed?')
    fixture.first = create_investigation(fixture)
    return fixture


def specs_for(sid, first, second, *, second_epoch=1):
    return [WindowSpec(session_id=sid, connection_epoch=epoch, start_ns=a, end_ns=b, role=role, label=role)
            for (a, b), epoch, role in ((first, 1, 'comparison'), (second, second_epoch, 'symptom'))]


def test_trace_oracle_clips_half_open_holds_preserves_gaps_and_separates_epochs(tmp_path, workspace_class):
    raw = Recording('authored-epochs')
    raw.context(); raw.sweep(0, 100)
    for t, value, deadline, quality in ((0, 1000, 500, Quality.VALID), (NS // 2, 1500, 1500, Quality.VALID),
            (NS, None, 1000, Quality.STALE), (3 * NS, 2000, 500, Quality.VALID),
            (4 * NS, 2500, 2000, Quality.VALID), (9 * NS // 2, 9000, 1000, Quality.VALID)):
        raw.sample('engine.speed_rpm', value, t, unit='rpm', deadline_ms=deadline, quality=quality)
    raw.event('disconnected', 5 * NS)
    raw.event('connected', 10 * NS, epoch=2)
    raw.context(t_ns=10 * NS, epoch=2); raw.sweep(10 * NS, 200, epoch=2)
    raw.sample('engine.speed_rpm', 4000, 10 * NS, unit='rpm', deadline_ms=1000, epoch=2)
    fixture = recorded_case(tmp_path, raw, specs_for(raw.sid, (NS // 4, 9 * NS // 2),
        (21 * NS // 2, 29 * NS // 2), second_epoch=2), end_ns=15 * NS, end_epoch=2)
    original = fixture.raw.read_bytes()
    value = project(workspace_class, fixture, fixture.first, '$origin')
    assert [d.span.connection_epoch for d in value.drives] == [1, 2]
    actual = [[(i.start_ns, i.end_ns, i.value) for i in next(t for t in d.traces if t.signal_id == 'engine.speed_rpm').intervals]
              for d in value.drives]
    assert actual == [[(NS // 4, NS // 2, 1000), (NS // 2, NS, 1500),
                       (3 * NS, 7 * NS // 2, 2000), (4 * NS, 9 * NS // 2, 2500)],
                      [(21 * NS // 2, 11 * NS, 4000)]]
    for drive in value.drives:
        assert tuple((t.signal_id, t.unit) for t in drive.traces) == CHANNELS
        assert next(t for t in drive.traces if t.signal_id == 'engine.coolant_temperature').intervals == ()
        assert next(t for t in drive.traces if t.signal_id == 'vehicle.speed_kph').intervals == ()
    assert fixture.raw.read_bytes() == original


def test_wrong_unit_observation_ends_prior_hold_without_conversion(tmp_path, workspace_class):
    fixture = runtime_fixture(tmp_path)
    raw = Recording('authored-units')
    raw.header = raw.header.model_copy(update={'vehicle': raw.header.vehicle.model_copy(
        update={'pseudonym': fixture.case.vehicle_ref})})
    raw.context(); raw.sweep(0, 100)
    raw.sample('engine.speed_rpm', 1000, 0, unit='rpm', deadline_ms=9000)
    raw.sample('engine.speed_rpm', 77, NS, unit='km/h', deadline_ms=9000)
    raw.sample('engine.speed_rpm', 2000, 3 * NS, unit='rpm', deadline_ms=1000)
    path = raw.write(tmp_path, 7 * NS)
    fixture.draft = InvestigationDraft(title='A raw channel with an invalid unit', question='Which intervals remain eligible?',
        evidence=(EvidenceChoice(kind='recording', ref_id=raw.sid, expected_sha256=file_sha(path), evidence_id='raw-unit'),))
    first = create_investigation(fixture)
    value = project(workspace_class, fixture, first, 'raw-unit')
    rpm = next(t for t in value.drives[0].traces if t.signal_id == 'engine.speed_rpm')
    assert [(i.start_ns, i.end_ns, i.value) for i in rpm.intervals] == [(0, NS, 1000), (3 * NS, 4 * NS, 2000)]


def test_trace_cap_is_applied_after_scope_clipping_and_never_pads_gaps(tmp_path, workspace_class):
    raw = Recording('authored-prefix')
    raw.context(); raw.sweep(0, 100)
    for n in range(3105):
        raw.sample('engine.speed_rpm', 1000 + n, n * 1_000_000, unit='rpm', deadline_ms=1)
    fixture = recorded_case(tmp_path, raw, specs_for(raw.sid, (NS, 31 * NS // 10),
        (31 * NS // 10, 32 * NS // 10)), end_ns=4 * NS)
    value = project(workspace_class, fixture, fixture.first, '$origin')
    first, later = [next(t for t in d.traces if t.signal_id == 'engine.speed_rpm') for d in value.drives]
    assert first.display_truncated is True and len(first.intervals) == 2000
    assert [(i.start_ns, i.end_ns, i.value) for i in first.intervals] == [
        (n * 1_000_000, (n + 1) * 1_000_000, 1000 + n) for n in range(1000, 3000)]
    assert later.display_truncated is False and len(later.intervals) == 5
    assert later.intervals[-1].end_ns == 3_105_000_000 < value.drives[1].span.end_ns


@pytest.mark.parametrize('fault', ['missing', 'changed'])
def test_source_change_after_context_resolution_returns_no_stale_payload(tmp_path, workspace_class, monkeypatch, fault):
    fixture = runtime_fixture(tmp_path)
    first = create_investigation(fixture)
    original_view = fixture.runtime.view
    count = 0
    def change_after_view(*args, **kwargs):
        nonlocal count
        value = original_view(*args, **kwargs)
        count += 1
        if count == 1:
            if fault == 'missing':
                fixture.raw.unlink()
            else:
                fixture.raw.write_bytes(fixture.raw.read_bytes() + b'\n')
        return value
    monkeypatch.setattr(fixture.runtime, 'view', change_after_view)
    value = project(workspace_class, fixture, first, '$origin')
    hidden(value, fault)
    assert count >= 2 and value.artifact == first.ledger.revisions[0].origin


def test_transient_resolution_failure_cannot_return_verified_empty_data(tmp_path, workspace_class, monkeypatch):
    fixture = runtime_fixture(tmp_path)
    first = create_investigation(fixture)
    original_view, original_resolve = fixture.runtime.view, fixture.runtime.resolve
    state = {'views': 0, 'armed': False, 'raised': False}
    def arm(*args, **kwargs):
        view = original_view(*args, **kwargs)
        state['views'] += 1
        if state['views'] == 1:
            state['armed'] = True
        return view
    def fail_once(*args, **kwargs):
        if state['armed']:
            state.update(armed=False, raised=True)
            raise ValueError('Independent transient read failure')
        return original_resolve(*args, **kwargs)
    monkeypatch.setattr(fixture.runtime, 'view', arm)
    monkeypatch.setattr(fixture.runtime, 'resolve', fail_once)
    value = project(workspace_class, fixture, first, '$origin')
    assert state['raised']
    hidden(value, 'unavailable')


def test_workspace_projection_is_serialized_with_current_context_changes(tmp_path, workspace_class, monkeypatch):
    fixture = runtime_fixture(tmp_path)
    first = create_investigation(fixture)
    entered, release, mutation_started, mutation_done = (threading.Event() for _ in range(4))
    original = fixture.runtime.view
    values, errors = [], []
    def pause(*args, **kwargs):
        result = original(*args, **kwargs)
        entered.set()
        assert release.wait(10), 'independent projection barrier timed out'
        return result
    def read():
        try:
            values.append(project(workspace_class, fixture, first, '$origin'))
        except BaseException as exc:
            errors.append(exc)
    def mutate():
        mutation_started.set()
        try:
            add_maintenance(fixture, 'Concurrent owner report')
        except BaseException as exc:
            errors.append(exc)
        finally:
            mutation_done.set()
    monkeypatch.setattr(fixture.runtime, 'view', pause)
    reader, writer = threading.Thread(target=read), threading.Thread(target=mutate)
    reader.start()
    try:
        assert entered.wait(10)
        writer.start()
        assert mutation_started.wait(10)
        assert not mutation_done.wait(.1), 'context changed inside an unlocked projection'
    finally:
        release.set(); reader.join(10)
        if writer.ident is not None:
            writer.join(10)
    assert not errors and not reader.is_alive() and not writer.is_alive()
    assert values[0].investigation.context.current_head == first.context.current_head
    assert fixture.maintenance.read(fixture.case.vehicle_ref).head.count == 1


def test_read_only_workspace_neither_rewrites_files_nor_executes_plans(tmp_path, workspace_class, monkeypatch):
    fixture = all_kinds(tmp_path)
    before = snapshot(tmp_path)
    def forbidden(*args, **kwargs):
        raise AssertionError('read-only projection attempted publication or process execution')
    monkeypatch.setattr(os, 'replace', forbidden)
    monkeypatch.setattr(os, 'link', forbidden)
    monkeypatch.setattr(os, 'system', forbidden)
    monkeypatch.setattr(subprocess, 'Popen', forbidden)
    for eid in ('$origin', *fixture.refs):
        assert project(workspace_class, fixture, fixture.first, eid).status == 'verified'
    assert snapshot(tmp_path) == before


def endpoint(view, eid='$origin'):
    return f'/api/v1/investigations/{view.ledger.head.investigation_id}/revisions/{view.selected_revision_id}/workspace/{eid}'


def test_api_authentication_and_response_navigation_identity(tmp_path, workspace_class):
    fixture = runtime_fixture(tmp_path)
    first = create_investigation(fixture)
    latest = fixture.runtime.update(first.ledger.head.investigation_id,
        update_request(fixture, first, draft=inconclusive_draft(fixture.draft)), recorded_utc=STAMP)
    app = create_app(SIM_PROFILE, tmp_path, token=TOKEN, allowed_hosts=('testserver',))
    with TestClient(app) as client:
        url = endpoint(first)
        assert client.get(url).status_code == 401
        assert client.get(url, headers={**H, 'Origin': 'http://foreign.example'}).status_code == 403
        response = client.get(url, headers=H, params={'revision_id': latest.selected_revision_id, 'evidence_id': 'absent'})
        assert response.status_code == 200, response.text
        value = WorkspaceEvidence.model_validate(response.json())
        assert value.evidence_id == '$origin' and value.investigation.selected_revision_id == first.selected_revision_id
        assert value.investigation.ledger.head == latest.ledger.head
        assert value.artifact == first.ledger.revisions[0].origin
        assert client.get(endpoint(first, 'not-present'), headers=H).status_code == 404
        assert client.post(url, headers=H, json={'execute': True}).status_code == 405


@pytest.mark.parametrize('mode', ['simulation', 'replay'])
def test_api_active_acquisition_or_replay_source_suppresses_payload(tmp_path, workspace_class, monkeypatch, mode):
    fixture = runtime_fixture(tmp_path)
    first = create_investigation(fixture)
    source = fixture.manifest.raw[0].session_id
    app = create_app(SIM_PROFILE, tmp_path, token=TOKEN, allowed_hosts=('testserver',))
    with TestClient(app) as client:
        current = SimpleNamespace(active=True, id=source if mode == 'simulation' else 'replay-instance',
            mode=mode, detail={} if mode == 'simulation' else {'source_session': source})
        with monkeypatch.context() as patch:
            patch.setattr(app.state.hub, 'current', current)
            response = client.get(endpoint(first), headers=H)
            assert response.status_code == 200, response.text
            hidden(WorkspaceEvidence.model_validate(response.json()), 'unavailable')
        assert client.get(endpoint(first), headers=H).json()['status'] == 'verified'
