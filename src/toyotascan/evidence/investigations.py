"""Complete-chain verification of immutable, operator-reported investigations.

Revision sequence establishes audit order. Entity identities and maintenance
prefixes remain bound across removals, later interpretations and clock changes.
"""
from __future__ import annotations

from collections.abc import Sequence
import hashlib
import json

from .investigation_records import (
    MAX_REVISIONS, InvestigationHead, InvestigationLedger, InvestigationRevision, InvestigationRevisionRef,
)
from .maintenance import entry_bytes
from .maintenance_records import MaintenanceHead


def _validated(kind, value):
    if not isinstance(value, kind):
        raise ValueError(f"expected {kind.__name__}")
    # Recheck nested model_copy/model_construct instances and all content seals.
    return kind.model_validate(value.model_dump(mode="python"))


def _canonical(record) -> bytes:
    return (json.dumps(record.model_dump(mode="json"), sort_keys=True, separators=(",", ":"),
                       ensure_ascii=True, allow_nan=False) + "\n").encode("utf-8")


def revision_bytes(revision: InvestigationRevision) -> bytes:
    """Canonical complete persisted revision, including content ID and newline."""
    return _canonical(_validated(InvestigationRevision, revision))


def _head(investigation_id, refs):
    return InvestigationHead(investigation_id=investigation_id, revisions=tuple(refs), count=len(refs),
                             tail_revision_id=refs[-1].revision_id if refs else None)


def _revisions(investigation_id, revisions):
    if len(revisions) > MAX_REVISIONS:
        raise ValueError(f"investigation is limited to {MAX_REVISIONS} revisions")
    checked = tuple(_validated(InvestigationRevision, revision) for revision in revisions)
    if any(revision.investigation_id != investigation_id for revision in checked):
        raise ValueError("revision belongs to another investigation")
    refs = tuple(InvestigationRevisionRef(revision_id=r.revision_id, sha256=hashlib.sha256(_canonical(r)).hexdigest())
                 for r in checked)
    return checked, refs


def head_for(investigation_id: str, revisions: Sequence[InvestigationRevision]) -> InvestigationHead:
    """Bind an ordered revision snapshot; project() verifies its full semantics."""
    _, refs = _revisions(investigation_id, revisions)
    return _head(investigation_id, refs)


def _maintenance_artifact(artifact, checkpoint):
    if artifact.kind != "maintenance_entry":
        return
    entry = artifact.maintenance_entry
    digest = hashlib.sha256(entry_bytes(entry)).hexdigest()
    if artifact.sha256 != digest:
        raise ValueError("maintenance artifact differs from its canonical entry byte hash")
    position = entry.sequence - 1
    if position >= checkpoint.count:
        raise ValueError("maintenance entry is absent from the captured checkpoint")
    ref = checkpoint.entries[position]
    if ref.entry_id != entry.entry_id or ref.sha256 != digest:
        raise ValueError("maintenance entry identity, position or byte hash differs from captured checkpoint")
    prefix = checkpoint.entries[:position]
    previous = MaintenanceHead(vehicle_ref=checkpoint.vehicle_ref, entries=prefix, count=position,
                               tail_entry_id=prefix[-1].entry_id if prefix else None)
    if entry.previous_entry_id != previous.tail_entry_id or entry.previous_head_id != previous.head_id:
        raise ValueError("maintenance entry predecessor differs from the captured checkpoint prefix")


def _remember(known, identity, value, kind):
    if identity in known and known[identity] != value:
        raise ValueError(f"{kind} ID cannot be rebound across investigation revisions")
    known[identity] = value


def project(head: InvestigationHead, revisions: Sequence[InvestigationRevision]) -> InvestigationLedger:
    """Validate the complete canonical chain, stable entities and captured heads.

    Current raw availability and complete external maintenance-prefix resolution
    belong to the runtime. They cannot rewrite or hide saved reasoning here.
    """
    head = _validated(InvestigationHead, head)
    revisions, refs = _revisions(head.investigation_id, revisions)
    if head != _head(head.investigation_id, refs):
        raise ValueError("investigation head differs from its complete revision snapshot")
    evidence, hypotheses, tests = {}, {}, {}
    prefix = []
    previous_head = _head(head.investigation_id, prefix)
    previous_checkpoint = None
    for position, (revision, ref) in enumerate(zip(revisions, refs), 1):
        if (revision.sequence != position or revision.previous_head_id != previous_head.head_id
                or revision.previous_revision_id != (prefix[-1].revision_id if prefix else None)):
            raise ValueError("investigation sequence, previous revision or previous head link differs")
        if revision.scope != revisions[0].scope or revision.origin != revisions[0].origin:
            raise ValueError("investigation scope and legacy origin must remain unchanged")
        checkpoint = revision.maintenance_checkpoint
        if previous_checkpoint is not None and (
                checkpoint.count < previous_checkpoint.count or
                checkpoint.entries[:previous_checkpoint.count] != previous_checkpoint.entries):
            raise ValueError("maintenance checkpoint must extend the preceding captured prefix")
        for item in revision.content.evidence:
            _maintenance_artifact(item.artifact, checkpoint)
            _remember(evidence, item.evidence_id, item.artifact, "evidence")
        for hypothesis in revision.content.hypotheses:
            _remember(hypotheses, hypothesis.hypothesis_id, hypothesis.statement, "hypothesis")
        for test in revision.content.tests:
            _remember(tests, test.test_id, test.plan, "test plan")
        prefix.append(ref)
        previous_head = _head(head.investigation_id, prefix)
        previous_checkpoint = checkpoint
    return InvestigationLedger(head=head, revisions=revisions)
