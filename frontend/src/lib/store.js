// One small store for the whole app. Components read slices with useStore(select); the connection writes to it.
import { useSyncExternalStore } from "react";

const listeners = new Set();

export const initialState = {
  status: {},                 // the server's status: gate, voice, people, saved_run, source…
  phase: "lobby",             // "lobby" | "room" | "summary"
  moments: [],                // the important moments of the meeting so far
  cast: [],                   // a recording's speakers (shown as tiles while it plays)
  castSpeaking: null,         // which of them is speaking now
  summary: null,              // the dashboard of the meeting that just ended
  demo: false,                // playing the demo video's meeting
  watching: false,            // replaying the last meeting instead of being in one
  me: null,                   // { id, name, voice }
  peers: [],                  // the other people in the room
  speaking: {},               // person id -> true while their voice is playing here
  lines: [],                  // the transcript
  woke: {},                   // line id -> responsibility kind that woke the agent on it
  partial: null,              // { speaker, text } of the sentence being spoken now
  said: [],                   // what the agent said, interleaved with the transcript by time
  chat: [],
  notes: [],
  events: [],
  stage: { open: false, strokes: [], items: [], sketch: [] },
  boardView: "board",         // "board": the AI's charts, diagrams and models; "whiteboard": the shared Excalidraw
  agent: { state: "idle" },
  tab: "talk",
  micOn: true,
  camOn: true,
  localStream: null,
  toast: null,
  settingsOpen: false,
};

let state = initialState;

export const getState = () => state;

export function setState(patch) {
  state = { ...state, ...(typeof patch === "function" ? patch(state) : patch) };
  for (const listener of listeners) listener();
}

export function useStore(select = (s) => s) {
  return useSyncExternalStore(
    (listener) => { listeners.add(listener); return () => listeners.delete(listener); },
    () => select(state),
  );
}

let toastTimer;
export function toast(text, ms = 3500) {
  if (!text) return;
  clearTimeout(toastTimer);
  setState({ toast: { text, id: Date.now() } });
  toastTimer = setTimeout(() => setState({ toast: null }), ms);
}
