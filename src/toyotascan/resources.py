"""Locate bundled profiles and rule sets.

In a source checkout they live under ``profiles/`` at the repository root.
An installed wheel carries copies under ``<prefix>/share/toyotascan/``.
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]


def resource(relpath: str) -> Path:
    for base in (_REPO, Path(sys.prefix) / "share/toyotascan"):
        p = base / relpath
        if p.is_file():
            return p
    return _REPO / relpath  # the caller reports the missing file


def resource_dir(relpath: str) -> Path:
    for base in (_REPO, Path(sys.prefix) / "share/toyotascan"):
        p = base / relpath
        if p.is_dir():
            return p
    return _REPO / relpath


SIMULATION_PROFILE = resource("profiles/simulation/camry-hybrid-2010-topology.sim.json")
DEMONSTRATION_RULES = resource("profiles/rules/demonstration.rules.json")
CAPTURE_PLANS = resource_dir("profiles/capture")
