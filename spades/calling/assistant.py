"""Builds the Vapi assistant configurations: the call agent, the handoff screener, and voice previews."""

from __future__ import annotations

from .. import voices
from ..brief import Brief
from ..config import CallOptions
from ..prompts import PromptLibrary
from ..voices import Voice

BRIEF_HEADING = "# The brief for THIS call"


class AssistantFactory:
    def __init__(self, prompts: PromptLibrary):
        self._prompts = prompts

    # -- the call agent --------------------------------------------------------------------
    def call_agent(self, brief: Brief, options: CallOptions, handoff_phone: str = "") -> dict:
        """The agent that places a call following `brief`.

        Handoff is wired in only when the brief allows it and `handoff_phone` is set.
        """
        voice = voices.resolve(options.voice_provider, options.voice_id)
        tools: list[dict] = [{"type": "dtmf"}, {"type": "endCall"}]
        sections = [self._prompts.call_rules]
        if brief.allows_handoff and handoff_phone:
            tools.append(self.handoff_tool(handoff_phone, options.voice_model))
            sections.append(self._prompts.handoff_rules)
        else:
            sections.append(self._prompts.no_handoff_rules)
        if voice.emotive and options.emotion_tags:
            sections.append(self._prompts.emotion_rules)
        system = "\n\n".join(sections) + f"\n\n{BRIEF_HEADING}\n\n" + brief.text

        return {
            "name": "Personal call agent",
            # Stay quiet until the other side speaks, so the agent never talks over a greeting.
            "firstMessageMode": "assistant-waits-for-user",
            "model": {
                "provider": "openai",
                "model": options.voice_model,
                "temperature": 0.4,
                "messages": [{"role": "system", "content": system}],
                "tools": tools,
            },
            "voice": voice.vapi_config(),
            "maxDurationSeconds": options.max_minutes * 60,
            "silenceTimeoutSeconds": options.silence_timeout,
            "endCallMessage": "Thank you, goodbye.",
            "artifactPlan": {"recordingEnabled": True},
            "analysisPlan": {
                "summaryPrompt": self._prompts.call_summary,
                "structuredDataPrompt": "Extract the outcome of this call.",
                "structuredDataSchema": self._prompts.outcome_schema,
            },
        }

    def handoff_tool(self, phone: str, voice_model: str) -> dict:
        """transferCall tool that rings you, screens for voicemail, and falls back to the agent."""
        return {
            "type": "transferCall",
            "messages": [{"type": "request-start", "content": "Thank you. One moment please."}],
            "destinations": [{
                "type": "number",
                "number": phone,
                "description": "The account holder's own phone. Use only as the handoff rules say, "
                               "after the representative has agreed to hold.",
                "transferPlan": {
                    "mode": "warm-transfer-experimental",
                    "summaryPlan": {
                        "enabled": True,
                        "timeoutSeconds": 8,
                        "messages": [
                            {"role": "system", "content": self._prompts.handoff_summary},
                            {"role": "user", "content": "Here is the call so far:\n{{transcript}}"},
                        ],
                    },
                    "transferAssistant": {
                        "firstMessage": "Hi, it's your call agent. The representative on your call needs "
                                        "you on the line. Say connect me to join, or not now if you can't.",
                        # Wait for a greeting before speaking. If it's a voicemail greeting, the
                        # screener hears it and cancels.
                        "firstMessageMode": "assistant-waits-for-user",
                        "maxDurationSeconds": 90,
                        "silenceTimeoutSeconds": 30,
                        "assistantHooksInheritEnabled": False,
                        "model": {"provider": "openai", "model": voice_model,
                                  "messages": [{"role": "system", "content": self._prompts.handoff_screener}]},
                    },
                    # No answer, a decline, or voicemail: back to the agent, and the call continues.
                    "fallbackPlan": {"message": "Sorry about that, the account holder isn't available right now.",
                                     "endCallEnabled": False},
                },
            }],
        }

    # -- voice previews --------------------------------------------------------------------
    @staticmethod
    def voice_preview(voice: Voice, emotion_tags: bool, voice_model: str) -> dict:
        """A short call that lets you hear `voice`. Expressive voices also demo a frustrated tone."""
        first_message, prompt = (_emotive_preview(voice) if voice.emotive and emotion_tags
                                 else _plain_preview(voice))
        return {
            "name": "Voice preview",
            "firstMessage": first_message,
            # Wait for you to answer and say hello, so the start isn't cut off.
            "firstMessageMode": "assistant-waits-for-user",
            "model": {"provider": "openai", "model": voice_model, "temperature": 0,
                      "messages": [{"role": "system", "content": prompt}],
                      "tools": [{"type": "endCall"}]},
            "voice": voice.vapi_config(),
            "maxDurationSeconds": 90,
            "silenceTimeoutSeconds": 15,
            "artifactPlan": {"recordingEnabled": False},
            "analysisPlan": {"summaryPrompt": "", "successEvaluationPrompt": ""},
        }


def _plain_preview(voice: Voice) -> tuple[str, str]:
    first = (f"Hi, this is {voice.name}. This is how I'll sound when I call companies for you. "
             "I'll stay polite and calm, and firm when I need to be. "
             "If you like my voice, pick me in Settings. Goodbye!")
    prompt = ("You are a voice preview. After your sample, whatever the person says, reply "
              "only 'Thanks for listening, goodbye.' and immediately use the endCall tool.")
    return first, prompt


def _emotive_preview(voice: Voice) -> tuple[str, str]:
    first = (f"Hi, this is {voice.name}. This is my normal, calm voice when I call companies for "
             "you. Now say push back, and I'll show you how I sound when a company keeps "
             "saying no.")
    prompt = (
        "You are a voice preview with exactly two more replies, then you hang up.\n"
        "Your next reply, whatever the person says, must be exactly:\n"
        '<emotion value="angry"/> Honestly, this is really frustrating. I\'ve asked three times '
        "now, and I need a real answer today, not another no.\n"
        "Your reply after that, whatever they say, must be exactly:\n"
        '<emotion value="calm"/> That was my frustrated voice. If you heard the words emotion or '
        "angry read out loud, turn off tone changes in Settings. Thanks for listening, goodbye.\n"
        "Then immediately use the endCall tool.")
    return first, prompt
