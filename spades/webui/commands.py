"""Text commands understood once a plan is ready.

The plan card's buttons send these same words, so typing them works too:

    call | call it | call now | go | dial | yes call | place the call   dial the plan's number
    test 212 555 0199                                                   dial a test number instead
    number 800 555 1234                                                 change the number to call
    handoff on | handoff off                                            allow or forbid handoff

Anything else is sent to the planner as a change request.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Union

CALL_WORDS = frozenset({"call", "call it", "call now", "go", "dial", "yes call", "place the call"})


@dataclass(frozen=True)
class Dial:
    test_number_text: str | None = None      # what was typed after "test", for a test call

    @property
    def test(self) -> bool:
        return self.test_number_text is not None


@dataclass(frozen=True)
class SetNumber:
    text: str


@dataclass(frozen=True)
class SetHandoff:
    on: bool


Command = Union[Dial, SetNumber, SetHandoff]


def parse(text: str) -> Command | None:
    text = text.strip()
    low = text.lower().strip(" .!")
    if low in CALL_WORDS:
        return Dial()
    if low.startswith("test "):
        return Dial(test_number_text=text[5:])
    if low in ("handoff on", "handoff off"):
        return SetHandoff(on=low.endswith("on"))
    if low.startswith("number "):
        return SetNumber(text)
    return None
