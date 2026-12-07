"""Composition root: builds every service once and wires them together.

Both entry points (the CLI and the web page) start from `App.create()`, so they share exactly the
same behavior. Tests build an App around a temporary folder and fake clients.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import voices
from .brief import BriefStore
from .calling import AssistantFactory, CallService
from .config import KEYRING_SERVICE, CallOptions, Paths
from .credentials import OPENAI_API_KEY, VAPI_API_KEY, CredentialStore, EnvFile, KeyringBackend
from .integrations import OpenAIClient, VapiClient
from .planner import Planner
from .preferences import Preferences
from .prompts import PromptLibrary
from .reports import ReportStore
from .storage import lock_down, restrict_new_files
from .verification import KeyVerifier


@dataclass
class App:
    paths: Paths
    credentials: CredentialStore
    preferences: Preferences
    prompts: PromptLibrary
    briefs: BriefStore
    reports: ReportStore
    planner: Planner
    calls: CallService
    verifier: KeyVerifier

    @classmethod
    def create(cls, paths: Paths | None = None, credentials: CredentialStore | None = None,
               openai: OpenAIClient | None = None, vapi: VapiClient | None = None) -> "App":
        paths = paths or Paths()
        restrict_new_files()
        lock_down(paths.private_dirs)

        if credentials is None:
            credentials = CredentialStore(KeyringBackend(KEYRING_SERVICE), EnvFile(paths.env_file)).load()
        openai = openai or OpenAIClient(lambda: credentials.get(OPENAI_API_KEY))
        vapi = vapi or VapiClient(lambda: credentials.get(VAPI_API_KEY))
        prompts = PromptLibrary(paths.prompts, paths.example_brief)
        defaults = CallOptions()

        return cls(
            paths=paths,
            credentials=credentials,
            preferences=Preferences(paths.preferences),
            prompts=prompts,
            briefs=BriefStore(paths.briefs),
            reports=ReportStore(paths.reports),
            planner=Planner(openai, prompts, lambda: bool(credentials.handoff_phone), defaults.planner_model),
            calls=CallService(vapi, AssistantFactory(prompts), credentials),
            verifier=KeyVerifier(openai, vapi),
        )

    def call_options(self, **overrides) -> CallOptions:
        """Call options using the voice and tone setting chosen in Settings, plus any overrides."""
        options = CallOptions(voice_id=self.preferences.voice_key,
                              emotion_tags=self.preferences.emotion_tags)
        return options.with_(**overrides) if overrides else options

    def emotion_enabled(self, voice_key: str) -> bool:
        """True if this voice can change tone and that's turned on in Settings."""
        voice = voices.get(voice_key)
        return bool(voice and voice.emotive) and self.preferences.emotion_tags
