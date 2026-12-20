"""Pure verification and effective-history projection of an immutable ledger.

Entry sequence is audit order. Occurrence and computer entry timestamps never
reorder operations or rewrite earlier configuration transitions.
"""
from __future__ import annotations

from collections.abc import Sequence
import hashlib
import json

from .maintenance_records import (
    MaintenanceEntry, MaintenanceEntryRef, MaintenanceHead, MaintenanceItem, MaintenanceLedger,
    instant_ns,
)


def _validated(kind, value):
    if not isinstance(value, kind):
        raise ValueError(f"expected {kind.__name__}")
    # Revalidate nested model_copy/model_construct inputs, including their seals.
    return kind.model_validate(value.model_dump(mode="python"))


def _canonical(record) -> bytes:
    return (json.dumps(record.model_dump(mode="json"), sort_keys=True, separators=(",", ":"),
                       ensure_ascii=True, allow_nan=False) + "\n").encode("utf-8")


def entry_bytes(entry: MaintenanceEntry) -> bytes:
    """Canonical complete persisted entry, including its content ID and newline."""
    return _canonical(_validated(MaintenanceEntry, entry))


def _head(vehicle_ref, refs):
    return MaintenanceHead(vehicle_ref=vehicle_ref, entries=tuple(refs), count=len(refs),
                           tail_entry_id=refs[-1].entry_id if refs else None)


def _entries(vehicle_ref, entries):
    if len(entries) > 2000:
        raise ValueError("maintenance ledger is limited to 2000 entries per vehicle")
    checked = tuple(_validated(MaintenanceEntry, entry) for entry in entries)
    if any(entry.vehicle_ref != vehicle_ref for entry in checked):
        raise ValueError("maintenance entries belong to another vehicle")
    refs = tuple(MaintenanceEntryRef(entry_id=e.entry_id, sha256=hashlib.sha256(_canonical(e)).hexdigest())
                 for e in checked)
    return checked, refs


def head_for(vehicle_ref: str, entries: Sequence[MaintenanceEntry]) -> MaintenanceHead:
    """Bind an ordered entry snapshot; project() also verifies operation semantics."""
    _, refs = _entries(vehicle_ref, entries)
    return _head(vehicle_ref, refs)


def project(head: MaintenanceHead, entries: Sequence[MaintenanceEntry]) -> MaintenanceLedger:
    """Verify the complete head/chain, then fold exact revisions in audit order."""
    head = _validated(MaintenanceHead, head)
    entries, refs = _entries(head.vehicle_ref, entries)
    if head != _head(head.vehicle_ref, refs):
        raise ValueError("maintenance head differs from its complete entry snapshot")
    items: dict[str, MaintenanceItem] = {}
    active: dict[str, str] = {}
    transitions = []
    last_transition = None
    groups = set()
    prefix = []
    previous_head = _head(head.vehicle_ref, prefix)
    for position, (entry, ref) in enumerate(zip(entries, refs), 1):
        if (entry.sequence != position or entry.previous_head_id != previous_head.head_id
                or entry.previous_entry_id != (prefix[-1].entry_id if prefix else None)):
            raise ValueError("maintenance sequence, previous entry or previous head link differs")
        if entry.operation == "create":
            item = MaintenanceItem(
                root_entry_id=entry.entry_id, current_entry_id=entry.entry_id, observation=entry.observation,
                status="active", revision_ids=(entry.entry_id,), latest_recorded_utc=entry.recorded_utc,
                last_actor=entry.actor,
            )
            items[entry.entry_id] = item
            active[entry.entry_id] = entry.entry_id
        elif entry.operation in ("correct", "retract"):
            root = active.pop(entry.target_entry_id, None)
            if root is None:
                raise ValueError("correction/retraction must target an exact currently active observation revision")
            prior = items[root]
            item = MaintenanceItem(
                root_entry_id=root, current_entry_id=entry.entry_id,
                observation=entry.observation if entry.operation == "correct" else prior.observation,
                status="active" if entry.operation == "correct" else "retracted",
                revision_ids=(*prior.revision_ids, entry.entry_id), latest_recorded_utc=entry.recorded_utc,
                last_actor=entry.actor, transition_entry_ids=prior.transition_entry_ids,
            )
            items[root] = item
            if entry.operation == "correct":
                active[entry.entry_id] = root
        else:
            transition = entry.transition
            root = active.get(transition.request.trigger_entry_id)
            if root is None or items[root].observation.configuration_effect != "reported_change":
                raise ValueError("transition requires an exact active revision reporting a configuration change")
            source, target = transition.from_partition.partition_id, transition.new_partition.partition_id
            boundary = instant_ns(transition.request.effective_at_utc)
            if last_transition is not None:
                if transition.from_partition != last_transition.new_partition:
                    raise ValueError("transition must continue the preceding vehicle group chain")
                if boundary <= instant_ns(last_transition.request.effective_at_utc):
                    raise ValueError("transition boundaries must strictly increase")
            elif source in groups:
                raise ValueError("transition repeats an earlier group")
            if target in groups or target == source:
                raise ValueError("transition cannot cycle or fork an existing group")
            groups.update((source, target))
            last_transition = transition
            transitions.append(entry.entry_id)
            prior = items[root]
            items[root] = prior.model_copy(update={"transition_entry_ids": (*prior.transition_entry_ids, entry.entry_id)})
        prefix.append(ref)
        previous_head = _head(head.vehicle_ref, prefix)
    return MaintenanceLedger(head=head, entries=entries, items=tuple(items.values()), transition_ids=tuple(transitions))
