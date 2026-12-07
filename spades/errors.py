"""Exceptions raised by the call agent.

Library code raises these instead of exiting, so each entry point decides how to present them
(the CLI prints and exits; the web page shows an error message in the conversation).
"""

from __future__ import annotations


class CallAgentError(Exception):
    """Base class for every expected, user-presentable failure."""


class ConfigurationError(CallAgentError):
    """A required key or setting is missing or invalid."""


class ApiError(CallAgentError):
    """A remote API answered with an error status (or a body that isn't JSON)."""

    def __init__(self, method: str, url: str, status: int | None, detail: str):
        self.method, self.url, self.status, self.detail = method, url, status, detail
        super().__init__(f"API error {status} on {method} {url}:\n{detail}")

    @property
    def transient(self) -> bool:
        """True for errors worth retrying (rate limits and server-side failures)."""
        return self.status is not None and (self.status == 429 or self.status >= 500)


class NetworkError(CallAgentError):
    """The remote API couldn't be reached."""

    transient = True

    def __init__(self, method: str, url: str, reason: str):
        self.method, self.url, self.reason = method, url, reason
        super().__init__(f"Network error on {method} {url}: {reason}")


class PlannerError(CallAgentError):
    """The planner's reply couldn't be used."""


class BriefError(CallAgentError):
    """A brief isn't ready to be used for a call."""
