"""Committed JSON Schemas (input for frontend type generation) must match the code."""

from toyotascan.cli import main

from .conftest import ROOT


def test_committed_schemas_are_current(tmp_path):
    assert main(["export-schemas", str(tmp_path)]) == 0
    committed = ROOT / "schemas"
    generated = sorted(p.name for p in tmp_path.iterdir())
    assert generated == sorted(p.name for p in committed.glob("*.schema.json"))
    for name in generated:
        assert (tmp_path / name).read_text() == (committed / name).read_text(), (
            f"schemas/{name} is stale; run: toyotascan export-schemas schemas"
        )
