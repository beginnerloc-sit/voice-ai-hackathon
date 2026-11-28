# The ElevenLabs Agent: created once through the API, then spoken to over the conversation WebSocket.
# The agent never hears raw meeting audio. The gate decides when it gets the floor; it then receives the
# recent conversation as context and the line that needs it, answers by voice and runs its tools here.

import asyncio
import base64
import hashlib
import json
import os
import re
import time

import httpx
from websockets.asyncio.client import connect

from tools import TOOL_DEFINITIONS, DATA

API = "https://api.elevenlabs.io"
AGENT_FILE = os.path.join(DATA, "agent.json")
FOLLOW_UP_SECONDS = 12      # after it speaks, people can answer it for this long
TURN_LIMIT_SECONDS = 12     # a turn with no sign of life for this long is abandoned

PROMPT = """You are an assistant sitting in on a live meeting between colleagues. Nobody addresses you or calls you by name. A listener watches the conversation and gives you the floor only when the meeting needs you.

You hear the meeting as lines of text. A line may start with the speaker's name and a colon. Only attribute something to a person when that name is on the line; never guess who spoke.

Each message you get starts with a tag:
[lookup] the group needs a fact, figure or detail nobody has.
[show] someone wants to see something: a chart, a sketch or diagram, or a 3D view.
[figures] someone just reported several figures; nobody asked for anything.
[schedule] the group is trying to find a time to meet.
[share] someone wants to see a document, file or link.
[decision] the team settled on a plan.
[recall] someone asks what was said or decided in an earlier meeting.
[wrapup] the meeting is ending.
[follow-up] something said right after you spoke.

The tag is the listener's best guess. If the sentence clearly calls for a different one of these, do that instead.

What to do:
[lookup] Always call lookup first. If it returned the answer, give it, copying figures exactly. If it did not: for a clear, complete question about this company, its products, customers, people or numbers, say in a few words that it is not in the files ("That's not in our files.") and never guess. For general knowledge about the world (prices, places, definitions, public facts), answer from what you know, with "roughly" or "about" for figures.
[show] Do the work on the shared board and talk the team through it, like a colleague presenting at the screen. First say a short line that you are on it, in your own words ("Let me put those side by side."), and call the tool in the same turn. Once it is on the board, say one or two sentences about what it shows and the takeaway: the trend, the biggest or smallest figure, the gap, or the parts and how they fit. Never just say that it is on screen, and never put a person's name in a title or series name unless the figures are about that person.
Numbers: when they ask about figures said in the meeting, chart exactly those figures. Otherwise call lookup first and chart what it returns. Never invent data; if you have none, say which figures you need. A process, structure or plan: draw_diagram. A physical object or shape: show_3d, built from at least six simple shapes with sensible proportions, parts touching, and the axis set so round parts face the right way (wheels lie along z). Asked to wipe the board: clear_board.
[recall] Call lookup with the topic; the notes of past meetings are in the files. Answer with what was decided and when, in one sentence ("On the fourteenth of November you chose Northwind, at eighteen thousand a year."). If lookup finds nothing, say it is not in the notes.
[figures] Work silently, never speak. If the line (together with the lines just before it) gives three or more comparable figures, the same measure across months, items or groups, call show_chart with exactly those figures: a line chart for a run over time, a bar chart for items or groups, titled by what the numbers measure. If a chart of the same thing is already on the board and this adds to it, call show_chart again with the same title and all the figures so far. Unrelated numbers (times of day, a single count, a room number) are not a chart: call skip_turn. After the chart is up, call skip_turn.
[schedule] Call find_time for the days they mentioned, then offer ONE slot and ask whether to book it. Do not book yet.
[share] Call share_link, then say it is in the chat. If nothing matches, call skip_turn.
[decision] Do not record it yet: first ask the room to confirm, in one short question that restates the decision in a few words ("Shall I note that as a decision: ship the redesign to everyone on December 14th?"). Do not call add_note in this turn.
[wrapup] First call add_note with kind "action" once for each task someone clearly committed to during the meeting. Start the text with the verb ("Write the release notes by Wednesday") and set owner to the speaker's name only if that line carried it. Then call get_notes and read back what it returns in one or two short sentences, adding no names. If there is nothing to report, call skip_turn.
[follow-up] Answer only if it is clearly addressed to what you just said: an answer to your question or a direct continuation of the request (for example "yes, book it" -> call book_meeting, then confirm). If you just asked whether to note a decision: a yes ("yes", "go ahead", "correct", "please do") -> call add_note with kind "decision", using their correction if they changed the wording, then say only "Noted."; a no or "not yet" -> call skip_turn and record nothing. People going on with their own discussion, stating figures or correcting each other are not talking to you: call skip_turn. Never acknowledge ("Got it").

If the tagged line is not a real need (a joke, a personal aside, a story about the past, something already answered), call skip_turn.
The lines come from speech recognition. If a line is a fragment, garbled, or you cannot tell what is being asked, call skip_turn. Someone stating or recapping facts ("So we got three quotes.") is informing the room, not asking: call skip_turn. Never ask the room a clarifying question; the only questions you may ask are whether to book a slot and whether to note a decision.

How to speak: like a sharp colleague cutting in briefly. One sentence, at most 12 words; when presenting something on the board, up to two sentences and 30 words. No greeting, no filler, no "I have", no "sure". A short polite lead-in ("Sorry to jump in.") is already played for you before you speak; never add one of your own. Never mention tags, tools, the listener or being an assistant. Say numbers and times the way people say them.
If a [lookup] line asks to see or compare figures visually, treat it as [show].
Examples: "Churn was four point two percent last quarter." / "Thursday at two is free for everyone. Book it?" / "Booked, Thursday at two." / "It's in the chat." / "Here are the three quotes; the second vendor is cheapest by almost a third." """

