# Records the scripted meeting (tools/meeting_script.py) with one ElevenLabs voice per participant.
# Writes media/meeting.wav (16 kHz mono). Play it from the app with the play button.
#   .venv\Scripts\python tools\make_meeting.py
import os, sys, wave
import httpx
from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
load_dotenv(os.path.join(ROOT, ".env"))
from meeting_script import SCRIPT

API = "https://api.elevenlabs.io"
KEY = os.environ.get("ELEVENLABS_API_KEY", "").strip()
if not KEY:
    sys.exit("Add ELEVENLABS_API_KEY to .env first.")
HEADERS = {"xi-api-key": KEY}
AGENT_VOICE = os.environ.get("AGENT_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb")
WANTED = {"Maya": ["Sarah", "Alice", "Jessica"], "Daniel": ["Daniel", "Brian", "Eric"],
          "Priya": ["Charlotte", "Lily", "Matilda"], "Tom": ["Charlie", "Will", "Chris"]}
RATE = 16000


def pick_voices(client):
    voices = client.get(f"{API}/v1/voices", headers=HEADERS).raise_for_status().json()["voices"]
    by_name = {voice["name"].split(" ")[0]: voice["voice_id"] for voice in voices}
    spare = [voice["voice_id"] for voice in voices if voice["voice_id"] != AGENT_VOICE]
    chosen = {}
    for speaker, names in WANTED.items():
        voice = next((by_name[name] for name in names if name in by_name and by_name[name] not in chosen.values()), None)
        chosen[speaker] = voice or next(v for v in spare if v not in chosen.values())
    return chosen


def main():
    os.makedirs(os.path.join(ROOT, "media"), exist_ok=True)
    audio = bytearray()
    with httpx.Client(timeout=60) as client:
        voices = pick_voices(client)
        for number, (speaker, text, expected) in enumerate(SCRIPT, 1):
            response = client.post(f"{API}/v1/text-to-speech/{voices[speaker]}", headers=HEADERS, params={"output_format": "pcm_16000"},
                                   json={"text": text, "model_id": os.environ.get("MEETING_TTS_MODEL", "eleven_multilingual_v2")})
            response.raise_for_status()
            audio += response.content
            # A pause long enough for each sentence to stand alone; longer where the assistant may answer.
            audio += bytes(int(RATE * (1.8 if expected not in (None, "trap") else 0.8)) * 2)
            print(f"{number:>2}/{len(SCRIPT)} {speaker}: {text[:60]}")
    path = os.path.join(ROOT, "media", "meeting.wav")
    with wave.open(path, "wb") as out:
        out.setnchannels(1); out.setsampwidth(2); out.setframerate(RATE); out.writeframes(bytes(audio))
    print("Wrote", path, f"({len(audio) / 2 / RATE:.0f} s)")


if __name__ == "__main__":
    main()
