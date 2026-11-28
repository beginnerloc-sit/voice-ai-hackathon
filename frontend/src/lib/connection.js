// The line to the server (one WebSocket for everything), the join/leave flow, and the camera calls between people.
import { getState, initialState, setState, toast } from "./store.js";
import { audioContext, playFrame, setVoiceListener, startHearing, stopAgentAudio, stopHearing } from "./audio.js";

let socket = null;
let closing = false;                      // the page is going away: don't treat the socket closing as a lost line
export const pulse = { history: [] };     // gate scores, drawn by the header without going through React

export function connect() {
  socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  socket.binaryType = "arraybuffer";
  socket.onmessage = (event) => (typeof event.data === "string" ? onMessage(JSON.parse(event.data)) : playFrame(event.data));
  socket.onclose = () => {
    if (getState().phase === "room" && !getState().watching && !closing) { toast("Connection lost, reconnecting…"); leave(false, true); }
    setTimeout(connect, 1500);
  };
}

export const send = (message) => socket?.readyState === 1 && socket.send(JSON.stringify(message));
const sendBytes = (bytes) => socket?.readyState === 1 && socket.send(bytes);

// ---------- what the server says ----------

function onMessage(m) {
  const s = getState();
  switch (m.type) {
    case "status":
      setState({ status: m });
      if (s.watching && !s.demo && s.phase === "room" && m.source === null) setState({ watching: false, phase: "lobby" });
      return;
    case "welcome": return onWelcome(m);
    case "snapshot": return applySnapshot(m);
    case "peer_joined": return addPeer(m.peer, false);
    case "peer_left": return removePeer(m.id);
    case "peer_update":           // someone muted/unmuted or turned their camera off/on
      return setState({ peers: s.peers.map((p) => (p.id === m.peer.id ? { ...p, mic: m.peer.mic, camera: m.peer.camera } : p)) });
    case "rtc": return onSignal(m.from, m.data);
    case "partial": return setState({ partial: m.text ? { speaker: m.speaker, text: m.text } : null });
    case "line": return setState({ lines: [...s.lines, m.line], partial: null });
    case "scores":
      pulse.history.push(m.p);
      if (pulse.history.length > 240) pulse.history.shift();
      return;
    case "wake": return setState({ woke: { ...s.woke, [m.line]: m.kind } });
    case "agent": return setState({ agent: { ...s.agent, ...m, latency: m.latency_ms ?? s.agent.latency } });
    case "agent_stop": stopAgentAudio(); return setState({ agent: { state: "idle", interrupted: m.by } });
    case "said": return setState({ said: [...s.said, { text: m.text, at: Date.now(), after: s.lines.at(-1)?.id ?? 0, latency: s.agent.latency }] });
    case "chat": return addChat(m.message, true);
    case "stage": {
      const stage = { open: false, strokes: [], items: [], sketch: [], ...m.stage };
      if (!stage.sketch.length && s.stage.sketch?.length) for (const listener of sketchListeners) listener([], true);   // cleared
      return setState({ stage });
    }
    case "stroke": {
      const stroke = { ...m.stroke, replay: m.by !== s.me?.id };     // others' strokes are replayed as drawn
      return setState({ stage: { ...s.stage, open: true, strokes: [...s.stage.strokes, stroke] } });
    }
    case "sketch": for (const listener of sketchListeners) listener(m.elements); return;
    case "card": return addCard(m.card, true);
    case "moment": return setState({ moments: [...s.moments, m.moment] });
    case "speaker": return setState({ castSpeaking: m.name });
    case "ended": if (!s.demo) toast("Meeting ended"); return s.phase === "room" && s.watching ? showSummary() : undefined;
    case "error": return toast(m.message, 6000);
  }
}

function applySnapshot(m) {
  setState({
    lines: m.lines || [], chat: m.chat || [], woke: {},
    said: (m.said || []).map((entry, i) => ({ text: entry.text, after: entry.after, at: i })),
    moments: m.moments || [], cast: m.cast || [],
    events: (m.events || []).slice(0, 6), notes: (m.notes || []).map((n) => ({ ...n, fresh: false })),
    stage: { open: false, strokes: [], items: [], ...(m.stage || {}) },
  });
}

function addChat(message, fresh) {
  setState((s) => ({ chat: [...s.chat, message], tab: fresh && message.agent ? "chat" : s.tab }));
}