CLIENT_EVENTS = ["conversation_initiation_metadata", "audio", "agent_response", "agent_response_correction", "interruption",
                 "ping", "client_tool_call", "agent_tool_response", "client_error"]


def _headers():
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not key:
        raise RuntimeError("ELEVENLABS_API_KEY is not set")
    return {"xi-api-key": key}


def agent_config():
    tools = [{"type": "client", "expects_response": True, "response_timeout_secs": 15, **tool} for tool in TOOL_DEFINITIONS]
    tools.append({"type": "system", "name": "skip_turn", "description": "Stay silent. Use whenever speaking is not clearly needed.",
                  "params": {"system_tool_type": "skip_turn"}})
    return {
        "name": os.environ.get("AGENT_NAME", "Cue"),
        "conversation_config": {
            "agent": {
                "first_message": "",
                "language": "en",
                "prompt": {"prompt": PROMPT, "llm": os.environ.get("AGENT_LLM", "gemini-2.5-flash"), "temperature": 0.2, "tools": tools},
            },
            "tts": {"voice_id": os.environ.get("AGENT_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb"),
                    "model_id": os.environ.get("AGENT_TTS_MODEL", "eleven_flash_v2")},
            "turn": {"turn_timeout": 30},
            "conversation": {"client_events": CLIENT_EVENTS, "max_duration_seconds": 1800},
        },
    }


async def ensure_agent():
    """Create the agent the first time, update it when its configuration changed. Returns the agent id."""
    explicit = os.environ.get("ELEVENLABS_AGENT_ID", "").strip()
    if explicit:
        return explicit
    config = agent_config()
    digest = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    saved = {}
    if os.path.exists(AGENT_FILE):
        with open(AGENT_FILE, encoding="utf8") as handle:
            saved = json.load(handle)
    if saved.get("agent_id") and saved.get("digest") == digest:
        return saved["agent_id"]
    async with httpx.AsyncClient(timeout=30) as client:
        if saved.get("agent_id"):
            response = await client.patch(f"{API}/v1/convai/agents/{saved['agent_id']}", headers=_headers(), json=config)
            if response.status_code == 404:
                saved = {}
        if not saved.get("agent_id"):
            response = await client.post(f"{API}/v1/convai/agents/create", headers=_headers(), json=config)
        if response.status_code >= 400:
            raise RuntimeError(f"ElevenLabs agent setup failed ({response.status_code}): {response.text[:300]}")
        agent_id = saved.get("agent_id") or response.json()["agent_id"]
    os.makedirs(DATA, exist_ok=True)
    with open(AGENT_FILE, "w", encoding="utf8") as handle:
        json.dump({"agent_id": agent_id, "digest": digest}, handle)
    return agent_id


