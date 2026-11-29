"""The Bridge name for aiohikvision's public error base and ISAPI faults."""

from aiohikvision.errors import HikvisionError as BridgeFault
from aiohikvision.isapi.wire.faults import (
    AuthHiccup,
    BadCredentials,
    DeviceRejected,
    Forbidden,
    LockedOut,
    NameNotResolved,
    NotIsapi,
    InsecureAuth,
    TlsUntrusted,
    Unreachable,
    Unsupported,
    detail,
)

__all__ = [
    "AuthHiccup",
    "BadCredentials",
    "BridgeFault",
    "DeviceRejected",
    "Forbidden",
    "LockedOut",
    "NameNotResolved",
    "NotIsapi",
    "InsecureAuth",
    "TlsUntrusted",
    "Unreachable",
    "Unsupported",
    "detail",
]
