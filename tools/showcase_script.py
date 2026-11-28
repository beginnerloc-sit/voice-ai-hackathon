# The meeting in the demo video. It shows, in order: the live transcript, the AI stepping in to speak, memory recall
# (a decision from an earlier meeting, in workspace/past_meetings.md), a visual, staying quiet on small talk,
# note-taking with confirmation, booking a meeting, and the wrap-up that leads to the dashboard.
#   MEETING_SCRIPT=showcase_script .venv/bin/python tools/eval_gate.py
#   MEETING_SCRIPT=showcase_script .venv/bin/python tools/make_meeting.py     (writes media/showcase.wav and .json)
SCRIPT = [
    ("Maya", "Morning everyone. Quick one today, just the onboarding redesign and the launch.", None),
    ("Tom", "Sounds good. The new flow has been in beta for a while now and people seem to like it.", None),
    ("Maya", "Nice. Does anyone know what our churn rate was last quarter? I want to compare.", "lookup"),
    ("Tom", "Can you show us a graph of churn over the last three quarters?", "show"),
    ("Priya", "My son drew a picture of our dog yesterday. Honestly better than my design work.", "trap"),
    ("Priya", "Remind me, what did we decide about the analytics vendor in our last meeting?", "recall"),
    ("Maya", "Okay, so we're agreed. We ship the onboarding redesign to all users on December fourteenth.", "decision"),
    ("Tom", "Yes, go ahead and note that.", "follow-up"),
    ("Priya", "I'll write the release notes and have them ready by Wednesday.", None),
    ("Maya", "We should go through the launch plan together before the freeze. Could everyone do next Tuesday or Wednesday?", "schedule"),
    ("Tom", "Wednesday morning works for me. Go ahead and book it.", "follow-up"),
    ("Maya", "Alright, that is everything for today. Thank you all for your time, see you next week.", "wrapup"),
]