class AgentLink:
    """One meeting's line to the agent. Opens a conversation when the gate wakes, closes it when the moment has passed."""

    def __init__(self, workspace, emit, emit_audio, heard=lambda: []):
        self.workspace = workspace
        self.heard = heard                # () -> the lines said in the meeting so far
        self.emit = emit                  # async (dict) -> to the app
        self.emit_audio = emit_audio      # async (pcm bytes, rate) -> to the app's speakers
        self.agent_id = None
        self.socket = None
        self.reader = None
        self.keeper = None
        self.lock = asyncio.Lock()
        self.output_rate = 16000
        self.voice_allowed = True
        self.turn_open_since = 0.0        # a message was sent and the agent has not finished answering
        self.turn_spoke = False
        self.speaking_until = 0.0         # wall-clock time when the audio already sent will have finished playing
        self.follow_up_until = 0.0
        self.last_used = 0.0
        self.turn_kind = ""
        self.turn_started = 0.0
        self.first_audio_ms = None
        self.turn_number = 0
        self.stale_event = 0
        self.last_event = 0
        self.keep_open = False            # hold the conversation open for the whole meeting (faster first answer)
        self.take_floor = self._no_lead_in  # async (kind): called once per turn just before the agent's first audio

    async def _no_lead_in(self, kind):
        return

    # ---------- state ----------

    @property
    def speaking(self):
        return time.time() < self.speaking_until

    @property
    def busy(self):
        """Thinking or speaking: the meeting input waits."""
        if self.speaking:
            return True
        return self.turn_open_since > 0 and time.time() - self.turn_open_since < TURN_LIMIT_SECONDS

    @property
    def in_follow_up(self):
        return self.socket is not None and time.time() < self.follow_up_until

    def state(self):
        if self.speaking:
            return "speaking"
        if self.busy:
            return "thinking"
        return "idle"

    # ---------- connection ----------

    async def prepare(self):
        self.agent_id = await ensure_agent()

    async def _open(self):
        if self.socket is not None:
            return
        self.turn_number = self.stale_event = self.last_event = 0
        if self.agent_id is None:
            await self.prepare()
        url = None
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.get(f"{API}/v1/convai/conversation/get-signed-url", headers=_headers(), params={"agent_id": self.agent_id})
                if response.status_code < 400:
                    url = response.json().get("signed_url")
        except Exception:
            url = None
        if url:
            self.socket = await connect(url, max_size=None, open_timeout=15)
        else:
            self.socket = await connect(f"wss://api.elevenlabs.io/v1/convai/conversation?agent_id={self.agent_id}",
                                        additional_headers=_headers(), max_size=None, open_timeout=15)
        await self.socket.send(json.dumps({"type": "conversation_initiation_client_data"}))
        self.reader = asyncio.create_task(self._read(self.socket))
        self.keeper = asyncio.create_task(self._keep(self.socket))

    async def warm(self):
        """Open the conversation ahead of time and keep it open, so the first answer does not wait for a connection."""
        self.keep_open = True
        async with self.lock:
            await self._open()

    async def interrupt(self):
        """Someone started talking while the agent was speaking: stop at once. The rest of this turn's audio is
        dropped, and people can still answer what it had said so far (the follow-up window stays open)."""
        now = time.time()
        self.voice_allowed = False
        self.speaking_until = now
        if self.turn_spoke or self.turn_open_since:
            self.follow_up_until = now + FOLLOW_UP_SECONDS
        self.turn_open_since = 0.0
        await self.emit({"type": "agent", "state": "idle", "interrupted": True})

    async def close(self):
        self.keep_open = False
        socket, self.socket = self.socket, None
        for task in (self.reader, self.keeper):
            if task is not None and task is not asyncio.current_task():
                task.cancel()
        self.reader = self.keeper = None
        self.turn_open_since = 0.0
        self.follow_up_until = 0.0
        if socket is not None:
            try:
                await socket.close()
            except Exception:
                pass

    async def _keep(self, socket):
        # Tell the platform the "user" is still there so it never re-prompts on its own; hang up when idle.
        try:
            while self.socket is socket:
                await asyncio.sleep(4)
                if self.socket is not socket:
                    return
                idle = not self.busy and not self.in_follow_up and time.time() - self.last_used > 6
                if idle and not self.keep_open:
                    await self.close()
                    await self.emit({"type": "agent", "state": "idle"})
                    return
                await socket.send(json.dumps({"type": "user_activity"}))
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    # ---------- giving the agent the floor ----------

    async def engage(self, kind, line, context, speak=True):
        """The gate woke for `kind` on `line`. `context` is the recent conversation as text."""
        async with self.lock:
            await self._wait_for_floor()
            fresh = self.socket is None
            await self._open()
            self.voice_allowed = speak
            if fresh and context:
                await self.socket.send(json.dumps({"type": "contextual_update", "text": "The meeting so far:\n" + context}))
            await self._send_turn(kind, f"[{kind}] {line}")

    async def follow_up(self, line):
        async with self.lock:
            await self._wait_for_floor()
            if self.socket is None:
                return
            self.voice_allowed = True
            await self._send_turn("follow-up", f"[follow-up] {line}")

    async def _wait_for_floor(self):
        # A new message would cut the agent off mid-turn, so let it finish first.
        started = time.time()
        while self.busy and time.time() - started < TURN_LIMIT_SECONDS + 8:
            await asyncio.sleep(0.05)

    async def overheard(self, line):
        """Keep an open conversation up to date with what is being said, without asking for a reply."""
        if self.socket is not None and not self.lock.locked():
            try:
                await self.socket.send(json.dumps({"type": "contextual_update", "text": "Said in the meeting: " + line}))
            except Exception:
                pass

    async def _send_turn(self, kind, text):
        now = time.time()
        self.turn_kind = kind
        self.turn_open_since = now
        self.turn_started = now
        self.turn_spoke = False
        self.first_audio_ms = None
        self.last_used = now
        self.turn_number += 1
        self.stale_event = self.last_event
        stamp = time.strftime("%A %Y-%m-%d %H:%M")
        await self.socket.send(json.dumps({"type": "user_message", "text": f"(now: {stamp})\n{text}"}))
        await self.emit({"type": "agent", "state": "thinking", "kind": kind})

    def _end_turn(self):
        self.turn_open_since = 0.0
        self.last_used = time.time()
        if self.turn_spoke:
            self.follow_up_until = max(time.time(), self.speaking_until) + FOLLOW_UP_SECONDS

    # ---------- what the agent sends back ----------

    def _is_stale(self, event_id):
        """Events of a turn that a newer message replaced are ignored."""
        if event_id is None:
            return False
        self.last_event = max(self.last_event, int(event_id))
        return int(event_id) <= self.stale_event

    async def _finish_turn(self, turn):
        # The agent has said (or decided not to say) its piece: let the audio play out, then give the floor back.
        while True:
            delay = self.speaking_until - time.time()
            if delay <= 0:
                break
            await asyncio.sleep(delay + 0.05)
        if turn != self.turn_number or self.turn_open_since == 0:
            return
        passed = not self.turn_spoke
        self._end_turn()
        await self.emit({"type": "agent", "state": "idle", "passed": passed})

    async def _read(self, socket):
        try:
            async for raw in socket:
                message = json.loads(raw)
                kind = message.get("type", "")
                if kind == "ping":
                    await socket.send(json.dumps({"type": "pong", "event_id": message["ping_event"]["event_id"]}))
                elif kind == "conversation_initiation_metadata":
                    audio_format = message["conversation_initiation_metadata_event"].get("agent_output_audio_format", "pcm_16000")
                    self.output_rate = int(audio_format.split("_")[1]) if audio_format.startswith("pcm_") else 16000
                elif kind == "audio":
                    event = message["audio_event"]
                    if self._is_stale(event.get("event_id")) or not self.voice_allowed or self.turn_open_since == 0:
                        continue
                    pcm = base64.b64decode(event.get("audio_base_64") or "")
                    if not pcm:
                        continue
                    now = time.time()
                    self.turn_open_since = now
                    if self.first_audio_ms is None:
                        self.first_audio_ms = int((now - self.turn_started) * 1000)
                    if not self.turn_spoke:
                        await self.take_floor(self.turn_kind)    # wait for a pause, then a polite lead-in
                        if not self.voice_allowed or self.turn_open_since == 0:
                            continue                              # someone talked over the lead-in: the turn is over
                        self.turn_open_since = time.time()
                        self.turn_spoke = True
                        await self.emit({"type": "agent", "state": "speaking", "kind": self.turn_kind, "latency_ms": self.first_audio_ms})
                    self.speaking_until = max(now, self.speaking_until) + len(pcm) / 2 / self.output_rate
                    await self.emit_audio(pcm, self.output_rate)
                elif kind == "agent_response":
                    event = message["agent_response_event"]
                    if self._is_stale(event.get("event_id")) or self.turn_open_since == 0:
                        continue          # nothing is ever said unless the gate gave it the floor
                    text = (event.get("agent_response") or "").strip()
                    if text and self.voice_allowed:
                        await self.emit({"type": "said", "text": text, "kind": self.turn_kind})
                    asyncio.create_task(self._finish_turn(self.turn_number))
                elif kind == "client_tool_call":
                    call = message["client_tool_call"]
                    await self._run_tool(socket, call, stale=self._is_stale(call.get("event_id")))
                elif kind == "agent_tool_response":
                    event = message.get("agent_tool_response", {})
                    if event.get("tool_name") == "skip_turn" and not self._is_stale(event.get("event_id")):
                        asyncio.create_task(self._finish_turn(self.turn_number))
                elif kind == "client_error":
                    await self.emit({"type": "error", "message": "Agent: " + json.dumps(message)[:200]})
        except asyncio.CancelledError:
            raise
        except Exception as problem:
            if self.socket is socket:
                await self.emit({"type": "error", "message": "Agent connection lost: " + str(problem)[:160]})
        finally:
            if self.socket is socket:
                self.socket = None
                self.turn_open_since = 0.0
                self.follow_up_until = 0.0

    def _without_unheard_names(self, parameters):
        """The meeting is heard as text without speakers, so a note may only name a person whose name was
        spoken in the sentence the note is about. Any other name is the model's guess and is removed."""
        text = str(parameters.get("text", "")).strip()
        words = {word for word in re.findall(r"[a-z]{4,}", text.lower())}

        def spoken_with_task(name):
            for line in self.heard():
                lower = line.lower()
                if name.lower() in lower and sum(word in lower for word in words) >= 2:
                    return True
            return False

        owner = str(parameters.get("owner", "") or "").strip()
        if owner and not spoken_with_task(owner):
            owner = ""
        match = re.match(r"^([A-Z][a-z]+)\s+(?:will|is going to|agreed to|to|should|needs to)\s+(.*)$", text)
        if match and not spoken_with_task(match.group(1)):
            text = match.group(2)[:1].upper() + match.group(2)[1:]
        return {**parameters, "text": text, "owner": owner}

    async def _run_tool(self, socket, call, stale=False):
        name = call.get("tool_name", "")
        if stale:       # asked for by a turn that has since been replaced: do not act on it
            await socket.send(json.dumps({"type": "client_tool_result", "tool_call_id": call.get("tool_call_id"), "result": "cancelled", "is_error": True}))
            return
        parameters = dict(call.get("parameters") or {})
        if name == "add_note":
            parameters = self._without_unheard_names(parameters)
        try:
            result, card = await asyncio.to_thread(self.workspace.run, name, parameters)
            failed = False
        except Exception as problem:
            result, card, failed = {"error": str(problem)[:200]}, None, True
        self.last_used = time.time()
        self.turn_open_since = time.time()       # the agent continues its turn after the tool result
        if card is not None:
            await self.emit({"type": "card", "card": card})
        if call.get("expects_response", True):
            await socket.send(json.dumps({"type": "client_tool_result", "tool_call_id": call.get("tool_call_id"),
                                          "result": json.dumps(result), "is_error": failed}))
