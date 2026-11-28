# Films the demo video. The server must be running and the recording made (tools/make_meeting.py).
#   .venv/bin/python tools/record_demo.py [showcase.wav]
# A headless browser opens the app in demo mode (/?demo=<file>) and its screen is recorded. A headless browser has no
# speakers, so the sound is rebuilt from the server's own tape of the meeting (data/runs/*.run), which holds every
# piece of audio it sent with its time. ffmpeg joins the two into media/cue-demo.mp4.
import json, os, shutil, struct, subprocess, sys, time, wave
import numpy
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA, MEDIA = os.path.join(ROOT, "data"), os.path.join(ROOT, "media")
FILE = sys.argv[1] if len(sys.argv) > 1 else "showcase.wav"
WIDTH, HEIGHT, RATE = 1280, 720, 24000
WORK = os.path.join(DATA, "demo-recording")
SERVER = os.environ.get("CUE_URL", "http://127.0.0.1:8100")      # e.g. a second copy of the server, so a live meeting is left alone


def film():
    """Returns (video path, when the page was created, when the meeting was started), both as wall-clock times."""
    shutil.rmtree(WORK, ignore_errors=True)
    os.makedirs(WORK)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(args=["--autoplay-policy=no-user-gesture-required", "--force-color-profile=srgb"])
        context = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, color_scheme="dark",
                                      record_video_dir=WORK, record_video_size={"width": WIDTH, "height": HEIGHT})
        created = time.time()
        page = context.new_page()
        page.goto(f"{SERVER}/?demo={FILE}")
        page.wait_for_function("window.__demoStartedWall", timeout=60_000)
        started = page.evaluate("window.__demoStartedWall") / 1000
        print(f"Meeting started {started - created:.1f} s into the video; filming…", flush=True)
        page.wait_for_function("window.__demoDone === true", timeout=420_000)
        path = page.video.path()
        context.close()
        browser.close()
    return path, created, started


def sound(tape, lead):
    """The meeting's audio as people in it heard it, from the tape, with `lead` seconds of silence in front."""
    track = numpy.zeros(int(RATE * (lead + 600)), dtype=numpy.float32)
    playhead, last = {}, 0.0
    with open(tape, "rb") as file:
        while True:
            header = file.read(13)
            if len(header) < 13:
                break
            offset, kind, size = struct.unpack("<dBI", header)
            payload = file.read(size)
            if kind != 1 or size <= 5:
                continue
            tag, rate = struct.unpack("<BI", payload[:5])
            samples = numpy.frombuffer(payload[5:], dtype="<i2").astype(numpy.float32) / 32768
            if rate != RATE:
                positions = numpy.arange(0, len(samples), rate / RATE)
                samples = numpy.interp(positions, numpy.arange(len(samples)), samples)
            # Pieces of one voice play one after another, as in the browser: the AI's audio arrives faster than it plays.
            start = max(offset + 0.03, playhead.get(tag, 0.0))
            playhead[tag] = start + len(samples) / RATE
            at = int((lead + start) * RATE)
            track[at:at + len(samples)] += samples
            last = max(last, lead + playhead[tag])
    return numpy.clip(track[:int((last + 1) * RATE)], -1, 1)


def main():
    backup = {name: open(os.path.join(DATA, name)).read() for name in ("calendar.json", "notes.json") if os.path.exists(os.path.join(DATA, name))}
    try:
        video, created, started = film()
    finally:
        time.sleep(1)
        for name, text in backup.items():                 # the demo's booking and notes do not stay in the real data
            open(os.path.join(DATA, name), "w").write(text)
    runs = os.path.join(DATA, "runs")
    tape = max((os.path.join(runs, name) for name in os.listdir(runs) if name.endswith(".run")), key=os.path.getmtime)
    track = sound(tape, started - created)
    audio = os.path.join(WORK, "sound.wav")
    with wave.open(audio, "wb") as out:
        out.setnchannels(1); out.setsampwidth(2); out.setframerate(RATE)
        out.writeframes((track * 32767).astype("<i2").tobytes())
    result = os.path.join(MEDIA, "cue-demo.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", video, "-i", audio, "-c:v", "libx264", "-preset", "slow", "-crf", "18",
                    "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", result], check=True)
    print("Wrote", result, f"(tape {os.path.basename(tape)}, sound {len(track) / RATE:.0f} s)")


if __name__ == "__main__":
    main()
