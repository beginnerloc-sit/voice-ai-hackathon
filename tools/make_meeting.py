# Records the scripted meeting (tools/meeting_script.py) with one ElevenLabs voice per participant, or with OpenAI
# voices when there is no ElevenLabs key, it is out of credits, or MEETING_VOICES=openai.
# Writes media/meeting.wav (16 kHz mono). Play it from the app with the play button.
#   .venv\Scripts\python tools\make_meeting.py
# MEETING_SCRIPT=demo_script records tools/demo_script.py to media/demo.wav instead.
import os, sys, wave, json, importlib
import httpx
import numpy
from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
load_dotenv(os.path.join(ROOT, ".env"))
SCRIPT_NAME = os.environ.get("MEETING_SCRIPT", "meeting_script")
SCRIPT = importlib.import_module(SCRIPT_NAME).SCRIPT

API = "https://api.elevenlabs.io"
KEY = os.environ.get("ELEVENLABS_API_KEY", "").strip()
OPENAI_KEY = os.environ.get("OPENAI_API_KEY", "").strip()
if not KEY and not OPENAI_KEY:
    sys.exit("Add ELEVENLABS_API_KEY or OPENAI_API_KEY to .env first.")
HEADERS = {"xi-api-key": KEY}
# OpenAI voices for each participant, none of them the agent's own voice.
OPENAI_VOICES = {"Maya": "coral", "Daniel": "ash", "Priya": "shimmer", "Tom": "echo"}
OPENAI_RATE = 24000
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


def elevenlabs_has_credits(client):
    subscription = client.get(f"{API}/v1/user/subscription", headers=HEADERS)
    if subscription.status_code != 200:
        return False
    usage = subscription.json()
    return usage.get("character_count", 0) < usage.get("character_limit", 0)


def tighten(pcm, longest=0.35, keep=0.25, quiet=150):
    """Shortens pauses inside a line. A voice that stops for a second mid-sentence makes speech-to-text end the line there."""
    samples = numpy.frombuffer(pcm, dtype="<i2")
    frame = RATE // 50                                                   # 20 ms frames
    loud = [numpy.abs(samples[i:i + frame].astype(numpy.int32)).mean() > quiet for i in range(0, len(samples), frame)]
    kept, run = [], []
    for index, is_loud in enumerate(loud):
        piece = samples[index * frame:(index + 1) * frame]
        if is_loud:
            kept += run[:int(keep * 50)] if len(run) > longest * 50 else run
            run = []
            kept.append(piece)
        else:
            run.append(piece)
    kept += run
    return numpy.concatenate(kept).tobytes() if kept else pcm


def say_openai(client, speaker, text):
    response = client.post("https://api.openai.com/v1/audio/speech", headers={"Authorization": f"Bearer {OPENAI_KEY}"},
                           json={"model": os.environ.get("MEETING_OPENAI_TTS_MODEL", "gpt-4o-mini-tts"),
                                 "voice": OPENAI_VOICES.get(speaker, "alloy"), "input": text, "response_format": "pcm"})
    response.raise_for_status()
    samples = numpy.frombuffer(response.content, dtype="<i2").astype(numpy.float32)     # 24 kHz mono
    positions = numpy.arange(0, len(samples), OPENAI_RATE / RATE)
    return numpy.interp(positions, numpy.arange(len(samples)), samples).astype("<i2").tobytes()


def main():
    os.makedirs(os.path.join(ROOT, "media"), exist_ok=True)
    audio, cast = bytearray(), []
    with httpx.Client(timeout=60) as client:
        use_openai = os.environ.get("MEETING_VOICES", "").lower() == "openai" or not KEY or not elevenlabs_has_credits(client)
        if use_openai and not OPENAI_KEY:
            sys.exit("ElevenLabs is out of credits and there is no OPENAI_API_KEY in .env.")
        print("Voices:", "OpenAI" if use_openai else "ElevenLabs")
        voices = {} if use_openai else pick_voices(client)
        for number, (speaker, text, expected) in enumerate(SCRIPT, 1):
            began = len(audio) / 2 / RATE
            if use_openai:
                audio += tighten(say_openai(client, speaker, text))
            else:
                response = client.post(f"{API}/v1/text-to-speech/{voices[speaker]}", headers=HEADERS, params={"output_format": "pcm_16000"},
                                       json={"text": text, "model_id": os.environ.get("MEETING_TTS_MODEL", "eleven_multilingual_v2")})
                response.raise_for_status()
                audio += tighten(response.content)
            cast.append({"speaker": speaker, "text": text, "start": round(began, 2), "end": round(len(audio) / 2 / RATE, 2)})
            # A pause long enough for each sentence to stand alone; after a question, the natural pause in which a
            # colleague would answer (the agent takes the floor politely, so without it the next speaker goes first).
            audio += bytes(int(RATE * (3.0 if expected not in (None, "trap") else 0.8)) * 2)
            print(f"{number:>2}/{len(SCRIPT)} {speaker}: {text[:60]}")
    path = os.path.join(ROOT, "media", SCRIPT_NAME.replace("_script", "") + ".wav")
    with wave.open(path, "wb") as out:
        out.setnchannels(1); out.setsampwidth(2); out.setframerate(RATE); out.writeframes(bytes(audio))
    # The script next to the recording: the app uses it to show who is speaking and to name the transcript lines.
    with open(os.path.splitext(path)[0] + ".json", "w", encoding="utf8") as out:
        json.dump({"lines": cast}, out, indent=1)
    print("Wrote", path, f"({len(audio) / 2 / RATE:.0f} s)")


if __name__ == "__main__":
    main()
