"""The Bridge name for aiohikvision's public error base and ISAPI faults."""

from __future__ import annotations

from aiohikvision.errors import HikvisionError as BridgeFault
from aiohikvision.isapi.wire.faults import (
    AuthHiccup,
    BadCredentials,
    DeviceRejected,
    Forbidden,
    InsecureAuth,
    LockedOut,
    NameNotResolved,
    NotIsapi,
    TlsUntrusted,
    Unreachable,
    Unsupported,
    detail,
)
from homeassistant.exceptions import HomeAssistantError

from ..const import DOMAIN

__all__ = [
    "AuthHiccup",
    "BadCredentials",
    "BridgeFault",
    "DeviceRejected",
    "Forbidden",
    "InsecureAuth",
    "LockedOut",
    "NameNotResolved",
    "NotIsapi",
    "TlsUntrusted",
    "Unreachable",
    "Unsupported",
    "detail",
    "write_error",
]


def write_error(err: BridgeFault, reason: str | None = None) -> HomeAssistantError:
    """What Home Assistant shows when the device refused a change or an action.

    A missing right of the account has its own text: it says what to do, unlike the kind of
    the error (#122).
    """
    if isinstance(err, Forbidden):
        return HomeAssistantError(translation_domain=DOMAIN, translation_key="write_forbidden")
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="write_failed",
        translation_placeholders={"reason": reason or type(err).__name__},
    )
