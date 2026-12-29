"""The plate blueprint opens for known plates only, and never for a replayed event."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA
from homeassistant.components.blueprint import Blueprint, BlueprintInputs
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import load_yaml_dict
import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

BLUEPRINT = Path(__file__).parent.parent / "blueprints/automation/hikvision_bridge/plate_gate.yaml"
EVENT = "event.driveway_detection"
BEFORE = "2026-12-29T10:00:00.000+00:00"
NOW = "2026-12-29T10:05:00.000+00:00"


async def _opened(
    hass: HomeAssistant, inputs: dict, attributes: dict, before: str | None = BEFORE
) -> int:
    """Set the automation up, let one detection happen and count the runs of the actions."""
    calls = async_mock_service(hass, "switch", "turn_on")
    if before is not None:
        hass.states.async_set(EVENT, before, {})
    blueprint = Blueprint(
        await hass.async_add_executor_job(load_yaml_dict, str(BLUEPRINT)),
        path="hikvision_bridge/plate_gate.yaml",
        expected_domain="automation",
        schema=AUTOMATION_BLUEPRINT_SCHEMA,
    )
    filled = BlueprintInputs(
        blueprint,
        {
            "use_blueprint": {
                "path": "hikvision_bridge/plate_gate.yaml",
                "input": {
                    "detection_event": EVENT,
                    "open_actions": [
                        {"action": "switch.turn_on", "target": {"entity_id": "switch.gate"}}
                    ],
                    "cooldown": 0,
                    **inputs,
                },
            }
        },
    )
    filled.validate()
    config = {"alias": "Gate", **filled.async_substitute()}
    assert await async_setup_component(hass, "automation", {"automation": config})
    await hass.async_block_till_done()
    assert hass.states.get("automation.gate").state == "on"
    hass.states.async_set(EVENT, NOW, {"event_type": "anpr", "confidence": 97, **attributes})
    await hass.async_block_till_done()
    return len(calls)


@pytest.mark.parametrize(
    ("inputs", "attributes", "expected"),
    [
        ({}, {"plate": "B AB 1234", "list": "allow"}, 1),
        ({}, {"plate": "B AB 1234", "list": None}, 0),
        ({"use_camera_list": False}, {"plate": "B AB 1234", "list": "allow"}, 0),
        ({"plates": ["b-ab 1234"]}, {"plate": "BAB1234"}, 1),
        ({"plates": ["MÜ X 1"]}, {"plate": "müx1"}, 1),
        ({"plates": ["B AB 123"]}, {"plate": "BAB1234"}, 0),
        ({"plates": ["B AB 1234"]}, {"plate": "BAB1234", "list": "block"}, 0),
        ({"plates": ["", "-"]}, {"plate": ""}, 0),
        ({"plates": ["", "-"]}, {"plate": None}, 0),
        ({}, {"plate": "BAB1234", "list": "allow", "confidence": 60}, 0),
        ({}, {"plate": "BAB1234", "list": "allow", "confidence": None}, 0),
        ({"min_confidence": 0}, {"plate": "BAB1234", "list": "allow", "confidence": None}, 1),
        ({}, {"plate": "BAB1234", "list": "allow", "event_type": "motion"}, 0),
    ],
)
async def test_only_known_plates_open(
    hass: HomeAssistant, inputs: dict, attributes: dict, expected: int
) -> None:
    assert await _opened(hass, inputs, attributes) == expected


@pytest.mark.parametrize(("before", "expected"), [("unavailable", 0), (None, 0), ("unknown", 1)])
async def test_an_event_that_only_comes_back_does_not_open(
    hass: HomeAssistant, before: str | None, expected: int
) -> None:
    allowed = {"plate": "BAB1234", "list": "allow"}
    assert await _opened(hass, {}, allowed, before) == expected
