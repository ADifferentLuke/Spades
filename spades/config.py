"""Static configuration: where files live, service endpoints, and per-call options."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

OPENAI_BASE = "https://api.openai.com"
VAPI_BASE = "https://api.vapi.ai"
# Vapi sits behind Cloudflare, which blocks the default "Python-urllib" agent (error 1010).
USER_AGENT = "callagent/1.0 (+personal phone agent)"

DEFAULT_PLANNER_MODEL = "gpt-6.2-astra"   # any OpenAI model that supports web search
DEFAULT_VOICE_MODEL = "gpt-4o"            # pick from the OpenAI models Vapi lists
DEFAULT_VOICE = "Elliot"
MAX_PLANNING_ROUNDS = 6                   # terminal flow only; the web page lets you keep going

KEYRING_SERVICE = "spades-call-agent"


@dataclass(frozen=True)
class Paths:
    """Every location the app reads from or writes to, relative to one project root."""

    root: Path = PROJECT_ROOT

    @property
    def env_file(self) -> Path:
        return self.root / ".env"

    @property
    def preferences(self) -> Path:
        return self.root / "settings.json"

    @property
    def prompts(self) -> Path:
        return self.root / "prompts"

    @property
    def example_brief(self) -> Path:
        return self.root / "examples" / "wm_yard_waste.md"

    @property
    def web_assets(self) -> Path:
        return self.root / "web"

    @property
    def briefs(self) -> Path:
        return self.root / "briefs"

    @property
    def reports(self) -> Path:
        return self.root / "call_reports"

    @property
    def sessions(self) -> Path:
        return self.root / "sessions"

    @property
    def private_dirs(self) -> tuple[Path, ...]:
        """Folders holding account details, transcripts and recording links."""
        return (self.sessions, self.briefs, self.reports)

    def relative(self, path: Path) -> str:
        """`path` relative to the project root, as stored in session files and shown on the page."""
        return str(path.relative_to(self.root))


@dataclass(frozen=True)
class CallOptions:
    """How a call is placed. The CLI overrides these with flags; the web page uses Settings."""

    planner_model: str = DEFAULT_PLANNER_MODEL
    voice_model: str = DEFAULT_VOICE_MODEL
    voice_provider: str = "vapi"
    voice_id: str = DEFAULT_VOICE            # a catalog key ("Clara", "cartesia:Leo") or a raw id
    emotion_tags: bool = True                # only matters for voices that can change tone
    max_minutes: int = 45
    silence_timeout: int = 600               # seconds; holds can be long and silent

    def with_(self, **changes) -> "CallOptions":
        return replace(self, **changes)