function addCard(card, fresh) {
  if (card.kind === "event") setState((s) => ({ events: [{ ...card, fresh }, ...s.events].slice(0, 6), tab: "notes" }));
  else if (card.kind === "note") setState((s) => ({ notes: [...s.notes, { ...card, kind: card.note_kind, fresh }], tab: "notes" }));
  else if (card.kind === "link") addChat({ from: getState().status.agent_name || "Cue", agent: true, text: card.title, url: card.url, id: card.url + Date.now() }, fresh);
}

// ---------- joining and leaving ----------

export async function join(name) {
  audioContext();
  localStorage.setItem("cue-name", name);
  await startMedia();
  send({ type: "join", name, mic: getState().micOn, camera: getState().camOn });
}

export function watchLastMeeting() {
  audioContext();
  enterHistory();
  setState({ ...roomReset(), watching: true, phase: "room" });
  send({ type: "start", source: "replay" });
}

function roomReset() {
  pulse.history = [];
  return { lines: [], said: [], woke: {}, chat: [], notes: [], events: [], partial: null, peers: [], speaking: {},
           moments: [], cast: [], castSpeaking: null, summary: null,
           agent: { state: "idle" }, stage: initialState.stage, tab: "talk" };
}

function onWelcome(m) {
  enterHistory();
  setState({ ...roomReset(), me: m.you, phase: "room", watching: false });
  applySnapshot(m);
  for (const peer of m.peers) addPeer(peer, true);              // the newcomer calls everyone already here
}

// ---------- the dashboard of a meeting ----------

export async function showSummary() {
  for (let attempt = 0; attempt < 4; attempt++) {
    try {
      const response = await fetch("/api/summary");
      if (response.ok) { setState({ summary: await response.json(), phase: "summary" }); return true; }
    } catch { /* try again */ }
    await new Promise((resolve) => setTimeout(resolve, 400));
  }
  return false;
}

export function closeSummary() { setState({ phase: "lobby", summary: null, watching: false, demo: false }); }

// The demo video: play a recording from media/ into the meeting and watch it, with the room looking live.
export function startDemo(file) {
  audioContext();
  window.__demoStartedWall = Date.now();
  setState({ ...roomReset(), watching: true, demo: true, phase: "room" });
  send({ type: "start", source: "file", file });
}

// ---------- leaving for real: Back, closing the tab, or the page being put away ----------
// Being in the room is a step in the browser's history, so Back leaves the meeting instead of leaving the page
// with the microphone still running. Closing or hiding the page stops the microphone and camera at once, and a page
// the browser restores from its back/forward cache is reloaded rather than resumed half-connected.

function enterHistory() {
  if (history.state?.cue !== "room") history.pushState({ cue: "room" }, "");
}

addEventListener("popstate", () => {
  if (getState().phase === "room") leave(true, true);
});

addEventListener("pagehide", () => {
  closing = true;
  if (getState().phase === "room" && !getState().watching) send({ type: "leave" });
  stopMedia();
  socket?.close();
});

addEventListener("pageshow", (event) => { if (event.persisted) location.reload(); });

export function leave(tell = true, fromHistory = false) {
  if (!fromHistory && history.state?.cue === "room") { history.back(); return; }   // popstate finishes leaving
  if (history.state?.cue === "room") history.replaceState(null, "");                // e.g. the connection dropped
  const s = getState();
  if (s.watching) { send({ type: "stop" }); setState({ watching: false, demo: false, phase: "lobby" }); return; }
  if (tell) send({ type: "leave" });
  for (const id of [...calls.keys()]) removePeer(id);
  stopMedia();
  setState({ phase: "lobby", me: null });
  if (tell && s.lines.length) setTimeout(showSummary, 350);       // what the meeting came to
}

// ---------- camera and microphone ----------

async function startMedia() {
  const audio = { echoCancellation: true, noiseSuppression: true, autoGainControl: true };
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio, video: { width: 640, height: 360 } }); }
  catch {
    try { stream = await navigator.mediaDevices.getUserMedia({ audio }); }
    catch { stream = new MediaStream(); toast("No microphone: you can still type in the chat"); }
  }
  setState({ localStream: stream, micOn: stream.getAudioTracks().length > 0, camOn: stream.getVideoTracks().length > 0 });
  if (stream.getAudioTracks().length) {
    await startHearing(stream, {
      isOn: () => getState().phase === "room" && getState().micOn,
      send: sendBytes,
      bargeIn: () => { send({ type: "barge_in" }); setState((s) => ({ agent: { ...s.agent, state: "idle" } })); },
      onLevel: (talking) => {
        const me = getState().me?.id;
        if (me && !!getState().speaking[me] !== talking) setState((s) => ({ speaking: { ...s.speaking, [me]: talking } }));
      },
    });
  }
}

