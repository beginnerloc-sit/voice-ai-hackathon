# OpenAI as the voice provider: realtime transcription for hearing, and a Realtime voice model for the agent.
# Same roles and same behaviour as stt.py and agent.py (ElevenLabs); app.py picks one by which key is set.

import asyncio
import base64
import json
import os
import time

import numpy
from websockets.asyncio.client import connect

from agent import PROMPT, FOLLOW_UP_SECONDS, TURN_LIMIT_SECONDS, AgentLink
from tools import TOOL_DEFINITIONS

REALTIME_URL = "wss://api.openai.com/v1/realtime"
SILENT_TOOL = "stay_silent"


def _headers():
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("OPENAI_API_KEY is not set")
    return {"Authorization": "Bearer " + key}


def _to_24k(pcm16k: bytes) -> bytes:
    samples = numpy.frombuffer(pcm16k, dtype="<i2").astype(numpy.float32)
    if len(samples) == 0:
        return b""
    positions = numpy.arange(int(len(samples) * 1.5)) / 1.5
    return numpy.interp(positions, numpy.arange(len(samples)), samples).astype("<i2").tobytes()


class OpenAIStt:
    """Live speech-to-text. Audio in: 16 kHz mono 16-bit PCM. Out: partial and finished sentences."""

    def __init__(self, on_partial, on_final, on_error):
        self.on_partial, self.on_final, self.on_error = on_partial, on_final, on_error
        self.socket = None
        self.reader = self.writer = None
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=400)
        self.running = False
        self.partials = {}
        self.speaking = False              # the service hears a voice on this microphone right now
        self.speech_started_at = 0.0

    def talking_since(self, moment):
        """True when this person is mid-speech, or started speaking again after `moment`."""
        return (self.speaking and time.time() - self.speech_started_at < 30) or self.speech_started_at > moment

    async def start(self):
        self.socket = await connect(REALTIME_URL + "?intent=transcription", additional_headers=_headers(), max_size=None, open_timeout=15)
        transcription = {"model": os.environ.get("OPENAI_STT_MODEL", "gpt-4o-transcribe")}
        language = os.environ.get("STT_LANGUAGE", "en").strip()
        if language:
            transcription["language"] = language
        await self.socket.send(json.dumps({"type": "session.update", "session": {"type": "transcription", "audio": {"input": {
            "format": {"type": "audio/pcm", "rate": 24000},
            "transcription": transcription,
            "turn_detection": {"type": "server_vad", "threshold": 0.5, "prefix_padding_ms": 300,
                               "silence_duration_ms": int(float(os.environ.get("STT_PAUSE_SECONDS", "0.7")) * 1000)},
        }}}}))
        self.running = True
        self.reader = asyncio.create_task(self._read())
        self.writer = asyncio.create_task(self._write())

    def feed(self, pcm: bytes):
        if not self.running:
            return
        if self.queue.full():
            try:
                self.queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        self.queue.put_nowait(pcm)

    async def _write(self):
        try:
            while self.running:
                pcm = await self.queue.get()
                await self.socket.send(json.dumps({"type": "input_audio_buffer.append", "audio": base64.b64encode(_to_24k(pcm)).decode("ascii")}))
        except asyncio.CancelledError:
            raise
        except Exception as problem:
            if self.running:
                await self.on_error("Speech-to-text connection lost: " + str(problem)[:160])

    async def _read(self):
        try:
            async for raw in self.socket:
                message = json.loads(raw)
                kind = message.get("type", "")
                if kind == "conversation.item.input_audio_transcription.delta":
                    item = message.get("item_id", "")
                    self.partials[item] = self.partials.get(item, "") + (message.get("delta") or "")
                    await self.on_partial(self.partials[item])
                elif kind == "input_audio_buffer.speech_started":
                    self.speaking, self.speech_started_at = True, time.time()
                elif kind == "input_audio_buffer.speech_stopped":
                    self.speaking = False
                elif kind == "conversation.item.input_audio_transcription.completed":
                    self.partials.pop(message.get("item_id", ""), None)
                    text = (message.get("transcript") or "").strip()
                    if text:
                        await self.on_final(text)
                elif kind == "error":
                    await self.on_error("Speech-to-text: " + str(message.get("error", {}).get("message", ""))[:160])
        except asyncio.CancelledError:
            raise
        except Exception as problem:
            if self.running:
                await self.on_error("Speech-to-text connection lost: " + str(problem)[:160])

    async def close(self):
        self.running = False
        for task in (self.reader, self.writer):
            if task is not None:
                task.cancel()
        if self.socket is not None:
            try:
                await self.socket.close()
            except Exception:
                pass
        self.socket = None


