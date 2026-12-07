"""Spades: a personal phone-call agent.

Describe a call in plain English; an AI planner researches it and writes a call brief, you approve
it, and a voice agent (through Vapi) places the call and reports back.

Package layout (dependencies point downwards only):

    cli, webui/          entry points (terminal and local web page)
    app                  composition root: builds and wires every service
    planner, calling/    application services (planning a call, placing a call)
    brief, reports,      domain objects and their on-disk stores
    voices, prompts
    credentials,         infrastructure (secrets, preferences, files, HTTP clients)
    preferences,
    storage, integrations/
    config, errors,      shared leaf modules
    phone
"""

__version__ = "2.0.0"
