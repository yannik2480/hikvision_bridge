"""The snapshot blueprint reacts to new detections, not to an event that only comes back."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA
from homeassistant.components.blueprint import Blueprint, BlueprintInputs
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import load_yaml_dict
import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

BLUEPRINT = (
    Path(__file__).parent.parent / "blueprints/automation/hikvision_bridge/detection_snapshot.yaml"
)
EVENT = "event.driveway_detection"


@pytest.mark.parametrize(
    ("before", "kinds", "expected"),
    [
        ("2026-12-29T10:00:00.000+00:00", [], 1),
        ("unknown", [], 1),
        ("unavailable", [], 0),
        (None, [], 0),
        ("2026-12-29T10:00:00.000+00:00", ["motion"], 1),
        ("2026-12-29T10:00:00.000+00:00", ["intrusion"], 0),
    ],
)
async def test_snapshot_only_for_new_detections(
    hass: HomeAssistant, before: str | None, kinds: list[str], expected: int
) -> None:
    calls = async_mock_service(hass, "camera", "snapshot")
    if before is not None:
        hass.states.async_set(EVENT, before, {})
    blueprint = Blueprint(
        await hass.async_add_executor_job(load_yaml_dict, str(BLUEPRINT)),
        path="hikvision_bridge/detection_snapshot.yaml",
        expected_domain="automation",
        schema=AUTOMATION_BLUEPRINT_SCHEMA,
    )
    filled = BlueprintInputs(
        blueprint,
        {
            "use_blueprint": {
                "path": "hikvision_bridge/detection_snapshot.yaml",
                "input": {
                    "detection_event": EVENT,
                    "camera": "camera.driveway",
                    "notify_device": "0123456789abcdef0123456789abcdef",
                    "kinds": kinds,
                    "cooldown": 0,
                },
            }
        },
    )
    filled.validate()
    config = {"alias": "Snapshot", **filled.async_substitute()}
    # The phone notification needs a registered phone; the snapshot before it is enough here.
    config["actions"] = config["actions"][:1]
    assert await async_setup_component(hass, "automation", {"automation": config})
    await hass.async_block_till_done()
    assert hass.states.get("automation.snapshot").state == "on"
    hass.states.async_set(EVENT, "2026-12-29T10:05:00.000+00:00", {"event_type": "motion"})
    await hass.async_block_till_done()
    assert len(calls) == expected
