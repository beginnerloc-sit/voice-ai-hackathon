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
import collections
import difflib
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
from lead_in import LeadIns                                 # noqa: E402

MEDIA = os.path.join(ROOT, "media")
CONFIG_FILE = os.path.join(DATA, "config.json")
SUMMARIES = os.path.join(DATA, "summaries")   # the dashboard of the latest meeting
MEMORY = os.path.join(DATA, "memory")         # decisions and tasks of past meetings, which the agent can look up
RUNS = os.path.join(DATA, "runs")       # every meeting is saved here and can be replayed without calling any service
AUDIO_MEETING, AUDIO_AGENT = 1, 2
AUDIO_VOICE_FIRST = 10          # each person's relayed voice gets its own audio tag from here on
AGENT_NAME = os.environ.get("AGENT_NAME", "Cue")
RECENT_STEPS = 8

DEFAULT_CONFIG = {
    "responsibilities": [
        {"kind": "lookup", "speak": True, "text": "Notify me when someone asks for a fact, figure or detail that nobody in the meeting knows."},
        {"kind": "show", "speak": True, "text": "Notify me when someone asks for a visual, such as a graph, a sketch or a three-dimensional view."},
        {"kind": "figures", "speak": False, "text": "Notify me when someone reports results with several figures."},
        {"kind": "schedule", "speak": True, "text": "Notify me when the group is trying to find a time for a future meeting."},
        {"kind": "share", "speak": True, "text": "Notify me when someone asks to see or be sent a document, file or link."},
        {"kind": "decision", "speak": True, "text": "Notify me when a plan is confirmed and settled."},
        {"kind": "recall", "speak": True, "text": "Notify me when someone asks what was said or decided in an earlier meeting."},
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


DANGLING_WORDS = {"a", "an", "the", "of", "to", "for", "with", "and", "or", "but", "from", "my", "our", "your", "their"}
FLOOR_WAIT_SECONDS = 8      # the longest the agent waits for someone who carried on after its lead-in
LEAD_IN_WAIT_SECONDS = 3    # the longest it waits for a pause before asking for the floor anyway
SKETCH_LIMIT_BYTES = 3_000_000   # the shared whiteboard scene is capped at about 3 MB
ECHO_WINDOW_SECONDS = 2.5   # a line from another microphone this soon after, with nearly the same words, is an echo
PRE_ROLL_CHUNKS = 8         # 0.8 s of a person's muted mic kept, so an interruption is transcribed from its start
MIC_ECHO_SECONDS = 0.35     # microphones stay muted this long after the agent's audio ends (its echo in the room)
BEAT_SECONDS = 0.6          # after "Mind if I jump in?", how long it listens for someone carrying on
HOLD_SECONDS = float(os.environ.get("WAKE_HOLD_SECONDS", "0.5"))   # how long a wake waits to be sure the speaker has finished


NUMBER = re.compile(r"\d[\d,.]*|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion)\b", re.I)


def count_numbers(text):
    return len(NUMBER.findall(text))


def empty_stage():
    return {"open": False, "strokes": [], "items": [], "sketch": []}


class Meeting:
    """The meeting room. It is live while at least one person is in it."""

    def __init__(self):
        self.clients = set()              # every connected browser (in the lobby or in the room)
        self.people = {}                  # websocket -> {"id", "name"} for those who joined
        self.config = load_config()
        self.workspace = Workspace()
        link = OpenAIAgentLink if provider() == "openai" else AgentLink
        self.agent = link(self.workspace, self.broadcast, self.broadcast_agent_audio, heard=self.heard_lines)
        self.agent.take_floor = self.take_floor
        self.lead_ins = LeadIns()
        self.lead_in_said = ""            # the lead-in just spoken, put in front of the agent's next line in the transcript
        self.lead_in_task = None
        self.recent_finals = []           # (time, speaker key, words) of the last few seconds, to spot echoes
        self.moments = []                 # the important moments of this meeting, in order
        self.said_log = []                # what the agent said: {text, after (line id), at}
        self.started_at = 0.0
        self.last_wake = None             # {kind, line} of the latest wake, to describe the moment that follows
        self.cast = []                    # a recording's script: [{speaker, text, start, end}] (media/<name>.json)
        self.muted_audio = {}             # person id -> the last moments of their mic while it was muted for the agent
        self.last_voice_at = 0.0          # when speech-to-text last heard anyone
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
            if self.lead_in_said and message.get("kind") != "pass":
                message = {**message, "text": self.lead_in_said + " " + message["text"]}
                self.lead_in_said = ""
                self.lead_in_task = None
        elif kind == "agent" and message.get("passed") and (self.lead_in_said or self.lead_in_task is not None):
            asyncio.create_task(self._nothing_to_add())
        moment = self._moment_for(message) if kind in ("wake", "said", "card") else None
        if kind == "card":
            message = self._apply_card(message["card"])
        text = json.dumps(message)
        self._record(0, text.encode("utf8"))
        for client in list(self.clients):
            try:
                await client.send_text(text)
            except Exception:
                self.clients.discard(client)
        if moment is not None:
            self.moments.append(moment)
            await self.broadcast({"type": "moment", "moment": moment})

    # ---------- important moments ----------

    SAID_MOMENTS = {"lookup": "Stepped in with an answer", "recall": "Recalled a past meeting", "share": "Shared a document",
                    "wrapup": "Summed up the meeting"}
    CARD_MOMENTS = {"chart": "Put a chart on the board", "diagram": "Drew a diagram", "model": "Built a 3D model", "event": "Booked a meeting"}

    def _moment_for(self, message):
        """The moments worth remembering: the agent stepping in, decisions, tasks, visuals and bookings."""
        kind, title, text, what = message.get("type"), None, "", ""
        if kind == "wake":
            self.last_wake = {"kind": message.get("kind"), "line": message.get("line")}
        elif kind == "said" and message.get("kind") != "pass":
            self.said_log.append({"text": message["text"], "after": self.lines[-1]["id"] if self.lines else 0, "at": time.time() - self.started_at})
            what = message.get("kind") or ""
            title, text = self.SAID_MOMENTS.get(what), message["text"]
        elif kind == "card":
            card = message["card"]
            what = card.get("kind") or ""
            if what == "note":
                what = "action" if card.get("note_kind") == "action" else "decision"
                title, text = ("Task noted" if what == "action" else "Decision recorded"), card.get("text", "")
                if what == "action" and card.get("owner"):
                    text = card["owner"] + ": " + text
            elif what in self.CARD_MOMENTS:
                title = self.CARD_MOMENTS[what]
                text = card.get("title") or (card.get("data") or {}).get("title") or ""
        if title is None or not self.started_at:
            return None
        return {"id": uuid.uuid4().hex[:8], "kind": what, "title": title, "text": str(text)[:240],
                "at": round(time.time() - self.started_at, 1), "line": (self.last_wake or {}).get("line")}

    # ---------- the summary of a meeting (the dashboard) ----------

    def summary(self):
        """Everything worth knowing about the meeting, for the dashboard shown when it ends."""
        notes = self.workspace.snapshot().get("notes", [])
        talk = {}
        for line in self.lines:
            person = talk.setdefault(line.get("speaker") or "Someone", {"lines": 0, "words": 0})
            person["lines"] += 1
            person["words"] += len(line["text"].split())
        total = sum(person["words"] for person in talk.values()) or 1
        people = [{"name": name, **numbers, "share": round(numbers["words"] / total, 3)} for name, numbers in talk.items()]
        people.sort(key=lambda person: -person["words"])
        ended = self.lines[-1]["at"] if self.lines else time.time()
        return {
            "started": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.started_at)),
            "duration_seconds": int(max(0, max(ended, time.time() if self.source else ended) - self.started_at)),
            "people": people,
            "decisions": [note for note in notes if note["kind"] == "decision"],
            "actions": [note for note in notes if note["kind"] == "action"],
            "moments": self.moments,
            "stepped_in": len(self.said_log),
            "board": self.stage.get("items", []),
            "lines": self.lines[-400:],
            "said": self.said_log,
            "agent_name": AGENT_NAME,
        }

    def _finish_meeting(self):
        """Save the summary of the meeting that is ending, and remember its decisions and tasks for later meetings."""
        if self.source not in ("live", "file") or not self.lines:
            return
        summary = self.summary()
        os.makedirs(SUMMARIES, exist_ok=True)
        with open(os.path.join(SUMMARIES, "latest.json"), "w", encoding="utf8") as file:
            json.dump(summary, file)
        if self.source == "live" and (summary["decisions"] or summary["actions"]):
            os.makedirs(MEMORY, exist_ok=True)
            day = time.strftime("%d %B %Y", time.localtime(self.started_at)).lstrip("0")
            with open(os.path.join(MEMORY, time.strftime("%Y%m%d-%H%M%S", time.localtime(self.started_at)) + ".md"), "w", encoding="utf8") as file:
                for note in summary["decisions"]:
                    file.write(f"- Meeting on {day}: the team decided: {note['text']}\n")
                for note in summary["actions"]:
                    file.write(f"- Meeting on {day}: task{' for ' + note['owner'] if note.get('owner') else ''}: {note['text']}\n")

    def _cast_speaker(self, text):
        """Who said this line of a recording, by matching it to the recording's script."""
        words = re.findall(r"[a-z0-9']+", text.lower())
        best, best_score = "", 0.45
        for entry in self.cast:
            script = re.findall(r"[a-z0-9']+", entry["text"].lower())
            score = difflib.SequenceMatcher(None, words, script).ratio()
            if len(words) >= 3 and " ".join(words) in " ".join(script):
                score = max(score, 0.9)
            if score > best_score:
                best, best_score = entry["speaker"], score
        return best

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
                "source": self.source, "agent": self.agent.state(), "people": len(self.people), "saved_run": self.last_run() is not None,
                "has_summary": os.path.exists(os.path.join(SUMMARIES, "latest.json"))}

    def snapshot(self):
        return {"type": "snapshot", "lines": self.lines[-200:], "chat": self.chat[-100:], "stage": self.stage,
                "moments": self.moments, "said": self.said_log, "cast": sorted({entry["speaker"] for entry in self.cast}, key=[entry["speaker"] for entry in self.cast].index),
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
        self.moments, self.said_log, self.last_wake, self.cast = [], [], None, []
        self.started_at = time.time()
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
        try:
            self._finish_meeting()
        except Exception as problem:
            print("Could not save the meeting summary:", problem, flush=True)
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

    async def join(self, client, name, mic=True, camera=True):
        if client in self.people:
            return
        if self.source in (None, "replay"):
            await self.start("live")
            if self.source != "live":
                return
        taken = {other.get("voice") for other in self.people.values()}
        voice = next(slot for slot in range(AUDIO_VOICE_FIRST, 256) if slot not in taken)
        person = {"id": uuid.uuid4().hex[:8], "name": (name or "Guest").strip()[:24] or "Guest", "voice": voice,
                  "mic": bool(mic), "camera": bool(camera)}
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
        elif action == "sketch" and isinstance(message.get("elements"), list):
            # The shared whiteboard (Excalidraw). Each browser sends its whole scene; elements are merged by id,
            # keeping the newer version of each, so two people drawing at once both keep their work.
            merged = {element.get("id"): element for element in self.stage.get("sketch", []) if isinstance(element, dict)}
            for element in message["elements"][:5000]:
                if not isinstance(element, dict) or not element.get("id"):
                    continue
                current = merged.get(element["id"])
                if current is None or element.get("version", 0) >= current.get("version", 0):
                    merged[element["id"]] = element
            if len(json.dumps(list(merged.values()))) > SKETCH_LIMIT_BYTES:
                return
            self.stage["sketch"] = list(merged.values())
            for other in list(self.people):
                if other is not client:
                    await self.send(other, {"type": "sketch", "elements": message["elements"][:5000], "by": person["id"]})
            return
        elif action == "clear":
            self.stage["strokes"], self.stage["items"], self.stage["sketch"] = [], [], []
        else:
            return
        await self.broadcast({"type": "stage", "stage": self.stage, "by": person["name"]})

    # ---------- hearing ----------

    async def set_media(self, client, data):
        """Someone muted or unmuted, or turned their camera off or on: everyone's tile for them shows it."""
        person = self.people.get(client)
        if person is None:
            return
        for key in ("mic", "camera"):
            if key in data:
                person[key] = bool(data[key])
        if not person["mic"]:
            self.muted_audio.pop(person["id"], None)
        await self.broadcast({"type": "peer_update", "peer": person})

    async def relay_voice(self, client, pcm):
        """Pass a person's microphone on to everyone else in the room. Calls between browsers often cannot connect
        (blocked UDP, strict NAT, no relay server), but this socket always works, so voices travel this way."""
        person = self.people.get(client)
        if person is None or not pcm or not person.get("mic", True):      # a muted person is never relayed
            return
        frame = struct.pack("<BI", person["voice"], 16000) + pcm
        for other in list(self.people):
            if other is client:
                continue
            try:
                await other.send_bytes(frame)
            except Exception:
                pass

    def feed_microphone(self, client, pcm):
        person = self.people.get(client)
        if person is None or self.source != "live" or not provider_key() or not person.get("mic", True):
            return                                                         # a muted person is never transcribed
        # While the agent talks, microphones would hear it back through the speakers: send silence instead.
        # The real audio is kept for a moment, so if this person is talking over the agent, their first words
        # can still be transcribed after the agent stops (see barge_in).
        if time.time() < self.agent.speaking_until + 0.35:
            kept = self.muted_audio.setdefault(person["id"], collections.deque(maxlen=PRE_ROLL_CHUNKS))
            kept.append(pcm)
            pcm = bytes(len(pcm))
        else:
            self.muted_audio.pop(person["id"], None)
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
            if len(text.strip()) > 1:
                self.last_voice_at = time.time()
            await self.broadcast({"type": "partial", "text": text, "speaker": name, "id": key})

        async def on_final(text):
            self.last_voice_at = time.time()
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
        # A recording made by tools/make_meeting.py comes with its script: who says what, and when.
        try:
            with open(os.path.join(MEDIA, os.path.splitext(os.path.basename(name))[0] + ".json"), encoding="utf8") as file:
                self.cast = json.load(file)["lines"]
        except Exception:
            self.cast = []
        if self.cast:
            await self.broadcast(self.snapshot())
        talking = None

        def between_lines(at):
            # Pause only in a gap between lines (the next half second is quiet). Pausing mid-sentence would make
            # speech-to-text end the line there and the rest would arrive as a separate, meaningless line.
            ahead = samples[at:at + 8000].astype(numpy.int32)
            return len(ahead) == 0 or all(numpy.abs(ahead[i:i + 800]).mean() < 300 for i in range(0, len(ahead), 800))

        while position < len(samples):
            next_tick += 0.1
            if (self.agent.speaking or (self.agent.busy and self.agent.turn_kind != "follow-up")) and between_lines(position):
                stream.feed(silence)
            else:
                piece = samples[position:position + chunk].tobytes()
                position += chunk
                stream.feed(piece)
                await self.broadcast_audio(AUDIO_MEETING, piece, 16000)
                now_talking = next((entry["speaker"] for entry in self.cast if entry["start"] <= position / 16000 < entry["end"]), None)
                if now_talking != talking:
                    talking = now_talking
                    await self.broadcast({"type": "speaker", "name": talking})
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

    # ---------- taking the floor politely ----------
    # When the gate wakes for something the agent should say, it asks for the floor at once ("Mind if I jump in?")
    # while the model is still preparing the answer, so the lead-in covers the model's thinking time. If someone
    # carries on talking after the lead-in, the answer waits until they finish. If the model then has nothing to
    # add, it says "Actually, never mind." A follow-up (someone answering the agent) gets no lead-in.

    def _someone_talking(self, since=None):
        """Words are arriving from someone's microphone now (or, with `since`, arrived after that moment).
        Based on transcribed words, not raw voice activity, so room noise and a second laptop's echo don't count."""
        if since is not None:
            return self.last_voice_at > since
        return time.time() - self.last_voice_at < 0.6

    async def _wait_for_quiet(self, limit=FLOOR_WAIT_SECONDS):
        started = time.time()
        while self._someone_talking() and time.time() - started < limit:
            await asyncio.sleep(0.05)
        return time.time() - started

    def ask_for_floor(self, kind):
        """Start the lead-in for a turn the agent will speak in. Runs alongside the model."""
        if self.lead_in_task is not None and not self.lead_in_task.done():
            self.lead_in_task.cancel()
        self.lead_in_said = ""
        self.lead_in_task = asyncio.create_task(self._lead_in(kind))

    async def _lead_in(self, kind):
        waited = await self._wait_for_quiet(LEAD_IN_WAIT_SECONDS)
        clip = self.lead_ins.next(kind)
        if clip is None:
            return
        phrase, pcm, rate = clip
        await self._play(pcm, rate)
        self.lead_in_said = phrase
        await self.broadcast({"type": "agent", "state": "speaking", "kind": kind, "lead_in": phrase})
        print(f"Floor [{kind}]: waited {waited:.1f}s for a pause, then {phrase!r}", flush=True)

    async def _play(self, pcm, rate):
        self.agent.speaking_until = max(time.time(), self.agent.speaking_until) + len(pcm) / 2 / rate
        await self.broadcast_agent_audio(pcm, rate)

    async def take_floor(self, kind):
        """Called just before the agent's first audio of a turn."""
        if kind == "follow-up":
            return
        task = self.lead_in_task
        if task is not None:
            try:
                await task
            except asyncio.CancelledError:
                pass
        if not self.lead_in_said:
            return
        # A beat after the lead-in: if someone carries on talking, let them finish before answering.
        heard_from = self.agent.speaking_until + MIC_ECHO_SECONDS
        await asyncio.sleep(max(0.0, heard_from + BEAT_SECONDS - time.time()))
        if self._someone_talking(since=heard_from):
            await self.broadcast({"type": "agent", "state": "thinking", "kind": kind, "yielded": True})
            waited = await self._wait_for_quiet()
            print(f"Floor [{kind}]: someone carried on; let them finish ({waited:.1f}s)", flush=True)

    async def barge_in(self, client):
        """Someone started talking while the agent was speaking (detected in their browser). The agent stops
        mid-sentence everywhere, and what that person was saying goes to speech-to-text from its first word."""
        person = self.people.get(client)
        speaking = time.time() < self.agent.speaking_until or (self.lead_in_task is not None and not self.lead_in_task.done())
        if person is None or not speaking:
            return
        if self.lead_in_task is not None and not self.lead_in_task.done():
            self.lead_in_task.cancel()
        self.lead_in_task, self.lead_in_said = None, ""
        await self.agent.interrupt()
        await self.broadcast({"type": "agent_stop", "by": person["name"]})
        stream = self.listeners.get(person["id"])
        for pcm in self.muted_audio.pop(person["id"], []):
            if stream is not None:
                stream.feed(pcm)
        print(f"Barge-in: {person['name']} started talking, the agent stopped", flush=True)

    async def _nothing_to_add(self):
        """The model passed after the lead-in was already said: take it back politely."""
        task, self.lead_in_task = self.lead_in_task, None
        if task is not None and not task.done():
            task.cancel()                     # it had not spoken yet: nothing to take back
            return
        if not self.lead_in_said:
            return
        phrase = self.lead_in_said
        self.lead_in_said = ""
        clip = self.lead_ins.next("pass")
        if clip is not None:
            await self._play(clip[1], clip[2])
            await self.broadcast({"type": "said", "text": phrase + " " + clip[0], "kind": "pass"})

    def _is_echo(self, text, key):
        """One person's voice coming out of another person's speakers is picked up by that second microphone and
        transcribed again under the wrong name. Such a copy arrives within moments of the original from a different
        microphone, with nearly the same words. The first one heard is kept; the copy is dropped."""
        now = time.time()
        words = re.findall(r"[a-z0-9']+", text.lower())
        self.recent_finals = [entry for entry in self.recent_finals if now - entry[0] < ECHO_WINDOW_SECONDS]
        echo = False
        if len(words) >= 2:
            for _, other_key, other_words in self.recent_finals:
                if other_key == key:
                    continue
                shared = difflib.SequenceMatcher(None, words, other_words).ratio()
                shorter = min(len(words), len(other_words))
                inside = shorter >= 3 and (" ".join(words) in " ".join(other_words) or " ".join(other_words) in " ".join(words))
                if shared >= 0.7 or inside:
                    echo = True
                    break
        if not echo:
            self.recent_finals.append((now, key, words))
        return echo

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
        unpunctuated = not text.endswith((".", "?", "!"))
        # "Can you show us a" — a pause before the key word. Nobody ends a sentence on "a", "the" or "of".
        dangling = words > 0 and unpunctuated and text.split()[-1].lower().strip(",;:") in DANGLING_WORDS
        cut_off = text.endswith(("-", "—", "–")) or (words < 4 and unpunctuated) or dangling
        if cut_off and words < 12 and not typed:
            self.fragments[key] = text.rstrip("-—– ")
            return
        if key == "recording" and self.cast and not speaker:
            speaker = self._cast_speaker(text)
        if not typed and self._is_echo(text, key):
            print(f"Echo dropped ({speaker or key}): {text[:80]}", flush=True)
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
                    if item.get("speak", True):
                        self.ask_for_floor(item["kind"])          # the lead-in plays while the model thinks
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
        if provider_key():
            await asyncio.to_thread(room.lead_ins.prepare, provider())
            print("Lead-ins ready:", len(room.lead_ins.clips))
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


@app.get("/api/summary")
async def api_summary():
    """The meeting in progress, summed up so far; or the latest finished meeting."""
    if room.source in ("live", "file") and room.lines:
        return room.summary()
    try:
        with open(os.path.join(SUMMARIES, "latest.json"), encoding="utf8") as file:
            return json.load(file)
    except Exception:
        return JSONResponse({"error": "No meeting yet."}, status_code=404)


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
                await room.relay_voice(websocket, message["bytes"])
                continue
            if message.get("text") is None:
                continue
            data = json.loads(message["text"])
            kind = data.get("type", "")
            if kind == "join":
                await room.join(websocket, str(data.get("name", "")), mic=data.get("mic", True), camera=data.get("camera", True))
            elif kind == "media":                      # someone muted/unmuted or turned their camera on/off
                await room.set_media(websocket, data)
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
            elif kind == "barge_in":                   # someone is talking over the agent
                await room.barge_in(websocket)
    except WebSocketDisconnect:
        pass
    finally:
        room.clients.discard(websocket)
        await room.leave(websocket)


# The React app (frontend/, built with `npm run build`) when it has been built; otherwise the original page in web/.
PAGE = os.path.join(ROOT, "frontend", "dist")
if not os.path.exists(os.path.join(PAGE, "index.html")):
    PAGE = os.path.join(ROOT, "web")


@app.get("/")
async def index():
    return FileResponse(os.path.join(PAGE, "index.html"))


app.mount("/", StaticFiles(directory=PAGE), name="web")
