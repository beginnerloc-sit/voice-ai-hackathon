# Cue server: a meeting room with an AI colleague in it.
#   GET  /              the app
#   GET  /api/status    what is ready
#   GET/PUT /api/config what the AI listens for, and how sure it must be
#   WS   /ws            the room: people join, talk, see each other, share a stage; the AI hears, speaks and acts
#
# Hearing:  each person's microphone -> speech-to-text -> transcript with names
# Deciding: the gate (local model) reads the transcript and wakes the agent only when the meeting needs it
# Acting:   the voice agent answers out loud and uses its tools (stage: chart / whiteboard / 3D, calendar, notes, links)

import asyncio
import re
import json
import os
import struct
import sys
import time
import uuid
import wave
from contextlib import asynccontextmanager

import numpy
from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

SERVER = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SERVER)
sys.path.insert(0, SERVER)
load_dotenv(os.path.join(ROOT, ".env"))

SIBLING_MODEL = os.path.join(os.path.dirname(ROOT), "realtime", "models", "fine_tuned_nli_v14_forms_512_weights32")
if not os.environ.get("LISTENER_MODEL_FOLDER") and os.path.exists(os.path.join(SIBLING_MODEL, "config.json")):
    os.environ["LISTENER_MODEL_FOLDER"] = SIBLING_MODEL

from agent import AgentLink                                # noqa: E402
from stt import SttStream                                  # noqa: E402
from openai_voice import OpenAIAgentLink, OpenAIStt        # noqa: E402
from tools import Workspace, DATA                          # noqa: E402

MEDIA = os.path.join(ROOT, "media")
CONFIG_FILE = os.path.join(DATA, "config.json")
RUNS = os.path.join(DATA, "runs")       # every meeting is saved here and can be replayed without calling any service
AUDIO_MEETING, AUDIO_AGENT = 1, 2
AGENT_NAME = os.environ.get("AGENT_NAME", "Cue")
RECENT_STEPS = 8

DEFAULT_CONFIG = {
    "responsibilities": [
        {"kind": "lookup", "speak": True, "text": "Notify me when someone asks for a fact, figure or detail that nobody in the meeting knows."},
        {"kind": "show", "speak": True, "text": "Notify me when someone asks for a visual, such as a graph, a sketch or a three-dimensional view."},
        {"kind": "figures", "speak": False, "text": "Notify me when someone reports results with several figures."},
        {"kind": "schedule", "speak": True, "text": "Notify me when the group is trying to find a time for a future meeting."},
        {"kind": "share", "speak": True, "text": "Notify me when someone asks to see or be sent a document, file or link."},
        {"kind": "decision", "speak": False, "text": "Notify me when a plan is confirmed and settled."},
        {"kind": "wrapup", "speak": True, "text": "Notify me when someone thanks everyone and closes the meeting."},
    ],
    "settings": {"threshold": 0.15, "minimum_probability": 0.6, "quiet_steps": 3, "baseline_mode": 0, "winner_share": 1},
}


def load_config():
    try:
        with open(CONFIG_FILE, encoding="utf8") as handle:
            saved = json.load(handle)
        return {"responsibilities": saved.get("responsibilities") or DEFAULT_CONFIG["responsibilities"],
                "settings": {**DEFAULT_CONFIG["settings"], **saved.get("settings", {})}}
    except Exception:
        return json.loads(json.dumps(DEFAULT_CONFIG))


