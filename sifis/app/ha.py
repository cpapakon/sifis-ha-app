"""Small client for the Home Assistant REST API, reached through the Supervisor."""

import os
import re
from datetime import datetime, timedelta, timezone

import requests

from speech import speakable

BASE = os.environ.get("SIFIS_HA_URL", "http://supervisor/core/api")
ROOT = BASE[:-len("/api")] if BASE.endswith("/api") else BASE
TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")


class HomeAssistant:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {TOKEN}"

    def _get(self, path, **params):
        r = self.session.get(f"{BASE}{path}", params=params or None, timeout=30)
        r.raise_for_status()
        return r.json()

    def _post(self, path, payload):
        r = self.session.post(f"{BASE}{path}", json=payload, timeout=30)
        r.raise_for_status()
        return r.json() if r.content else None

    def config(self):
        return self._get("/config")

    def states(self):
        return self._get("/states")

    def state(self, entity_id):
        return self._get(f"/states/{entity_id}")

    def call_service(self, domain, service, data):
        return self._post(f"/services/{domain}/{service}", data)

    def set_state(self, entity_id, state, attributes=None):
        return self._post(f"/states/{entity_id}", {"state": state, "attributes": attributes or {}})

    def fire_event(self, event_type, data=None):
        return self._post(f"/events/{event_type}", data or {})

    def template(self, text):
        r = self.session.post(f"{BASE}/template", json={"template": text}, timeout=30)
        r.raise_for_status()
        return r.text

    def history(self, entity_id, hours):
        start = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        data = self._get(
            f"/history/period/{start}",
            filter_entity_id=entity_id,
            minimal_response="",
            no_attributes="",
        )
        return data[0] if data else []

    def speech_to_text(self, engine, pcm, language):
        """Transcribe raw 16 kHz mono 16-bit PCM with an HA speech-to-text entity."""
        r = self.session.post(
            f"{BASE}/stt/{engine}",
            data=pcm,
            headers={"X-Speech-Content": (
                f"format=wav; codec=pcm; sample_rate=16000; bit_rate=16; "
                f"channel=1; language={language}")},
            timeout=60,
        )
        r.raise_for_status()
        out = r.json()
        if out.get("result") != "success":
            raise RuntimeError(f"speech-to-text {out.get('result')}")
        return (out.get("text") or "").strip()

    def text_to_speech(self, engine, text, language=None, voice=None, say_name=None):
        """Speak text with an HA text-to-speech entity; returns the audio bytes.

        say_name replaces the word "Sifis" in the spoken text only, e.g. with the
        Greek spelling so a Greek voice pronounces it properly.
        """
        # numbers as English words, no emoji or markdown; a Greek voice also gets
        # its "and" clauses split, as it slurs them
        text = speakable(text, greek_voice=str(language or "").lower().startswith("el"))
        if say_name:
            text = re.sub(r"\bSifis\b", say_name, text, flags=re.IGNORECASE)
        payload = {"engine_id": engine, "message": text}
        if language:
            payload["language"] = language
        if voice:
            payload["options"] = {"voice": voice}
        info = self._post("/tts_get_url", payload)
        r = self.session.get(f"{ROOT}{info['path']}", timeout=60)
        r.raise_for_status()
        return r.content
