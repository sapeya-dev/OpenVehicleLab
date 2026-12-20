"""Randomized controls against simple identity and prefix extension oracles."""
from __future__ import annotations

from hypothesis import given, settings, strategies as st
import pytest

from toyotascan.evidence.investigation_records import ArtifactSnapshot, InvestigationRevision, InvestigationTest
from toyotascan.evidence.investigations import head_for, project, revision_bytes
from toyotascan.evidence.maintenance import head_for as maintenance_head

from .test_investigations import ACTOR, INV, VEHICLE, content, maintenance_entry, next_revision, origin, plan


def identity_content(kind, number, value):
    if kind == "remove":
        return content()
    if kind == "evidence":
        artifact = ArtifactSnapshot.model_validate({**origin().model_dump(mode="json"), "label": f"Captured artifact {value}"})
        return content(evidence=[{"evidence_id": f"e{number}", "artifact": artifact}])
    if kind == "hypothesis":
        return content(hypotheses=[{"hypothesis_id": f"h{number}", "statement": f"Statement {value}"}])
    return content(hypotheses=[{"hypothesis_id": "plan_subject", "statement": "Fixed plan subject"}],
                   tests=[{"test_id": f"t{number}", "plan": plan(description=f"Plan description {value}", hypothesis_ids=["plan_subject"])}])


@settings(max_examples=50, deadline=None)
@given(st.lists(st.tuples(st.sampled_from(("remove", "evidence", "hypothesis", "test")),
                         st.integers(0, 2), st.integers(0, 3)), min_size=1, max_size=18))
def test_all_history_identity_memory_agrees_with_independent_first_binding_oracle(operations):
    seen, revisions = {}, []
    for kind, number, value in operations:
        candidate = next_revision(revisions, content=identity_content(kind, number, value))
        key = kind, number
        conflict = kind != "remove" and key in seen and seen[key] != value
        if conflict:
            with pytest.raises(ValueError, match="cannot be rebound"):
                project(head_for(INV, (*revisions, candidate)), (*revisions, candidate))
        else:
            revisions.append(candidate)
            assert project(head_for(INV, revisions), revisions).revisions[-1] == candidate
            if kind != "remove":
                seen[key] = value


@settings(max_examples=35, deadline=None)
@given(st.lists(st.integers(0, 5), min_size=1, max_size=14))
def test_monotonic_maintenance_checkpoint_matches_prefix_length_oracle(counts):
    entries = []
    for i in range(5):
        entries.append(maintenance_entry(entries, description=f"Statement {i}"))
    revisions, previous_length = [], 0
    for count in counts:
        candidate = next_revision(revisions, maintenance_checkpoint=maintenance_head(VEHICLE, entries[:count]))
        if count < previous_length:
            with pytest.raises(ValueError, match="extend the preceding"):
                project(head_for(INV, (*revisions, candidate)), (*revisions, candidate))
        else:
            revisions.append(candidate)
            previous_length = count
            assert project(head_for(INV, revisions), revisions).revisions[-1].maintenance_checkpoint.count == count


@settings(max_examples=35, deadline=None)
@given(st.text(alphabet=st.characters(blacklist_categories=("Cs",)), min_size=1, max_size=120).filter(str.strip))
def test_unicode_revision_canonical_bytes_and_content_identity_roundtrip(question):
    original = next_revision(content=content(question=question))
    encoded = revision_bytes(original)
    assert encoded.isascii() and encoded.endswith(b"\n")
    restored = InvestigationRevision.model_validate_json(encoded)
    assert restored == original and restored.content.question == question
    assert revision_bytes(restored) == encoded


@settings(max_examples=25, deadline=None)
@given(st.integers(1, 12), st.integers(0, 100))
def test_every_missing_suffix_fails_against_the_retained_full_head(count, selector):
    revisions = []
    for index in range(count):
        revisions.append(next_revision(revisions, content=content(title=f"Revision {index}")))
    head = head_for(INV, revisions)
    with pytest.raises(ValueError, match="complete revision snapshot"):
        project(head, revisions[:selector % count])
    assert project(head, revisions).head.count == count


@settings(max_examples=35, deadline=None)
@given(st.text(alphabet=st.characters(blacklist_categories=("Cs",)), min_size=1, max_size=100).filter(str.strip))
def test_outcome_cannot_be_rebound_to_a_changed_plan(description):
    original, altered = plan(description=description), plan(description=description + " (changed)")
    assert original.plan_id != altered.plan_id
    reported = {"test_id": "t1", "plan": altered, "status": "reported", "result": {
        "plan_id": original.plan_id, "result": "inconclusive", "summary": "An inconclusive report",
        "reported_by": ACTOR, "occurred": {"precision": "unknown"}}}
    with pytest.raises(ValueError, match="exact plan"):
        InvestigationTest.model_validate(reported)
    reported["plan"] = original
    assert InvestigationTest.model_validate(reported).result.plan_id == original.plan_id
