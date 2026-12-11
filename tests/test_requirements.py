"""The aiohikvision range of the manifest, against the tests and the changelog.

Home Assistant installs a requirement only when the installed release does not match
it, and installs one release of a package for every integration. A range whose floor
lacks something the integration calls leaves that release in place and the integration
fails to set up; so the floor is what CI tests on too (tests.yml), and it must accept
the release Hikvision Virtual Indoor Station pins, or Home Assistant reinstalls the
library over the other integration's at each start.

The ceiling may reach one minor past the next: aiohikvision says in its changelog
("Deprecated") what its next minor removes, and once the integration uses none of it the
range opens to that minor, so that the other integration can move to it first.
"""

from __future__ import annotations

from importlib.metadata import version
import json
from pathlib import Path
import re

from packaging.requirements import Requirement
from packaging.version import Version

ROOT = Path(__file__).parent.parent
MANIFEST = ROOT / "custom_components" / "hikvision_bridge" / "manifest.json"
REQUIREMENTS_TEST = ROOT / "requirements_test.txt"
CHANGELOG = ROOT / "CHANGELOG.md"
LIBRARY = "aiohikvision"

# How a changelog tells the release a change needs ("Requires aiohikvision 0.2.4.")
REQUIRES_LIBRARY = re.compile(rf"Requires {LIBRARY} (\d+\.\d+\.\d+)", re.IGNORECASE)


def _manifest_line() -> str:
    """The manifest's aiohikvision requirement, as written."""
    lines = json.loads(MANIFEST.read_text(encoding="utf-8"))["requirements"]
    (line,) = (line for line in lines if Requirement(line).name == LIBRARY)
    return line


def _floor_and_ceiling() -> tuple[Version, Version]:
    """The range's lowest release (`>=`) and the one it stops below (`<`)."""
    operators = {
        spec.operator: Version(spec.version) for spec in Requirement(_manifest_line()).specifier
    }
    assert set(operators) == {">=", "<"}, f"{_manifest_line()} is not a range >=X,<Y"
    return operators[">="], operators["<"]


def test_the_tests_require_what_the_manifest_does() -> None:
    tested = {
        line.strip()
        for line in REQUIREMENTS_TEST.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    assert _manifest_line() in tested


def test_the_range_stops_below_a_minor() -> None:
    floor, ceiling = _floor_and_ceiling()
    minors = tuple(Version(f"{floor.major}.{floor.minor + step}") for step in (1, 2))
    assert ceiling in minors


def test_the_tests_run_on_a_release_of_the_range() -> None:
    assert Requirement(_manifest_line()).specifier.contains(version(LIBRARY))


def test_no_change_needs_a_library_newer_than_the_floor() -> None:
    # The bridge may record none: its release notes are on GitHub.
    changelog = CHANGELOG.read_text(encoding="utf-8") if CHANGELOG.exists() else ""
    needed = [Version(v) for v in REQUIRES_LIBRARY.findall(changelog)]
    floor, _ = _floor_and_ceiling()
    assert all(v <= floor for v in needed), f"the changelog requires {max(needed)}"
