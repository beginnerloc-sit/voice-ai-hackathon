# A short demo meeting that shows every responsibility, including questions people ask each other that Cue can
# answer, with lines that sound close but must stay quiet.
# Same format as meeting_script.py: (speaker, line, expected). Read it aloud, or record it and check it:
#   MEETING_SCRIPT=demo_script .venv/bin/python tools/eval_gate.py
#   MEETING_SCRIPT=demo_script .venv/bin/python tools/make_meeting.py      (writes media/demo.wav)
SCRIPT = [
    ("Maya", "Morning everyone. Quick one today, just the onboarding redesign and the launch.", None),
    ("Tom", "Sounds good. The new flow has been in beta for a while now and people seem to like it.", None),
    ("Maya", "Nice. Does anyone know what our churn rate was last quarter? I want to compare.", "lookup"),
    ("Tom", "No idea off the top of my head, sorry.", None),
    ("Priya", "My son drew a picture of our dog yesterday. Honestly better than my design work.", "trap"),
    ("Tom", "Okay, the October numbers. Forty-eight thousand three hundred monthly active users, sixty-one percent finished onboarding, and three hundred and twelve support tickets.", "figures"),
    ("Maya", "Can you show us a graph of churn over the last three quarters?", "show"),
    ("Priya", "That's a clear downward trend. I think we're ready.", None),
    ("Maya", "Okay, so we're agreed. We ship the onboarding redesign to all users on December fourteenth.", "decision"),
    ("Tom", "Priya, when does the release freeze start again? I don't want us cutting it close.", "lookup"),
    ("Priya", "Oh good, that still gives us a few days of buffer.", None),
    ("Maya", "Tom, how did your chat with the design team go yesterday?", "trap"),
    ("Tom", "Really well, they loved the new illustrations.", None),
    ("Priya", "Tom, how long does App Store review take these days? I need to plan the submission.", "lookup"),
    ("Tom", "Thanks, Cue. Then we submit the build on the tenth.", None),
    ("Maya", "We should really sort out the pricing page someday, but not today.", "trap"),
    ("Priya", "Can someone send me the launch plan? I can never find it.", "share"),
    ("Maya", "We should go through the launch plan together before the freeze. Could everyone do next Tuesday or Wednesday?", "schedule"),
    ("Tom", "Wednesday morning works for me. Go ahead and book it.", "follow-up"),
    ("Priya", "Perfect, I will block the time.", None),
    ("Maya", "Alright, that is everything for today. Thank you all for your time, see you next week.", "wrapup"),
]
