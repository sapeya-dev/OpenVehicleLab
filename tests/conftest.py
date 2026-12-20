from pathlib import Path

import pytest

from toyotascan.contracts import load_profile

ROOT = Path(__file__).resolve().parents[1]
SIM_PROFILE = ROOT / "profiles/simulation/camry-hybrid-2010-topology.sim.json"


@pytest.fixture(scope="session")
def profile():
    return load_profile(SIM_PROFILE)


@pytest.fixture
def profile_dict(profile):
    return profile.model_dump(mode="json")
