# Cue

An ElevenLabs Agent that sits in a meeting and knows when it is needed. Nobody calls it.

```
meeting audio → ElevenLabs speech-to-text → gate (local) → ElevenLabs Agent → voice + actions
```

The gate reads the live transcript against a few plain-language responsibilities and wakes the agent only
when one of them comes up. The agent then answers by voice and acts: looks things up, proposes and books
meeting times, shares links, records decisions, and reads back the notes at the end.

## Run

1. Put a key in `.env`: `ELEVENLABS_API_KEY=` (ElevenLabs Agent and speech-to-text) or `OPENAI_API_KEY=` (OpenAI Realtime voice and transcription). If the OpenAI key is set it is used; `VOICE_PROVIDER=elevenlabs` forces ElevenLabs.
2. Double-click `run.bat`, then open http://127.0.0.1:8100.
3. Press the microphone and talk, or press play to run a recording from `media/`.

The first start creates the agent in your ElevenLabs account (prompt and tools are in `server/agent.py`).

## The app

The meeting room is a React app in `frontend/` (Vite, Motion for transitions, react-three-fiber for 3D models,
perfect-freehand for the whiteboard). Build it once, and the server serves it; without a build it falls back to
the original page in `web/`.

```
cd frontend
npm install
npm run build
```

While working on it, `npm run dev` serves it with hot reload at http://localhost:5173 (the API and meeting
socket are proxied to the server on port 8100).

## Make it yours

- `workspace/*.md` – what the agent can look up.
- `workspace/links.json` – documents it can share.
- `workspace/calendar.json` – the starting calendar (the live one is `data/calendar.json`).
- Settings in the app – what it listens for, and how sure it must be.

## Check the gate

`.venv\Scripts\python tools\eval_gate.py` runs the scripted meeting (with trap lines) through the gate and
reports hits, misses and wrong wake-ups. `tools\make_meeting.py` records that meeting with ElevenLabs voices.

`tools/demo_script.py` is a 15-line demo meeting that triggers every responsibility once. Read it aloud, or set
`MEETING_SCRIPT=demo_script` to check it with `eval_gate.py` or record it to `media/demo.wav` with `make_meeting.py`.