class OpenAIAgentLink(AgentLink):
    """The agent on an OpenAI Realtime voice model. The gate gives it the floor exactly as with the ElevenLabs agent.
    An idle Realtime session costs nothing, so the line stays open for the whole meeting and it hears every line as context."""

    async def prepare(self):
        _headers()
        self.agent_id = os.environ.get("OPENAI_REALTIME_MODEL", "gpt-realtime")

    async def _open(self):
        if self.socket is not None:
            return
        self.turn_number = 0
        if self.agent_id is None:
            await self.prepare()
        self.output_rate = 24000
        self.socket = await connect(f"{REALTIME_URL}?model={self.agent_id}", additional_headers=_headers(), max_size=None, open_timeout=15)
        tools = [{"type": "function", "name": tool["name"], "description": tool["description"], "parameters": tool["parameters"]} for tool in TOOL_DEFINITIONS]
        tools.append({"type": "function", "name": SILENT_TOOL, "description": "Stay silent. Use whenever speaking is not clearly needed.",
                      "parameters": {"type": "object", "properties": {}}})
        await self.socket.send(json.dumps({"type": "session.update", "session": {
            "type": "realtime",
            "instructions": PROMPT.replace("skip_turn", SILENT_TOOL),
            "output_modalities": ["audio"],
            "audio": {"input": {"turn_detection": None},
                      "output": {"format": {"type": "audio/pcm", "rate": 24000}, "voice": os.environ.get("OPENAI_VOICE", "cedar")}},
            "tools": tools,
            "tool_choice": "auto",
        }}))
        self.reader = asyncio.create_task(self._read(self.socket))

    async def warm(self):
        self.keep_open = True
        async with self.lock:
            await self._open()

    async def _say_to_model(self, text):
        await self.socket.send(json.dumps({"type": "conversation.item.create",
                                           "item": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}}))

    async def _ask_for_response(self):
        modalities = ["audio"] if self.voice_allowed else ["text"]
        await self.socket.send(json.dumps({"type": "response.create", "response": {"output_modalities": modalities}}))

    async def engage(self, kind, line, context, speak=True):
        async with self.lock:
            await self._wait_for_floor()
            fresh = self.socket is None
            await self._open()
            self.voice_allowed = speak
            if fresh and context:
                await self._say_to_model("The meeting so far:\n" + context)
            await self._send_turn(kind, f"[{kind}] {line}")

    async def overheard(self, line):
        if self.socket is not None and not self.lock.locked():
            try:
                await self._say_to_model("Said in the meeting: " + line)
            except Exception:
                pass

    async def _send_turn(self, kind, text):
        now = time.time()
        self.turn_kind = kind
        self.turn_open_since = self.turn_started = self.last_used = now
        self.turn_spoke = False
        self.first_audio_ms = None
        self.turn_number += 1
        await self._say_to_model(f"(now: {time.strftime('%A %Y-%m-%d %H:%M')})\n{text}")
        await self._ask_for_response()
        await self.emit({"type": "agent", "state": "thinking", "kind": kind})

    async def _read(self, socket):
        try:
            async for raw in socket:
                message = json.loads(raw)
                kind = message.get("type", "")
                if kind == "response.output_audio.delta":
                    if not self.voice_allowed or self.turn_open_since == 0:
                        continue
                    pcm = base64.b64decode(message.get("delta") or "")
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
                elif kind == "response.output_audio_transcript.done":
                    text = (message.get("transcript") or "").strip()
                    if text and self.voice_allowed and self.turn_open_since:
                        await self.emit({"type": "said", "text": text, "kind": self.turn_kind})
                elif kind == "response.done":
                    await self._after_response(socket, message.get("response") or {})
                elif kind == "error":
                    await self.emit({"type": "error", "message": "Agent: " + str(message.get("error", {}).get("message", ""))[:200]})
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

    async def _after_response(self, socket, response):
        if self.turn_open_since == 0:
            return
        if response.get("status") == "failed":
            detail = ((response.get("status_details") or {}).get("error") or {}).get("message", "response failed")
            await self.emit({"type": "error", "message": "Agent: " + str(detail)[:200]})
        calls = [item for item in response.get("output") or [] if item.get("type") == "function_call"]
        silent = any(call.get("name") == SILENT_TOOL for call in calls)
        ran = 0
        for call in calls:
            if call.get("name") == SILENT_TOOL:
                continue
            try:
                parameters = json.loads(call.get("arguments") or "{}")
                if call["name"] == "add_note":
                    parameters = self._without_unheard_names(parameters)
                result, card = await asyncio.to_thread(self.workspace.run, call["name"], parameters)
            except Exception as problem:
                result, card = {"error": str(problem)[:200]}, None
            ran += 1
            self.turn_open_since = self.last_used = time.time()
            if card is not None:
                await self.emit({"type": "card", "card": card})
            await socket.send(json.dumps({"type": "conversation.item.create",
                                          "item": {"type": "function_call_output", "call_id": call.get("call_id"), "output": json.dumps(result)}}))
        if ran and not silent:
            await self._ask_for_response()          # the model continues with the tool results
            return
        asyncio.create_task(self._finish_turn(self.turn_number))

    async def interrupt(self):
        socket = self.socket
        await super().interrupt()
        if socket is not None:
            try:
                await socket.send(json.dumps({"type": "response.cancel"}))      # stop generating the rest
            except Exception:
                pass

    async def close(self):
        self.keep_open = False
        socket, self.socket = self.socket, None
        if self.reader is not None and self.reader is not asyncio.current_task():
            self.reader.cancel()
        self.reader = None
        self.turn_open_since = 0.0
        self.follow_up_until = 0.0
        if socket is not None:
            try:
                await socket.close()
            except Exception:
                pass
