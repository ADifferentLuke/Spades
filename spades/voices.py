"""The voices the agent can speak with, and how each maps onto Vapi's voice settings."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Voice:
    key: str                 # what's saved in settings.json ("Clara", "cartesia:Leo")
    name: str                # what the voice calls itself
    provider: str            # Vapi voice provider
    voice_id: str            # the provider's id for this voice
    description: str
    emotive: bool = False    # can change tone of voice with <emotion/> tags
    has_v2: bool = False     # Vapi's cheaper "Version 2" exists for this voice

    def vapi_config(self) -> dict:
        """Vapi voice settings. Vapi voices use the cheaper Version 2 where they have one.

        (Vapi's text formatting stays on: turning it off for Cartesia lost the tone changes in testing.)
        """
        cfg = {"provider": self.provider, "voiceId": self.voice_id}
        if self.provider == "vapi" and self.has_v2:
            cfg["version"] = 2
        return cfg


def _vapi(name: str, description: str, has_v2: bool) -> Voice:
    # Vapi voices keep their plain name as the key, so older settings files still work.
    return Voice(name, name, "vapi", name, description, has_v2=has_v2)


def _cartesia(name: str, voice_id: str) -> Voice:
    return Voice(f"cartesia:{name}", name, "cartesia", voice_id,
                 "expressive, can change tone", emotive=True)


# Vapi's built-in voices (from docs.vapi.ai).
VAPI_VOICES = (
    _vapi("Elliot", "Male · Canadian · young · natural, calm", True),
    _vapi("Clara", "Female · American · natural, professional", True),
    _vapi("Godfrey", "Male · American · young · natural, professional", True),
    _vapi("Kai", "Male · American · natural, helpful", True),
    _vapi("Mia", "Female · American · professional, articulate", False),
    _vapi("Leo", "Male · American · authoritative, deep", False),
    _vapi("Tara", "Female · American · conversational, clear", False),
    _vapi("Emma", "Female · American · young · natural, friendly", True),
    _vapi("Layla", "Female · American · young · natural, friendly", True),
    _vapi("Savannah", "Female · American · young · natural, friendly", True),
    _vapi("Neil", "Male · American · young · natural, friendly", True),
    _vapi("Nico", "Male · American · young · natural, friendly", True),
    _vapi("Sid", "Male · American · young · natural, calm", True),
    _vapi("Leah", "Female · American · warm, gentle", False),
    _vapi("Zoe", "Female · American · calm, soothing", False),
    _vapi("Jess", "Female · American · energetic, youthful", False),
    _vapi("Zac", "Male · American · enthusiastic, dynamic", False),
    _vapi("Dan", "Male · British · friendly, casual", False),
    _vapi("Gustavo", "Male · Latin American · bright, casual", False),
    _vapi("Naina", "Female · Indian American · young · natural, friendly", True),
    _vapi("Rohan", "Male · Indian American · bright, energetic", False),
    _vapi("Sagar", "Male · Indian American · young · natural, friendly", True),
)

# Cartesia voices through Vapi's built-in Cartesia integration (no Cartesia account needed).
# These are the voices Cartesia recommends for emotion control (docs.cartesia.ai).
CARTESIA_VOICES = (
    _cartesia("Leo", "0834f3df-e650-4766-a20c-5a93a43aa6e3"),
    _cartesia("Jace", "6776173b-fd72-460d-89b3-d85812ee518d"),
    _cartesia("Kyle", "c961b81c-a935-4c17-bfb3-ba2239de8c2f"),
    _cartesia("Gavin", "f4a3a8e4-694c-4c45-9ca0-27caf97901b5"),
    _cartesia("Maya", "cbaf8084-f009-4838-a096-07ee2e6612b1"),
    _cartesia("Tessa", "6ccbfb76-1fc6-48f7-b71d-91ac6298247b"),
    _cartesia("Dana", "cc00e582-ed66-4004-8336-0175b85c85f6"),
    _cartesia("Marian", "26403c37-80c1-4a1a-8692-540551ca2ae5"),
)

ALL_VOICES = VAPI_VOICES + CARTESIA_VOICES
_BY_KEY = {v.key: v for v in ALL_VOICES}


def get(key: str) -> Voice | None:
    return _BY_KEY.get(key)


def exists(key: str) -> bool:
    return key in _BY_KEY


def resolve(provider: str, voice_id: str) -> Voice:
    """The catalog voice for a picker key, or an ad-hoc voice for a raw provider + id (CLI flags)."""
    return _BY_KEY.get(voice_id) or Voice(voice_id, voice_id, provider, voice_id, "")
