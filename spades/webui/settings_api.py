"""Settings: keys (never sent back to the page in full), handoff phone, voice, and voice previews."""

from __future__ import annotations

from .. import voices
from ..app import App
from ..credentials import ALL, HANDOFF_PHONE, OPTIONAL, REQUIRED
from ..errors import CallAgentError
from ..phone import to_e164
from ..verification import Check

TRUTHY = ("1", "true", "on", "yes")


def _masked(value: str) -> str:
    return ("…" + value[-4:]) if len(value) > 8 else ("set" if value else "")


def settings_view(app: App) -> dict:
    creds, prefs = app.credentials, app.preferences
    fields = [{"name": s.name, "label": s.label, "where": s.help, "set": bool(creds.get(s.name)),
               "secret": True, "masked": _masked(creds.get(s.name))} for s in REQUIRED]
    # Optional settings aren't secret: shown in full; blank turns the feature off.
    fields += [{"name": s.name, "label": s.label, "where": s.help, "secret": False, "optional": True,
                "value": creds.handoff_phone if s.name == HANDOFF_PHONE else creds.get(s.name)}
               for s in OPTIONAL]
    return {"configured": creds.configured, "fields": fields, "store": creds.location,
            "handoff_phone": creds.handoff_phone, "voice": prefs.voice_key,
            "voices": [{"id": v.key, "name": v.name, "provider": v.provider, "desc": v.description,
                        "emotive": v.emotive} for v in voices.ALL_VOICES],
            "emotion_tags": prefs.emotion_tags}


def save_settings(app: App, values: dict, force: bool) -> dict:
    creds = app.credentials
    voice = str(values.get("voice") or "").strip()
    if voice and not voices.exists(voice):
        return {"saved": False, "error": f"Unknown voice: {voice}"}

    keys = {s.name: str(values.get(s.name) or "").strip() for s in REQUIRED}
    merged = {name: keys[name] or creds.get(name) for name in keys}
    empty = [s.label for s in REQUIRED if not merged[s.name]]
    if empty:
        return {"saved": False, "error": "Please fill in: " + ", ".join(empty)}

    phone_raw = str(values.get(HANDOFF_PHONE) or "").strip()
    phone = to_e164(phone_raw) if phone_raw else ""
    if phone_raw and not phone:
        return {"saved": False, "error": "Your phone for handoffs doesn't look like a US number. "
                                         "Try 585 555 0123, or leave it blank to turn handoffs off."}

    result = app.verifier.verify(*(merged[s.name] for s in REQUIRED))
    checks = dict(result.checks)
    if phone:
        checks[HANDOFF_PHONE] = (Check(False, "That's your agent's own calling number. Use your personal phone.")
                                 if phone == result.from_number else Check(True, f"Handoffs will ring {phone}."))
    results = {name: c.to_dict() for name, c in checks.items()}
    if result.from_number:
        results["from_number"] = result.from_number

    if not force and any(checks[s.name].ok is False for s in ALL if s.name in checks):
        return {"saved": False, "results": results, "can_force": True}

    changed = {k: v for k, v in keys.items() if v}
    if phone:
        changed[HANDOFF_PHONE] = phone
    else:
        creds.clear(HANDOFF_PHONE)
    stored_in = creds.save(changed) if changed else creds.location
    if voice:
        tags = values.get("emotion_tags")
        app.preferences.set_voice(voice, None if tags is None else str(tags).lower() in TRUTHY)
    return {"saved": True, "results": results, "stored_in": stored_in, **settings_view(app)}


def preview_voice(app: App, voice: str, number_text: str, emotion_tags: bool | None) -> dict:
    """Ring a phone so you can hear a voice. Uses your handoff phone unless a number is given."""
    if not app.credentials.configured:
        return {"ok": False, "message": "Save your keys first, then try Hear it."}
    v = voices.get(voice)
    if not v:
        return {"ok": False, "message": f"Unknown voice: {voice}"}
    number = to_e164(number_text) if number_text else app.credentials.handoff_phone
    if not number:
        return {"ok": False, "need_number": True, "message": "Which phone should I ring?"}
    if emotion_tags is None:
        emotion_tags = app.emotion_enabled(voice)
    try:
        app.calls.preview_voice(voice, number, emotion_tags, app.call_options().voice_model)
    except CallAgentError as e:
        return {"ok": False, "message": str(e)}
    return {"ok": True, "message": f"Calling {number} now. Answer and say hello, then {v.name} starts. "
                                   "It hangs up on its own."}
