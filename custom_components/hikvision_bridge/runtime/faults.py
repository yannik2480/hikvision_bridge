"""The Bridge name for aiohikvision's public error base and ISAPI faults."""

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
]
