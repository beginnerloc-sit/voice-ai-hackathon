# Runs the scripted meeting through the gate (text only, no audio, no agent) and checks every line:
# the expected responsibility must wake, and nothing may wake on a trap or on ordinary talk.
#   .venv\Scripts\python tools\eval_gate.py [threshold] [minimum_probability] [winner_share]
# MEETING_SCRIPT=demo_script checks tools/demo_script.py instead of tools/meeting_script.py.
# Each line is judged the way the app judges it: only a new high counts, figures need enough numbers, and a
# handled (or dismissed) wake is forgotten so it does not mask the next line.
import os, sys, json, importlib
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server")); sys.path.insert(0, os.path.join(ROOT, "tools"))
os.environ.setdefault("LISTENER_MODEL_FOLDER", os.path.join(os.path.dirname(ROOT), "realtime", "models", "fine_tuned_nli_v14_forms_512_weights32"))
import app as cue                    # for the default configuration
from gate import ListenerModel, Gate
SCRIPT = importlib.import_module(os.environ.get("MEETING_SCRIPT", "meeting_script")).SCRIPT

config = cue.load_config()
settings = dict(config["settings"])
if len(sys.argv) > 1: settings["threshold"] = float(sys.argv[1])
if len(sys.argv) > 2: settings["minimum_probability"] = float(sys.argv[2])
if len(sys.argv) > 3: settings["winner_share"] = float(sys.argv[3])
kinds = [item["kind"] for item in config["responsibilities"]]
gate = Gate(ListenerModel(), [item["text"] for item in config["responsibilities"]], settings)
print("settings", settings); print("        " + " ".join(f"{k[:6]:>6}" for k in kinds))
wrong = missed = hit = 0
earlier = ""
for speaker, text, expected in SCRIPT:
    before, step_before = len(gate.token_ids), gate.steps_done
    results = gate.add_utterance(text)
    wakes = [w for r in results for w in r["wakes"] if cue.is_new_high(gate, w)]
    enough = cue.count_numbers(text) >= 2 and cue.count_numbers(text) + cue.count_numbers(earlier) >= 3
    woke = sorted({kinds[w["responsibility_index"]] for w in wakes if enough or kinds[w["responsibility_index"]] != "figures"})
    if wakes:
        cue.forget_handled(gate, before, step_before)
    earlier = text
    top = [max(r["probabilities"][i] for r in results) for i in range(len(kinds))]
    want = expected if expected not in (None, "trap", "follow-up") else None
    verdict = ""
    if want and want in woke and len(woke) == 1: hit += 1; verdict = "ok"
    elif want and want in woke: hit += 1; wrong += len(woke) - 1; verdict = "ok + EXTRA " + ",".join(k for k in woke if k != want)
    elif want: missed += 1; verdict = "MISSED" + (" (woke " + ",".join(woke) + ")" if woke else ""); wrong += len(woke)
    elif woke: wrong += len(woke); verdict = "WRONG " + ",".join(woke)
    print(f"{(expected or ''):>9} " + " ".join(f"{p:6.2f}" for p in top) + f"  {verdict:<22} {text[:70]}")
print(f"\nhit {hit}  missed {missed}  wrong {wrong}  gate {results[-1]['gate_ms']:.0f} ms/check")