def save_config(config):
    os.makedirs(DATA, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf8") as handle:
        json.dump(config, handle, indent=1)


def provider():
    """Which service hears and speaks: VOICE_PROVIDER if set, else OpenAI when its key is present, else ElevenLabs."""
    chosen = os.environ.get("VOICE_PROVIDER", "").strip().lower()
    if chosen in ("openai", "elevenlabs"):
        return chosen
    return "openai" if os.environ.get("OPENAI_API_KEY", "").strip() else "elevenlabs"


def provider_key():
    return os.environ.get("OPENAI_API_KEY" if provider() == "openai" else "ELEVENLABS_API_KEY", "").strip()


holder = {"listener": None, "listener_error": "", "agent_error": "", "agent_ready": False}


def read_wav_16k(path):
    with wave.open(path, "rb") as audio:
        channels, rate, width = audio.getnchannels(), audio.getframerate(), audio.getsampwidth()
        frames = audio.readframes(audio.getnframes())
    if width != 2:
        raise ValueError("only 16-bit WAV files are supported")
    samples = numpy.frombuffer(frames, dtype="<i2").astype(numpy.float32)
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    if rate != 16000:
        positions = numpy.arange(int(len(samples) * 16000 / rate)) * (rate / 16000)
        samples = numpy.interp(positions, numpy.arange(len(samples)), samples)
    return numpy.clip(samples, -32768, 32767).astype("<i2")


def is_new_high(gate, wake, margin=0.03):
    """A wake only counts if the probability is higher than it has been over the last few steps.
    After a real event the probability stays up for a while; a wobble on that plateau is not a new event."""
    history = gate.history[wake["responsibility_index"]]
    since = max(getattr(gate, "handled_at", 0), wake["step"] - RECENT_STEPS, 0)
    earlier = history[since:wake["step"]]
    return not earlier or wake["probability"] > max(earlier) + margin


def forget_handled(gate, keep=0, step=None):
    """The agent has dealt with what was just said, so the gate stops looking at it: the next request is judged on
    its own, even if it is of the same kind and comes straight after. Each score history falls back to the level
    it had before the event, so "rise" is measured from there."""
    gate.token_ids = gate.token_ids[:keep]          # everything said before the handled line stays as context
    gate.last_scored_end = len(gate.token_ids)
    for history in gate.history:
        prior = history[:step] if step is not None else history      # the level before the event, not during it
        calm = min(prior[-RECENT_STEPS:]) if prior else 0.0
        history.extend([calm] * 4)
    gate.steps_done += 4
    gate.handled_at = gate.steps_done


HOLD_SECONDS = float(os.environ.get("WAKE_HOLD_SECONDS", "0.7"))   # how long a wake waits to be sure the speaker has finished


NUMBER = re.compile(r"\d[\d,.]*|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion)\b", re.I)


def count_numbers(text):
    return len(NUMBER.findall(text))


def empty_stage():
    return {"open": False, "strokes": [], "items": []}


class Meeting:
    """The meeting room. It is live while at least one person is in it."""

    def __init__(self):
        self.clients = set()              # every connected browser (in the lobby or in the room)
        self.people = {}                  # websocket -> {"id", "name"} for those who joined
        self.config = load_config()
        self.workspace = Workspace()
        link = OpenAIAgentLink if provider() == "openai" else AgentLink
        self.agent = link(self.workspace, self.broadcast, self.broadcast_agent_audio, heard=self.heard_lines)
        self.gate = None
        self.listeners = {}               # speaker key -> speech-to-text stream
        self.starting = set()
        self.fragments = {}
        self.source = None                # None | "live" | "file" | "replay"
        self.player = None
        self.lines = []
        self.chat = []
        self.stage = empty_stage()
        self.order = asyncio.Lock()
        self.heard = 0
        self.spoke = 0
        self.tape = None
        self.tape_started = 0.0

    def heard_lines(self):
        return [(line["speaker"] + ": " if line.get("speaker") else "") + line["text"] for line in self.lines]

    # ---------- saving and replaying meetings ----------

    def _record(self, kind, payload):
        if self.tape is not None:
            self.tape.write(struct.pack("<dBI", time.time() - self.tape_started, kind, len(payload)) + payload)

    def _open_tape(self):
        os.makedirs(RUNS, exist_ok=True)
        self.tape = open(os.path.join(RUNS, time.strftime("%Y%m%d-%H%M%S") + ".run"), "wb")
        self.tape_started = time.time()

    def _close_tape(self):
        if self.tape is not None:
            self.tape.close()
            self.tape = None

    @staticmethod
    def last_run():
        if not os.path.isdir(RUNS):
            return None
        names = sorted(name for name in os.listdir(RUNS) if name.endswith(".run") and os.path.getsize(os.path.join(RUNS, name)) > 2000)
        return os.path.join(RUNS, names[-1]) if names else None

    async def replay(self, path):
        try:
            started = time.time()
            with open(path, "rb") as tape:
                while True:
                    header = tape.read(13)
                    if len(header) < 13:
                        break
                    offset, kind, size = struct.unpack("<dBI", header)
                    payload = tape.read(size)
                    await asyncio.sleep(max(0.0, started + offset - time.time()))
                    if kind == 0 and b'"type": "status"' in payload[:40]:
                        continue
                    for client in list(self.clients):
                        try:
                            await (client.send_text(payload.decode("utf8")) if kind == 0 else client.send_bytes(payload))
                        except Exception:
                            self.clients.discard(client)
            await self.stop()
        except asyncio.CancelledError:
            raise

    # ---------- to the app ----------

    async def send(self, client, message):
        try:
            await client.send_text(json.dumps(message))
        except Exception:
            self.clients.discard(client)

    async def broadcast(self, message):
        kind = message.get("type")
        if kind == "said":
            self.spoke += 1
        elif kind == "card":
            message = self._apply_card(message["card"])
        text = json.dumps(message)
        self._record(0, text.encode("utf8"))
        for client in list(self.clients):
            try:
                await client.send_text(text)
            except Exception:
                self.clients.discard(client)

    def _apply_card(self, card):
        """Something the agent did. Visuals go on the shared stage, links go in the chat, the rest to the side panels."""
        kind = card.get("kind")
        if kind in ("chart", "diagram", "model"):
            title = card["data"].get("title")
            items = [item for item in self.stage["items"] if not (item["kind"] == kind and item["data"].get("title") == title)]
            items.append({"id": uuid.uuid4().hex[:8], "kind": kind, "data": card["data"]})
            self.stage["items"] = items[-4:]                 # one board; the four latest things stay on it
            self.stage["open"] = True
            return {"type": "stage", "stage": self.stage, "by": AGENT_NAME}
        if kind == "clear":
            self.stage["strokes"], self.stage["items"] = [], []
            return {"type": "stage", "stage": self.stage, "by": AGENT_NAME}
        if kind == "link":
            entry = {"id": uuid.uuid4().hex[:8], "from": AGENT_NAME, "agent": True, "text": card["title"], "url": card["url"], "at": time.time()}
            self.chat.append(entry)
            return {"type": "chat", "message": entry}
        return {"type": "card", "card": card}

    async def broadcast_audio(self, tag, pcm, rate):
        frame = struct.pack("<BI", tag, rate) + pcm
        self._record(1, frame)
        for client in list(self.clients):
            try:
                await client.send_bytes(frame)
            except Exception:
                self.clients.discard(client)

    async def broadcast_agent_audio(self, pcm, rate):
        await self.broadcast_audio(AUDIO_AGENT, pcm, rate)

    def status(self):
        key = bool(provider_key())
        return {"type": "status", "gate": holder["listener"] is not None, "gate_error": holder["listener_error"],
                "voice": key and holder["agent_ready"], "provider": provider(), "agent_name": AGENT_NAME,
                "voice_error": holder["agent_error"] if key else "Add OPENAI_API_KEY or ELEVENLABS_API_KEY to .env",
                "source": self.source, "agent": self.agent.state(), "people": len(self.people), "saved_run": self.last_run() is not None}

    def snapshot(self):
        return {"type": "snapshot", "lines": self.lines[-200:], "chat": self.chat[-100:], "stage": self.stage,
                "people": list(self.people.values()), **self.workspace.snapshot()}

    # ---------- meeting lifecycle ----------

    def new_gate(self):
        from gate import Gate
        self.gate = Gate(holder["listener"], [item["text"] for item in self.config["responsibilities"]], self.config["settings"])

    async def start(self, source, file=""):
        await self.stop(quiet=True)
        if source == "replay":
            path = self.last_run()
            if path is None:
                return await self.broadcast({"type": "error", "message": "No saved meeting yet."})
            self.source = "replay"
            await self.broadcast(self.status())
            self.player = asyncio.create_task(self.replay(path))
            return
        if holder["listener"] is None:
            return await self.broadcast({"type": "error", "message": holder["listener_error"] or "Still loading."})
        self.new_gate()
        self.workspace.new_meeting()
        self.lines, self.chat, self.stage, self.fragments = [], [], empty_stage(), {}
        self.heard = self.spoke = 0
        self.source = source
        self._open_tape()
        # An idle OpenAI Realtime session is free, so it stays connected. The ElevenLabs agent is billed per minute,
        # so it connects only when woken unless AGENT_KEEP_OPEN=1.
        if provider_key() and (provider() == "openai" or os.environ.get("AGENT_KEEP_OPEN", "0") == "1"):
            asyncio.create_task(self._warm())
        if source == "file":
            self.player = asyncio.create_task(self.play(file))
        await self.broadcast(self.snapshot())
        await self.broadcast(self.status())

    async def stop(self, quiet=False):
        if self.player is not None and self.player is not asyncio.current_task():
            self.player.cancel()
        self.player = None
        for stream in list(self.listeners.values()):
            await stream.close()
        self.listeners, self.starting = {}, set()
        await self.agent.close()
        self.source = None
        self._close_tape()
        if not quiet:
            await self.broadcast(self.status())

    async def _warm(self):
        try:
            await self.agent.warm()
        except Exception as problem:
            await self.broadcast({"type": "error", "message": "Agent: " + str(problem)[:200]})

    # ---------- people ----------

    async def join(self, client, name):
        if client in self.people:
            return
        if self.source in (None, "replay"):
            await self.start("live")
            if self.source != "live":
                return
        person = {"id": uuid.uuid4().hex[:8], "name": (name or "Guest").strip()[:24] or "Guest"}
        others = list(self.people.values())
        self.people[client] = person
        await self.send(client, {"type": "welcome", "you": person, "peers": others, **{k: v for k, v in self.snapshot().items() if k != "type"}})
        for other in list(self.people):
            if other is not client:
                await self.send(other, {"type": "peer_joined", "peer": person})
        await self.broadcast(self.status())

    async def leave(self, client):
        person = self.people.pop(client, None)
        if person is None:
            return
        stream = self.listeners.pop(person["id"], None)
        if stream is not None:
            await stream.close()
        await self.broadcast({"type": "peer_left", "id": person["id"]})
        if not self.people and self.source == "live":
            await self.stop()
        else:
            await self.broadcast(self.status())

    async def relay(self, client, message):
        """WebRTC signalling between two browsers (offers, answers, candidates) for camera and voice."""
        sender = self.people.get(client)
        if sender is None:
            return
        for other, person in list(self.people.items()):
            if person["id"] == message.get("to"):
                await self.send(other, {"type": "rtc", "from": sender["id"], "data": message.get("data")})

    async def say_in_chat(self, client, text):
        person = self.people.get(client)
        text = str(text).strip()[:500]
        if person is None or not text:
            return
        entry = {"id": uuid.uuid4().hex[:8], "from": person["name"], "text": text, "at": time.time()}
        self.chat.append(entry)
        await self.broadcast({"type": "chat", "message": entry})
        await self.on_final(text, speaker=person["name"], typed=True)      # the AI reads the chat too

    async def stage_change(self, client, message):
        person = self.people.get(client)
        if person is None:
            return
        action = message.get("action")
        if action == "open":
            self.stage["open"] = bool(message.get("open"))
        elif action == "remove":
            self.stage["items"] = [item for item in self.stage["items"] if item["id"] != message.get("id")]
        elif action == "stroke" and isinstance(message.get("stroke"), dict) and len(self.stage["strokes"]) < 2000:
            stroke = message["stroke"]
            points = [float(value) for value in (stroke.get("points") or [])[:4000]]
            self.stage["strokes"].append({"color": str(stroke.get("color", "#7c9cff"))[:9], "width": float(stroke.get("width", 3)), "points": points})
            self.stage["open"] = True
            return await self.broadcast({"type": "stroke", "stroke": self.stage["strokes"][-1], "by": person["id"]})
        elif action == "clear":
            self.stage["strokes"], self.stage["items"] = [], []
        else:
            return
        await self.broadcast({"type": "stage", "stage": self.stage, "by": person["name"]})

    # ---------- hearing ----------

    def feed_microphone(self, client, pcm):
        person = self.people.get(client)
        if person is None or self.source != "live" or not provider_key():
            return
        # While the agent talks, microphones would hear it back through the speakers: send silence instead.
        if time.time() < self.agent.speaking_until + 0.35:
            pcm = bytes(len(pcm))
        stream = self.listeners.get(person["id"])
        if stream is not None:
            stream.feed(pcm)
        elif person["id"] not in self.starting:
            self.starting.add(person["id"])
            asyncio.create_task(self._listen_to(person))

    async def _listen_to(self, person, key=None):
        key = key or person["id"]
        name = person["name"]

        async def on_partial(text):
            await self.broadcast({"type": "partial", "text": text, "speaker": name, "id": key})

        async def on_final(text):
            await self.on_final(text, speaker=name, key=key)

        try:
            stream = (OpenAIStt if provider() == "openai" else SttStream)(on_partial, on_final, self.on_error)
            await stream.start()
            self.listeners[key] = stream
        except Exception as problem:
            await self.broadcast({"type": "error", "message": "Speech-to-text: " + str(problem)[:200]})
        finally:
            self.starting.discard(key)
        return self.listeners.get(key)

    async def play(self, name):
        """Play a recording into the meeting in real time, like a microphone. It waits while the agent has the floor."""
        try:
            samples = await asyncio.to_thread(read_wav_16k, os.path.join(MEDIA, os.path.basename(name)))
            stream = await self._listen_to({"id": "recording", "name": ""})
            if stream is None:
                raise RuntimeError("speech-to-text is not available")
        except Exception as problem:
            await self.broadcast({"type": "error", "message": "Cannot play " + name + ": " + str(problem)[:160]})
            return await self.stop()
        chunk, position, silence = 1600, 0, bytes(3200)
        next_tick = time.time()
        while position < len(samples):
            next_tick += 0.1
            if self.agent.speaking or (self.agent.busy and self.agent.turn_kind != "follow-up"):
                stream.feed(silence)
            else:
                piece = samples[position:position + chunk].tobytes()
                position += chunk
                stream.feed(piece)
                await self.broadcast_audio(AUDIO_MEETING, piece, 16000)
            await asyncio.sleep(max(0.0, next_tick - time.time()))
        for _ in range(25):
            stream.feed(silence)
            await asyncio.sleep(0.1)
        while self.agent.busy or self.agent.in_follow_up:
            await asyncio.sleep(0.2)
        await self.broadcast({"type": "ended"})
        await self.stop()

    async def on_error(self, message):
        await self.broadcast({"type": "error", "message": message})

    # ---------- what was said ----------

    async def _keeps_talking(self, key):
        """A wake is held for a moment: if the same person carries on speaking, the sentence was not finished."""
        stream, since = self.listeners.get(key), time.time()
        if stream is None or not hasattr(stream, "talking_since"):
            return False
        while time.time() < since + HOLD_SECONDS:
            if stream.talking_since(since):
                return True
            await asyncio.sleep(0.05)
        return False

    async def on_final(self, text, speaker="", key="", typed=False):
        # A sentence cut off by a short pause ("That was-") is held and joined to what that person says next.
        text = (self.fragments.pop(key, "") + " " + text).strip()
        words = len(text.split())
        cut_off = text.endswith(("-", "—", "–")) or (words < 4 and not text.endswith((".", "?", "!")))
        if cut_off and words < 12 and not typed:
            self.fragments[key] = text.rstrip("-—– ")
            return
        async with self.order:
            if self.gate is None:
                return
            self.heard += 1
            named = (speaker + ": " if speaker else "") + text
            context = "\n".join(self.heard_lines()[-60:])

            started = time.time()
            before = len(self.gate.token_ids)
            step_before = self.gate.steps_done
            results = await asyncio.to_thread(self.gate.add_utterance, text)
            gate_ms = int((time.time() - started) * 1000)
            wakes = [wake for result in results for wake in result["wakes"] if is_new_high(self.gate, wake)]
            # Charting figures unasked only makes sense when there are figures to compare: at least three, two of them in this line.
            earlier = self.lines[-1]["text"] if self.lines else ""
            enough = count_numbers(text) >= 2 and count_numbers(text) + count_numbers(earlier) >= 3
            raised = len(wakes)
            wakes = [wake for wake in wakes if enough or self.config["responsibilities"][wake["responsibility_index"]]["kind"] != "figures"]
            if raised and not wakes:
                forget_handled(self.gate, before, step_before)        # a dismissed wake must not mask the next real one
            if wakes and not typed and await self._keeps_talking(key):
                # They paused mid-sentence and went on. Take the piece back and judge the whole sentence when it ends.
                forget_handled(self.gate, before, step_before)
                self.fragments[key] = text.rstrip(".?!… ")
                self.heard -= 1
                return
            line = {"id": len(self.lines) + 1, "text": text, "speaker": speaker, "typed": typed, "at": time.time()}
            self.lines.append(line)
            await self.broadcast({"type": "line", "line": line})
            if results:
                await self.broadcast({"type": "scores", "p": [round(value, 3) for value in results[-1]["probabilities"]], "gate_ms": gate_ms})
            if not provider_key():
                return
            try:
                if wakes:
                    wake = max(wakes, key=lambda item: item["rise"])
                    item = self.config["responsibilities"][wake["responsibility_index"]]
                    await self.broadcast({"type": "wake", "kind": item["kind"], "line": line["id"], "p": round(wake["probability"], 3)})
                    forget_handled(self.gate, before, step_before)
                    await self.agent.engage(item["kind"], named, context, speak=bool(item.get("speak", True)))
                elif self.agent.in_follow_up:
                    await self.agent.follow_up(named)
                else:
                    await self.agent.overheard(named)
            except Exception as problem:
                await self.broadcast({"type": "error", "message": "Agent: " + str(problem)[:200]})


room = Meeting()


async def load_everything():
    try:
        from gate import ListenerModel
        holder["listener"] = await asyncio.to_thread(ListenerModel)
        print("Gate ready on", holder["listener"].device_name)
    except Exception as problem:
        holder["listener_error"] = str(problem)[:300]
        print("Could not load the gate:", problem)
    if provider_key():
        try:
            await room.agent.prepare()
            holder["agent_ready"] = True
            print("Voice provider:", provider(), "- agent ready:", room.agent.agent_id)
        except Exception as problem:
            holder["agent_error"] = str(problem)[:300]
            print("Could not prepare the agent:", problem)
    await room.broadcast(room.status())


@asynccontextmanager
async def lifespan(app):
    loading = asyncio.create_task(load_everything())
    yield
    loading.cancel()
    await room.stop(quiet=True)


app = FastAPI(lifespan=lifespan)


@app.middleware("http")
async def always_fresh(request, call_next):
    """Browsers must check for a newer page and scripts every time, so nobody runs a stale copy of the app."""
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/api/status")
async def api_status():
    return room.status()


@app.get("/api/config")
async def api_get_config():
    return room.config


@app.put("/api/config")
async def api_put_config(config: dict):
    responsibilities = []
    for item in config.get("responsibilities", []):
        text, kind = str(item.get("text", "")).strip(), str(item.get("kind", "")).strip().lower()
        if text and kind:
            responsibilities.append({"kind": kind, "text": text, "speak": bool(item.get("speak", True))})
    if not responsibilities:
        return JSONResponse({"error": "At least one responsibility is needed."}, status_code=400)
    settings = dict(room.config["settings"])
    for name in settings:
        if name in config.get("settings", {}):
            settings[name] = float(config["settings"][name])
    room.config = {"responsibilities": responsibilities, "settings": settings}
    save_config(room.config)
    if room.gate is not None:
        room.gate.settings = dict(settings)
    return room.config


@app.websocket("/ws")
async def socket(websocket: WebSocket):
    await websocket.accept()
    room.clients.add(websocket)
    try:
        await room.send(websocket, room.status())
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                break
            if message.get("bytes") is not None:
                room.feed_microphone(websocket, message["bytes"])
                continue
            if message.get("text") is None:
                continue
            data = json.loads(message["text"])
            kind = data.get("type", "")
            if kind == "join":
                await room.join(websocket, str(data.get("name", "")))
            elif kind == "leave":
                await room.leave(websocket)
            elif kind == "rtc":
                await room.relay(websocket, data)
            elif kind == "chat":
                await room.say_in_chat(websocket, data.get("text", ""))
            elif kind == "stage":
                await room.stage_change(websocket, data)
            elif kind == "start":                      # recordings and replays (tools/run_meeting.py)
                await room.start(str(data.get("source", "")), str(data.get("file", "")))
            elif kind == "stop":
                await room.stop()
    except WebSocketDisconnect:
        pass
    finally:
        room.clients.discard(websocket)
        await room.leave(websocket)


@app.get("/")
async def index():
    return FileResponse(os.path.join(ROOT, "web", "index.html"))


app.mount("/", StaticFiles(directory=os.path.join(ROOT, "web")), name="web")