function stopMedia() {
  getState().localStream?.getTracks().forEach((track) => track.stop());
  stopHearing();
  setState({ localStream: null });
}

export function toggleMic() {
  const track = getState().localStream?.getAudioTracks()[0];
  if (!track) return toast("No microphone");
  track.enabled = !track.enabled;
  setState({ micOn: track.enabled });
  send({ type: "media", mic: track.enabled });
}

export function toggleCamera() {
  const track = getState().localStream?.getVideoTracks()[0];
  if (!track) return toast("No camera");
  track.enabled = !track.enabled;
  setState({ camOn: track.enabled });
  send({ type: "media", camera: track.enabled });
}

// ---------- camera calls between browsers (voices go through the server, see audio.js) ----------

const RTC = { iceServers: [{ urls: "stun:stun.l.google.com:19302" }] };
const calls = new Map();      // person id -> { connection, polite, making }

const quietTimers = {};
setVoiceListener((voice, seconds) => {
  const peer = getState().peers.find((p) => p.voice === voice);
  if (!peer) return;
  if (!getState().speaking[peer.id]) setState((s) => ({ speaking: { ...s.speaking, [peer.id]: true } }));
  clearTimeout(quietTimers[peer.id]);
  quietTimers[peer.id] = setTimeout(() => setState((s) => ({ speaking: { ...s.speaking, [peer.id]: false } })), seconds * 1000 + 200);
});

function addPeer(peer, call) {
  if (calls.has(peer.id) || getState().phase !== "room") return;
  const connection = new RTCPeerConnection(RTC);
  const entry = { connection, polite: !call, making: false };
  calls.set(peer.id, entry);
  setState((s) => ({ peers: [...s.peers.filter((p) => p.id !== peer.id), { ...peer, stream: null }] }));
  const video = getState().localStream?.getVideoTracks() || [];
  video.forEach((track) => connection.addTrack(track, getState().localStream));
  if (!video.length && call) connection.addTransceiver("video", { direction: "recvonly" });   // still see their camera
  connection.ontrack = (event) => {
    const stream = event.streams[0] || new MediaStream([event.track]);
    setState((s) => ({ peers: s.peers.map((p) => (p.id === peer.id ? { ...p, stream } : p)) }));
  };
  connection.onicecandidate = (event) => event.candidate && send({ type: "rtc", to: peer.id, data: { candidate: event.candidate } });
  connection.onnegotiationneeded = async () => {
    try { entry.making = true; await connection.setLocalDescription(); send({ type: "rtc", to: peer.id, data: { description: connection.localDescription } }); }
    catch { /* the other side will offer */ }
    finally { entry.making = false; }
  };
}

async function onSignal(from, data) {
  if (!calls.has(from)) addPeer({ id: from, name: "Guest" }, false);
  const entry = calls.get(from);
  if (!entry) return;
  const connection = entry.connection;
  try {
    if (data.description) {
      const collision = data.description.type === "offer" && (entry.making || connection.signalingState !== "stable");
      if (collision && !entry.polite) return;
      await connection.setRemoteDescription(data.description);
      if (data.description.type === "offer") { await connection.setLocalDescription(); send({ type: "rtc", to: from, data: { description: connection.localDescription } }); }
    } else if (data.candidate) await connection.addIceCandidate(data.candidate);
  } catch (problem) { console.warn("signal", problem); }
}

function removePeer(id) {
  calls.get(id)?.connection.close();
  calls.delete(id);
  setState((s) => ({ peers: s.peers.filter((p) => p.id !== id) }));
}

// ---------- the shared board and settings ----------

export const stageAction = (action, extra = {}) => send({ type: "stage", action, ...extra });

// The whiteboard listens for other people's drawing without going through React state on every stroke.
const sketchListeners = new Set();
export function onSketch(listener) { sketchListeners.add(listener); return () => sketchListeners.delete(listener); }
export const sendChat = (text) => text.trim() && send({ type: "chat", text: text.trim() });

export async function loadConfig() { return (await fetch("/api/config")).json(); }
export async function saveConfig(config) {
  const response = await fetch("/api/config", { method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify(config) });
  toast(response.ok ? "Saved" : (await response.json()).error);
}
