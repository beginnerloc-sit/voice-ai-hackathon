# Plays a recording through the running server (as the app's play button does) and prints what happened, with times.
#   .venv\Scripts\python tools\run_meeting.py [file.wav]
import asyncio, json, sys, time
from websockets.asyncio.client import connect

async def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "meeting.wav"
    async with connect("ws://127.0.0.1:8100/ws", max_size=None) as ws:
        for _ in range(120):
            status = json.loads(await ws.recv())
            if status.get("type") == "status" and status.get("gate") and status.get("voice"):
                break
            await asyncio.sleep(0.5)
        await ws.send(json.dumps({"type": "start", "source": "file", "file": name}))
        t0 = time.time(); last_line = t0; spoke = wakes = 0
        async for raw in ws:
            if isinstance(raw, bytes):
                continue
            m = json.loads(raw); kind = m["type"]; t = time.time() - t0
            if kind == "line": last_line = time.time(); print(f"{t:6.1f}  {m['line']['text']}")
            elif kind == "wake": wakes += 1; print(f"{t:6.1f}      * wake {m['kind']} p={m['p']} (+{time.time()-last_line:.2f}s after transcript)")
            elif kind == "agent" and m.get("lead_in"): print(f"{t:6.1f}      ~ lead-in: {m['lead_in']}")
            elif kind == "agent" and m.get("yielded"): print(f"{t:6.1f}      ~ someone carried on: waiting for them to finish")
            elif kind == "agent" and m["state"] == "speaking": print(f"{t:6.1f}      . first audio {m.get('latency_ms')} ms after wake")
            elif kind == "agent" and m.get("passed"): print(f"{t:6.1f}      . stayed silent")
            elif kind == "said": spoke += 1; print(f"{t:6.1f}      > {m['text']}")
            elif kind == "card": print(f"{t:6.1f}      + {m['card'].get('note_kind') or m['card']['kind']}: {m['card'].get('text') or m['card'].get('title')} {m['card'].get('start','')}")
            elif kind == "error": print(f"{t:6.1f}      ! {m['message']}")
            elif kind == "ended": break
        print(f"\nwakes {wakes}, spoke {spoke}")
asyncio.run(main())
