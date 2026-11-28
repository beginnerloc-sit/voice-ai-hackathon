# Short, polite phrases the agent says before cutting into a conversation nobody asked it into ("Sorry to jump in.").
# They are rendered once in the agent's own voice and cached, so they play the moment the agent has something to say.

import hashlib
import os

import httpx
import numpy

from tools import DATA

CACHE = os.path.join(DATA, "lead_ins")
PHRASES = {
    "default": ["Sorry to jump in.", "Mind if I jump in?", "If I may.", "Quick one, if I can."],
    "show": ["Can I put something up?", "Mind if I jump in?"],
    "wrapup": ["Before everyone goes."],
    "decision": ["Quick check.", "Before I write that down."],
    "recall": ["From my notes.", "I have that in my notes."],
    "pass": ["Actually, never mind."],
}


def trim(pcm, rate, quiet=300, keep=0.06):
    """Cut the silence a voice model leaves before and after the words, so the lead-in is quick."""
    samples = numpy.frombuffer(pcm, dtype="<i2")
    loud = numpy.flatnonzero(numpy.abs(samples.astype(numpy.int32)) > quiet)
    if not len(loud):
        return pcm
    pad = int(rate * keep)
    return samples[max(0, loud[0] - pad):loud[-1] + pad].tobytes()


class LeadIns:
    def __init__(self):
        self.clips = {}          # phrase -> (pcm, rate)
        self.turns = {}          # kind -> how many lead-ins it has used, to rotate the phrases

    def next(self, kind):
        phrases = [phrase for phrase in PHRASES.get(kind, PHRASES["default"]) if phrase in self.clips]
        if not phrases:
            return None
        count = self.turns.get(kind, 0)
        self.turns[kind] = count + 1
        phrase = phrases[count % len(phrases)]
        return phrase, *self.clips[phrase]

    def prepare(self, provider):
        os.makedirs(CACHE, exist_ok=True)
        for phrase in {phrase for phrases in PHRASES.values() for phrase in phrases}:
            try:
                pcm, rate = self._render(provider, phrase)
                self.clips[phrase] = (trim(pcm, rate), rate)
            except Exception as problem:
                print("Could not render lead-in", repr(phrase) + ":", str(problem)[:160])

    def _render(self, provider, phrase):
        if provider == "openai":
            voice, rate = os.environ.get("OPENAI_VOICE", "cedar"), 24000
        else:
            voice, rate = os.environ.get("AGENT_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb"), 16000
        path = os.path.join(CACHE, hashlib.sha1(f"{provider}|{voice}|{phrase}".encode()).hexdigest()[:16] + ".pcm")
        if os.path.exists(path):
            with open(path, "rb") as file:
                return file.read(), rate
        if provider == "openai":
            response = httpx.post("https://api.openai.com/v1/audio/speech", timeout=30,
                                  headers={"Authorization": "Bearer " + os.environ.get("OPENAI_API_KEY", "").strip()},
                                  json={"model": os.environ.get("LEAD_IN_TTS_MODEL", "gpt-4o-mini-tts"), "voice": voice, "input": phrase,
                                        "response_format": "pcm", "instructions": "A colleague politely cutting into a meeting: warm, brief, a little apologetic."})
        else:
            response = httpx.post(f"https://api.elevenlabs.io/v1/text-to-speech/{voice}", timeout=30, params={"output_format": "pcm_16000"},
                                  headers={"xi-api-key": os.environ.get("ELEVENLABS_API_KEY", "").strip()},
                                  json={"text": phrase, "model_id": os.environ.get("MEETING_TTS_MODEL", "eleven_multilingual_v2")})
        response.raise_for_status()
        with open(path, "wb") as file:
            file.write(response.content)
        return response.content, rate
