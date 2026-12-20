"""Property controls against simple revision and nanosecond precision oracles."""
from __future__ import annotations

import json

from hypothesis import given, settings, strategies as st
import pytest

from toyotascan.evidence.maintenance import entry_bytes, head_for, project
from toyotascan.evidence.maintenance_records import MaintenanceEntry, Occurrence, canonical_utc, instant_ns
from .test_maintenance import VEHICLE, next_entry, observation


@settings(max_examples=45, deadline=None)
@given(st.lists(st.tuples(st.sampled_from(("create", "correct", "retract")), st.integers(0, 100)), min_size=1, max_size=24))
def test_revision_fold_agrees_with_independent_effective_history_oracle(operations):
    entries, original_bytes, oracle = [], [], {}
    for index, (operation, selector) in enumerate(operations):
        active = [root for root, row in oracle.items() if row["active"]]
        if not active:
            operation = "create"
        description = f"Synthetic statement {index}"
        values = {}
        root = None
        if operation != "create":
            root = active[selector % len(active)]
            values = {"target_entry_id": oracle[root]["revisions"][-1], "reason": f"Reason {index}"}
        if operation != "retract":
            # Occurrence deliberately goes backwards; the oracle follows audit order only.
            values["observation"] = observation(description, occurred={"precision": "date", "date": f"2026-11-{28-index:02d}"})
        entry = next_entry(entries, operation=operation, **values)
        entries.append(entry)
        original_bytes.append(entry_bytes(entry))
        if operation == "create":
            root = entry.entry_id
            oracle[root] = {"revisions": [], "description": description, "active": True}
        row = oracle[root]
        row["revisions"].append(entry.entry_id)
        row["active"] = operation != "retract"
        if operation != "retract":
            row["description"] = description
        result = project(head_for(VEHICLE, entries), entries)
        assert [item.root_entry_id for item in result.items] == list(oracle)
        for item, expected in zip(result.items, oracle.values()):
            assert item.current_entry_id == expected["revisions"][-1]
            assert item.revision_ids == tuple(expected["revisions"])
            assert item.observation.description == expected["description"]
            assert item.status == ("active" if expected["active"] else "retracted")
        assert [entry_bytes(e) for e in entries] == original_bytes


@settings(max_examples=30, deadline=None)
@given(st.integers(1, 15), st.integers(0, 100))
def test_every_missing_suffix_is_detected_against_original_retained_head(count, selector):
    entries = []
    for index in range(count):
        entries.append(next_entry(entries, observation=observation(f"Statement {index}")))
    head = head_for(VEHICLE, entries)
    cut = selector % count
    with pytest.raises(ValueError, match="complete entry snapshot"):
        project(head, entries[:cut])
    assert project(head, entries).head.count == count


@settings(max_examples=40, deadline=None)
@given(st.text(alphabet=st.characters(blacklist_categories=("Cs",)), min_size=1, max_size=100).filter(str.strip))
def test_unicode_observation_roundtrip_preserves_payload_and_content_id(description):
    first = next_entry(observation=observation(description))
    encoded = entry_bytes(first)
    assert encoded.endswith(b"\n") and encoded.isascii()
    parsed = MaintenanceEntry.model_validate_json(encoded)
    assert parsed == first and parsed.observation.description == description
    assert entry_bytes(parsed) == encoded
    assert json.loads(encoded)["entry_id"] == first.entry_id


@settings(max_examples=60, deadline=None)
@given(st.integers(0, 999_999_999), st.integers(-12, 12))
def test_offset_and_fraction_canonicalization_preserves_every_nanosecond(nanos, offset_hours):
    # Choose local noon to avoid calendar overflow independently of the production parser.
    offset = f"{'+' if offset_hours >= 0 else '-'}{abs(offset_hours):02d}:00"
    supplied = f"2026-12-01T12:00:00.{nanos:09d}{offset}"
    expected_ns = instant_ns("2026-12-01T00:00:00Z") + (12 - offset_hours) * 3_600_000_000_000 + nanos
    occurrence = Occurrence(precision="instant", instant_utc=supplied)
    assert instant_ns(occurrence.instant_utc) == expected_ns
    assert canonical_utc(occurrence.instant_utc) == occurrence.instant_utc


@settings(max_examples=40, deadline=None)
@given(st.floats(min_value=0, max_value=1e12, allow_nan=False, allow_infinity=False), st.sampled_from(("measured", "estimated")))
def test_quantity_json_roundtrip_never_upgrades_reported_basis(value, basis):
    first = next_entry(observation=observation(odometer={"basis": basis, "value": value, "unit": "km"}))
    result = MaintenanceEntry.model_validate_json(entry_bytes(first))
    assert result.observation.odometer.basis == basis
    assert result.observation.odometer.value == value
