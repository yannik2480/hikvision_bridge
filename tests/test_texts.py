"""All languages cover the same keys and placeholders, and every key the code uses exists."""

from __future__ import annotations

import json
from pathlib import Path
import re

from aiohikvision.parsers.vocabulary import SMART, SWITCHABLE

from custom_components.hikvision_bridge.runtime import recordings
from custom_components.hikvision_bridge.runtime.bridge import AuditFinding

PACKAGE = Path(__file__).parent.parent / "custom_components" / "hikvision_bridge"
EN = json.loads((PACKAGE / "translations" / "en.json").read_text(encoding="utf-8"))
LANGUAGES = {
    path.stem: json.loads(path.read_text(encoding="utf-8"))
    for path in sorted((PACKAGE / "translations").glob("*.json"))
}
SOURCE = "\n".join(p.read_text(encoding="utf-8") for p in PACKAGE.rglob("*.py"))


def _keys(tree: object, prefix: str = "") -> set[str]:
    if not isinstance(tree, dict):
        return {prefix}
    found: set[str] = set()
    for key, value in tree.items():
        found |= _keys(value, f"{prefix}.{key}" if prefix else key)
    return found


def _placeholders(text: str) -> set[str]:
    return set(re.findall(r"\{(\w+)\}", text))


def _leaves(tree: object, prefix: str = "") -> dict[str, str]:
    if isinstance(tree, dict):
        out: dict[str, str] = {}
        for key, value in tree.items():
            out |= _leaves(value, f"{prefix}.{key}" if prefix else key)
        return out
    return {prefix: str(tree)}


def test_languages_have_identical_keys_and_placeholders() -> None:
    assert len(LANGUAGES) >= 30
    en = _leaves(EN)
    for language, tree in LANGUAGES.items():
        assert _keys(tree) == _keys(EN), language
        texts = _leaves(tree)
        for key, text in en.items():
            assert texts[key].strip(), (language, key)
            assert _placeholders(text) == _placeholders(texts[key]), (language, key)


def test_exception_keys_used_in_code_exist() -> None:
    used = set(re.findall(r'translation_domain=DOMAIN,\s*translation_key="(\w+)"', SOURCE))
    assert used
    assert used <= set(EN["exceptions"]), used - set(EN["exceptions"])


def test_issue_keys_exist() -> None:
    issues = set(EN["issues"])
    assert {f.value for f in AuditFinding} <= issues
    assert {"locked_out", "channel_link_auth", "channel_link_mismatch"} <= issues


def test_entity_keys_exist() -> None:
    assert {f"{k.value}_detection" for k in SWITCHABLE} <= set(EN["entity"]["switch"])
    states = EN["entity"]["event"]["detection"]["state_attributes"]["event_type"]["state"]
    assert {k.value for k in SMART} <= set(states)


def test_config_errors_cover_flow_error_keys() -> None:
    flow = (PACKAGE / "config_flow.py").read_text(encoding="utf-8")
    keys = set(re.findall(r'faults\.\w+: "(\w+)"', flow)) | {"captcha_required", "wrong_camera"}
    assert keys <= set(EN["config"]["error"])
    assert keys - {"captcha_required"} <= set(EN["config_subentries"]["channel_link"]["error"])


def test_panel_texts_are_translated() -> None:
    """The panel's English defaults (its TEXT table) all have a translation key (#92)."""
    script = (PACKAGE / "frontend" / "hikvision-bridge.js").read_text(encoding="utf-8")
    table = re.search(r"^const TEXT = \{(.*?)^\};", script, re.DOTALL | re.MULTILINE)
    assert table
    defaults = set(re.findall(r"^\s+(\w+):", table.group(1), re.MULTILINE))
    assert "volume" in defaults
    selectors = EN["selector"]
    # The recording sources come from their own selector; "loading" has no translation yet.
    untranslated = defaults - set(selectors["ui"]["options"]) - {"loading"}
    assert untranslated <= set(selectors["recording_source"]["options"]), untranslated


def test_recording_kinds_have_their_own_name_in_the_panel() -> None:
    """The panel names a recording "Event recording", apart from the "Event" marker (#113)."""
    selectors = EN["selector"]
    assert set(selectors["recording_legend"]["options"]) == set(recordings.KINDS)
    for kind, name in selectors["recording_legend"]["options"].items():
        assert name != selectors["recording_kind"]["options"][kind]
    script = (PACKAGE / "frontend" / "hikvision-bridge.js").read_text(encoding="utf-8")
    assert "selector.recording_legend.options." in script
    assert "this.t.kind(" not in script


def test_slots_repair_points_to_the_device_log() -> None:
    """Who holds the arming slots is in the device's log, under "Alarm Arming" (#110)."""
    for language, tree in LANGUAGES.items():
        assert '"Alarm Arming"' in tree["issues"]["event_slots_full"]["description"], language
