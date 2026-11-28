# What the agent can do in the meeting: look things up, schedule, share links, keep notes.
# Everything is backed by plain files in workspace/ (yours) and data/ (written by the app).

import json
import os
import re
import time
import uuid
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKSPACE = os.path.join(ROOT, "workspace")
DATA = os.path.join(ROOT, "data")

WORK_START_HOUR = 9
WORK_END_HOUR = 18
STOP_WORDS = set("a an the of to in on for and or is are was were be it this that what whats how many much did do does "
                 "we our us you your i me my at by with from as about can could please tell know anyone".split())


def _read_json(path, default):
    try:
        with open(path, encoding="utf8") as handle:
            return json.load(handle)
    except Exception:
        return default


def _write_json(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf8") as handle:
        json.dump(value, handle, indent=1)
    os.replace(temporary, path)


def _words(text):
    return [word for word in re.findall(r"[a-z0-9]+", text.lower()) if word not in STOP_WORDS and len(word) > 1]


def _stems(text):
    """Words cut to their first four letters, so "spend" finds "spent" and "budgets" finds "budget"."""
    return {word[:4] for word in _words(text)}


class Workspace:
    def __init__(self):
        os.makedirs(DATA, exist_ok=True)
        self.calendar_path = os.path.join(DATA, "calendar.json")
        self.notes_path = os.path.join(DATA, "notes.json")
        if not os.path.exists(self.calendar_path):
            _write_json(self.calendar_path, _read_json(os.path.join(WORKSPACE, "calendar.json"), []))

    # ---------- state for the app ----------

    def snapshot(self):
        return {"events": self.upcoming_events(), "notes": _read_json(self.notes_path, [])}

    def new_meeting(self):
        _write_json(self.notes_path, [])

    def upcoming_events(self):
        now = datetime.now().astimezone()
        events = []
        for event in _read_json(self.calendar_path, []):
            try:
                if datetime.fromisoformat(event["end"]).astimezone() >= now:
                    events.append(event)
            except Exception:
                continue
        return sorted(events, key=lambda event: event["start"])

    def reference(self, limit=6000):
        """The workspace documents as one text, if they are small enough to hand to the agent up front."""
        parts = []
        for name in sorted(os.listdir(WORKSPACE)):
            if name.lower().endswith((".md", ".txt")):
                with open(os.path.join(WORKSPACE, name), encoding="utf8") as handle:
                    parts.append(handle.read().strip())
        text = "\n\n".join(parts)
        return text if len(text) <= limit else ""

    # ---------- tools ----------

    def lookup(self, query):
        wanted = _stems(query)
        if not wanted:
            return {"found": False}
        scored = []
        memory = os.path.join(DATA, "memory")          # decisions and tasks of earlier meetings
        files = [os.path.join(WORKSPACE, name) for name in sorted(os.listdir(WORKSPACE))]
        files += [os.path.join(memory, name) for name in sorted(os.listdir(memory))] if os.path.isdir(memory) else []
        for path in files:
            name = os.path.basename(path)
            if not name.lower().endswith((".md", ".txt")):
                continue
            with open(path, encoding="utf8") as handle:
                text = handle.read()
            for passage in re.split(r"\n\s*\n|\n(?=[-*#])", text):
                passage = passage.strip()
                if len(passage) < 8 or (passage.startswith("#") and "\n" not in passage):
                    continue                  # a heading on its own answers nothing
                have = _stems(passage)
                overlap = len(wanted & have)
                if overlap:
                    scored.append((overlap / (len(wanted) ** 0.5 * len(have) ** 0.25), passage, name))
        scored.sort(reverse=True)
        best = [{"text": passage[:500], "source": name} for score, passage, name in scored[:3] if score >= 0.5]
        return {"found": bool(best), "passages": best}

    def find_time(self, dates, duration_minutes=30):
        duration = timedelta(minutes=max(15, min(int(duration_minutes or 30), 240)))
        zone = datetime.now().astimezone().tzinfo
        now = datetime.now().astimezone()
        busy = []
        for event in _read_json(self.calendar_path, []):
            try:
                busy.append((datetime.fromisoformat(event["start"]).astimezone(), datetime.fromisoformat(event["end"]).astimezone()))
            except Exception:
                continue
        result = []
        for date_text in (dates or [])[:5]:
            try:
                day = datetime.fromisoformat(str(date_text)[:10]).replace(tzinfo=zone)
            except Exception:
                continue
            slots = []
            start = day.replace(hour=WORK_START_HOUR, minute=0)
            while start + duration <= day.replace(hour=WORK_END_HOUR, minute=0) and len(slots) < 3:
                end = start + duration
                if start > now and all(end <= busy_start or start >= busy_end for busy_start, busy_end in busy):
                    slots.append(start.isoformat(timespec="minutes"))
                    start = end + timedelta(minutes=60)      # spread the suggestions out
                else:
                    start += timedelta(minutes=30)
            result.append({"date": day.strftime("%A %Y-%m-%d"), "free_slots": slots})
        return {"duration_minutes": int(duration.total_seconds() // 60), "days": result}

    def book_meeting(self, title, start, duration_minutes=30):
        zone = datetime.now().astimezone().tzinfo
        begin = datetime.fromisoformat(str(start))
        if begin.tzinfo is None:
            begin = begin.replace(tzinfo=zone)
        end = begin + timedelta(minutes=max(15, min(int(duration_minutes or 30), 240)))
        events = _read_json(self.calendar_path, [])
        for event in events:
            try:
                other_start = datetime.fromisoformat(event["start"]).astimezone()
                other_end = datetime.fromisoformat(event["end"]).astimezone()
            except Exception:
                continue
            if begin < other_end and end > other_start:
                return {"booked": False, "reason": "That time overlaps with " + event.get("title", "another event")}
        event = {"id": uuid.uuid4().hex[:8], "title": str(title)[:80] or "Meeting",
                 "start": begin.isoformat(timespec="minutes"), "end": end.isoformat(timespec="minutes"), "new": True}
        events.append(event)
        _write_json(self.calendar_path, events)
        return {"booked": True, "event": event}

    def add_note(self, kind, text, owner=""):
        kind = "action" if str(kind).lower().startswith("a") else "decision"
        notes = _read_json(self.notes_path, [])
        text = str(text).strip()[:240]
        text = text[:1].upper() + text[1:]
        same = lambda note: note["kind"] == kind and _stems(note["text"]) == _stems(text)      # already noted, in other words or not
        if any(same(note) for note in notes):
            return {"saved": True, "note": None}
        note = {"id": uuid.uuid4().hex[:8], "kind": kind, "text": text, "owner": str(owner or "")[:40], "at": time.time()}
        notes.append(note)
        _write_json(self.notes_path, notes)
        return {"saved": True, "note": note}

    def get_notes(self):
        return {"notes": [{"kind": note["kind"], "text": note["text"], "owner": note["owner"]} for note in _read_json(self.notes_path, [])]}

    def share_link(self, query):
        wanted = set(_words(query))
        best, best_score = None, 0
        for link in _read_json(os.path.join(WORKSPACE, "links.json"), []):
            have = set(_words(link.get("title", "") + " " + " ".join(link.get("keywords", []))))
            score = len(wanted & have)
            if score > best_score:
                best, best_score = link, score
        if best is None:
            return {"shared": False}
        return {"shared": True, "link": {"title": best["title"], "url": best["url"]}}

    # ---------- the shared stage ----------

    @staticmethod
    def show_chart(parameters):
        labels = [str(label)[:24] for label in (parameters.get("labels") or [])][:24]
        series = []
        for item in (parameters.get("series") or [])[:4]:
            values = []
            for value in (item.get("values") or [])[:len(labels)]:
                try:
                    values.append(float(value))
                except Exception:
                    values.append(0.0)
            if values:
                series.append({"name": str(item.get("name", ""))[:30], "values": values})
        if not labels or not series:
            raise ValueError("a chart needs labels and at least one series of numbers")
        kind = str(parameters.get("kind", "bar")).lower()
        return {"kind": kind if kind in ("bar", "line", "pie") else "bar", "title": str(parameters.get("title", ""))[:80],
                "unit": str(parameters.get("unit", ""))[:8], "labels": labels, "series": series}

    @staticmethod
    def draw_diagram(parameters):
        nodes = [str(node)[:40] for node in (parameters.get("nodes") or []) if str(node).strip()][:12]
        if len(nodes) < 2:
            raise ValueError("a diagram needs at least two nodes")
        layout = str(parameters.get("layout", "flow")).lower()
        return {"layout": layout if layout in ("flow", "cycle", "tree") else "flow", "title": str(parameters.get("title", ""))[:80], "nodes": nodes}

    @staticmethod
    def show_3d(parameters):
        objects = []
        for item in (parameters.get("objects") or [])[:24]:
            shape = str(item.get("shape", "box")).lower()

            def triple(value, default):
                try:
                    numbers = [float(number) for number in value][:3]
                    return numbers + [default] * (3 - len(numbers))
                except Exception:
                    return [default] * 3
            objects.append({"shape": shape if shape in ("box", "sphere", "cylinder", "cone", "torus") else "box",
                            "size": triple(item.get("size"), 1.0), "position": triple(item.get("position"), 0.0),
                            "axis": str(item.get("axis", "y")).lower() if str(item.get("axis", "y")).lower() in ("x", "y", "z") else "y",
                            "color": str(item.get("color", "#7c9cff"))[:9], "label": str(item.get("label", ""))[:30]})
        if not objects:
            raise ValueError("a 3D view needs at least one object")
        return {"title": str(parameters.get("title", ""))[:80], "objects": objects}

    # ---------- dispatch ----------

    def run(self, name, parameters):
        """Returns (result for the agent, card for the app or None)."""
        parameters = parameters or {}
        if name == "lookup":
            return self.lookup(parameters.get("query", "")), None
        if name == "find_time":
            return self.find_time(parameters.get("dates", []), parameters.get("duration_minutes", 30)), None
        if name == "book_meeting":
            result = self.book_meeting(parameters.get("title", "Meeting"), parameters.get("start", ""), parameters.get("duration_minutes", 30))
            return result, ({"kind": "event", **result["event"]} if result.get("booked") else None)
        if name == "add_note":
            result = self.add_note(parameters.get("kind", "decision"), parameters.get("text", ""), parameters.get("owner", ""))
            if result["note"] is None:
                return {"saved": True, "already_noted": True}, None
            return {"saved": True}, {**result["note"], "kind": "note", "note_kind": result["note"]["kind"]}
        if name == "get_notes":
            return self.get_notes(), None
        if name == "share_link":
            result = self.share_link(parameters.get("query", ""))
            return result, ({"kind": "link", **result["link"]} if result.get("shared") else None)
        if name == "show_chart":
            return {"shown": True}, {"kind": "chart", "data": self.show_chart(parameters)}
        if name == "draw_diagram":
            return {"shown": True}, {"kind": "diagram", "data": self.draw_diagram(parameters)}
        if name == "show_3d":
            return {"shown": True}, {"kind": "model", "data": self.show_3d(parameters)}
        if name == "clear_board":
            return {"cleared": True}, {"kind": "clear"}
        raise ValueError("unknown tool " + str(name))


# Tool definitions sent to ElevenLabs when the agent is created (client tools: the agent asks, this app runs them).
def _text(description):
    return {"type": "string", "description": description}


TOOL_DEFINITIONS = [
    {"name": "lookup", "description": "Search the team's workspace documents for a fact, figure or detail. Returns matching passages, or found=false.",
     "parameters": {"type": "object", "required": ["query"], "properties": {"query": _text("What to look for, in a few keywords")}}},
    {"name": "find_time", "description": "Find free slots in the team calendar on the given dates.",
     "parameters": {"type": "object", "required": ["dates"], "properties": {
         "dates": {"type": "array", "description": "Candidate dates as YYYY-MM-DD", "items": _text("A date as YYYY-MM-DD")},
         "duration_minutes": {"type": "integer", "description": "Meeting length in minutes, default 30"}}}},
    {"name": "book_meeting", "description": "Put a meeting in the team calendar. Only after someone in the meeting agreed to the time.",
     "parameters": {"type": "object", "required": ["title", "start"], "properties": {
         "title": _text("Short title of the meeting"),
         "start": _text("Start time, ISO 8601, exactly one of the slots returned by find_time"),
         "duration_minutes": {"type": "integer", "description": "Meeting length in minutes, default 30"}}}},
    {"name": "add_note", "description": "Record a decision the team made or a task someone committed to.",
     "parameters": {"type": "object", "required": ["kind", "text"], "properties": {
         "kind": {"type": "string", "description": "decision or action", "enum": ["decision", "action"]},
         "text": _text("The decision or task in one short sentence"),
         "owner": _text("Who will do it, if a name was said, else empty")}}},
    {"name": "get_notes", "description": "Read back the decisions and tasks recorded in this meeting.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "show_chart", "description": "Put a chart on the shared board for everyone. Use real numbers only: the figures people said in the meeting, or figures from lookup.",
     "parameters": {"type": "object", "required": ["kind", "title", "labels", "series"], "properties": {
         "kind": {"type": "string", "description": "bar, line or pie", "enum": ["bar", "line", "pie"]},
         "title": _text("Short chart title"),
         "unit": _text("Unit shown after values, such as % or k, else empty"),
         "labels": {"type": "array", "description": "Category labels in order", "items": _text("One label")},
         "series": {"type": "array", "description": "One or more series of numbers, each as long as labels", "items": {"type": "object", "required": ["name", "values"], "properties": {
             "name": _text("Series name"),
             "values": {"type": "array", "description": "The numbers", "items": {"type": "number", "description": "One value"}}}}}}}},
    {"name": "draw_diagram", "description": "Draw a diagram on the shared whiteboard: a process, a cycle or a hierarchy.",
     "parameters": {"type": "object", "required": ["layout", "nodes"], "properties": {
         "layout": {"type": "string", "description": "flow (steps in order), cycle (a loop) or tree (first node is the root, the rest are its children)", "enum": ["flow", "cycle", "tree"]},
         "title": _text("Short title"),
         "nodes": {"type": "array", "description": "Node labels in order, two to twelve, a few words each", "items": _text("One node label")}}}},
    {"name": "show_3d", "description": "Show a 3D model on the shared board, built from simple shapes. Units are arbitrary; keep sizes between 0.2 and 6. Y is up, X is the length, Z is the width. Parts must touch or overlap, never float.",
     "parameters": {"type": "object", "required": ["title", "objects"], "properties": {
         "title": _text("Short title"),
         "objects": {"type": "array", "description": "The shapes that make up the model", "items": {"type": "object", "required": ["shape", "size"], "properties": {
             "shape": {"type": "string", "description": "box, sphere, cylinder, cone or torus", "enum": ["box", "sphere", "cylinder", "cone", "torus"]},
             "size": {"type": "array", "description": "Box: width (x), height (y), depth (z). Cylinder and cone: diameter, then length along its axis. Sphere: diameter. Torus: outer diameter, then tube thickness.", "items": {"type": "number", "description": "A length"}},
             "axis": {"type": "string", "description": "Direction a cylinder, cone or torus points along: x, y or z. Default y (standing up). A car wheel uses z.", "enum": ["x", "y", "z"]},
             "position": {"type": "array", "description": "Centre x, y, z; default 0,0,0", "items": {"type": "number", "description": "A coordinate"}},
             "color": _text("CSS hex colour such as #7c9cff"),
             "label": _text("What this part is, else empty")}}}}}},
    {"name": "clear_board", "description": "Wipe the shared board: every chart, diagram, model and drawing.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "share_link", "description": "Post a document, file or dashboard link in the meeting chat.",
     "parameters": {"type": "object", "required": ["query"], "properties": {"query": _text("Which document, in a few keywords")}}},
]
