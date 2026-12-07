"""US phone numbers: parsing what people type into E.164 (+1XXXXXXXXXX)."""

from __future__ import annotations

import re

E164_US = re.compile(r"\+1\d{10}")
_LOOSE_US = re.compile(r"\+?1?[\s.-]?\(?(\d{3})\)?[\s.-]?(\d{3})[\s.-]?(\d{4})")


def is_e164(number: str | None) -> bool:
    return bool(number) and bool(E164_US.fullmatch(number))


def to_e164(text: str | None) -> str | None:
    """The first US number in `text` ("585 555 0123", "(585) 555-0123", "+1 585...") as +1XXXXXXXXXX."""
    m = _LOOSE_US.search(text or "")
    return f"+1{m.group(1)}{m.group(2)}{m.group(3)}" if m else None
