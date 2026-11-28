# A live budget meeting for two people (Maya, team lead; Tom, finance) with Cue listening in.
# Cue's answers come from workspace/budget.md and workspace/links.json.
# Same format as meeting_script.py: (speaker, line, expected). Check it with:
#   MEETING_SCRIPT=budget_script .venv/bin/python tools/eval_gate.py
SCRIPT = [
    ("Maya", "Okay, let's get through next year's budget. Tom, you've had a first pass at it?", None),
    ("Tom", "I have. Overall we're asking for a bit more than this year, mostly for hiring.", None),
    ("Maya", "Before that, Tom, what did marketing actually spend last quarter? I've lost track.", "lookup"),
    ("Tom", "Right, that was the events push. It should calm down next year.", None),
    ("Maya", "My flight to the conference last week cost a fortune, by the way. Never booking last minute again.", "trap"),
    ("Tom", "So for next year I've pencilled in nine hundred and fifty thousand for engineering, three hundred and twenty thousand for marketing, and two hundred thousand for operations.", "figures"),
    ("Maya", "Can you draw us a quick diagram of the approval steps? Team leads, then finance, then the CEO, then the board.", "show"),
    ("Tom", "Maya, what's the deadline for the final budget? I can't remember the date finance gave us.", "lookup"),
    ("Maya", "Then we've got about two weeks. That's tight but fine.", None),
    ("Maya", "Okay, so we're agreed. We trim marketing and keep all six engineering hires.", "decision"),
    ("Tom", "We should rethink the whole travel policy at some point, but that's a bigger conversation.", "trap"),
    ("Tom", "Can someone send me the budget spreadsheet? I'll update it tonight.", "share"),
    ("Maya", "Let's go through the final numbers together before the deadline. Could we do Thursday or Friday next week?", "schedule"),
    ("Tom", "Friday afternoon works for me. Go ahead and book it.", "follow-up"),
    ("Maya", "Great, that's everything for today. Thanks Tom, thanks everyone.", "wrapup"),
]
