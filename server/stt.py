# Live speech-to-text: ElevenLabs Scribe realtime over WebSocket.
# Audio in: 16 kHz mono 16-bit PCM. Out: partial and committed (sentence-level) transcripts.

import asyncio
import base64
import json
import os
from urllib.parse import urlencode

from websockets.asyncio.client import connect

STT_URL = "wss://api.elevenlabs.io/v1/speech-to-text/realtime"


class SttStream:
    def __init__(self, on_partial, on_final, on_error):
        self.on_partial = on_partial
        self.on_final = on_final
        self.on_error = on_error
        self.socket = None
        self.reader = None
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=400)
        self.writer = None
        self.running = False

    async def start(self):
        key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
        if not key:
            raise RuntimeError("ELEVENLABS_API_KEY is not set")
        query = {
            "model_id": os.environ.get("STT_MODEL", "scribe_v2_realtime"),
            "audio_format": "pcm_16000",
            "commit_strategy": "vad",
            "vad_silence_threshold_secs": os.environ.get("STT_PAUSE_SECONDS", "0.6"),
        }
        language = os.environ.get("STT_LANGUAGE", "en").strip()
        if language:
            query["language_code"] = language
        self.socket = await connect(STT_URL + "?" + urlencode(query), additional_headers={"xi-api-key": key},
                                    max_size=None, open_timeout=15)
        self.running = True
        self.reader = asyncio.create_task(self._read())
        self.writer = asyncio.create_task(self._write())

    def feed(self, pcm: bytes):
        # Never block the audio path; drop the oldest audio if the network stalls.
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
                await self.socket.send(json.dumps({
                    "message_type": "input_audio_chunk",
                    "audio_base_64": base64.b64encode(pcm).decode("ascii"),
                    "commit": False,
                    "sample_rate": 16000,
                }))
        except asyncio.CancelledError:
            raise
        except Exception as problem:
            if self.running:
                await self.on_error("Speech-to-text connection lost: " + str(problem)[:160])

    async def _read(self):
        try:
            async for raw in self.socket:
                message = json.loads(raw)
                kind = message.get("message_type", "")
                if kind == "partial_transcript":
                    await self.on_partial(message.get("text", ""))
                elif kind in ("committed_transcript", "committed_transcript_with_timestamps"):
                    text = (message.get("text") or "").strip()
                    if text:
                        await self.on_final(text)
                elif kind in ("session_started", "warning", "insufficient_audio_activity", "commit_throttled"):
                    continue
                elif "error" in message or kind.endswith("error"):
                    await self.on_error("Speech-to-text: " + str(message.get("error") or kind)[:160])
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
