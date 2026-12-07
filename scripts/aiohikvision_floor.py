"""Print the manifest's aiohikvision requirement pinned at the floor of its range.

CI installs it over the newest release (tests.yml), so the tests also run on the
oldest release Home Assistant may leave installed: python scripts/aiohikvision_floor.py
gives, for instance, aiohikvision[isapi,scrambling]==0.2.4.
"""

from __future__ import annotations

import json
from pathlib import Path

from packaging.requirements import Requirement

MANIFEST = Path(__file__).parent.parent / "custom_components" / "hikvision_bridge" / "manifest.json"
LIBRARY = "aiohikvision"


def floor_requirement() -> str:
    """The aiohikvision requirement of the manifest, at its `>=` release."""
    lines = json.loads(MANIFEST.read_text(encoding="utf-8"))["requirements"]
    (requirement,) = (r for r in map(Requirement, lines) if r.name == LIBRARY)
    (floor,) = (spec.version for spec in requirement.specifier if spec.operator == ">=")
    extras = ",".join(sorted(requirement.extras))
    return f"{LIBRARY}[{extras}]=={floor}" if extras else f"{LIBRARY}=={floor}"


if __name__ == "__main__":
    print(floor_requirement())
