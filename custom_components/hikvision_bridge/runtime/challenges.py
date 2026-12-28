"""Login challenges whose text cannot be used (#139).

Some devices put bytes that are no UTF-8 into the realm of a ``WWW-Authenticate`` header, at
times only hours after they started. aiohttp hands them over as lone surrogates. Hashing the
realm then failed with a UnicodeEncodeError on every request, until the entry was reloaded.

Such a challenge cannot be answered: aiohttp leaves those bytes out when it sends the realm
back, so the answer would not fit its hash, and a device counts a wrong answer as a failed
login before it locks the account. It is left out here as if the device had sent none. The link
then asks for a new one without credentials, which costs no login attempt; if that one is
unusable too, the device counts as not reachable and is asked again at the next refresh.
"""

from __future__ import annotations

from aiohikvision.auth import digest
from aiohikvision.auth.digest import Challenge
from aiohikvision.isapi.wire import link
from aiohikvision.isapi.wire.scrub import scrubbed_logger

_LOGGER = scrubbed_logger(__name__)


def usable(challenge: Challenge) -> bool:
    """Whether every value of the challenge can be hashed and sent back."""
    try:
        "".join(challenge.params.values()).encode()
    except UnicodeEncodeError:
        return False
    return True


def pick(challenges: list[Challenge]) -> Challenge | None:
    """``digest.pick`` among the usable challenges; never down to basic for want of a digest."""
    fit = [c for c in challenges if usable(c)]
    if len(fit) == len(challenges):
        return digest.pick(challenges)
    _LOGGER.debug("The device sent a login challenge that is no valid text; it is left out")
    chosen = digest.pick(fit)
    return chosen if chosen is not None and chosen.scheme == "digest" else None


def install() -> None:
    """Let the links choose with :func:`pick`; safe to call again."""
    # Recheck when bumping aiohikvision: the link must still call the name in its module.
    link.pick = pick
