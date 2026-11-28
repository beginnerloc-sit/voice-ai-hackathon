import { renderBoard, renderChart, renderDiagram, createModel, setupBoard, replayStroke, strokeDrawing, STILL } from "/stage.js";

const $ = (id) => document.getElementById(id);
const state = {
  status: {}, me: null, joined: false, watching: false, socket: null, history: [],
  stage: { open: false, strokes: [], items: [] }, color: "",
  local: null, micOn: true, camOn: true, peers: new Map(), latency: null,
};

// ---------- connection ----------

function connect() {
  const socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  socket.binaryType = "arraybuffer";
  state.socket = socket;
  socket.onmessage = (event) => (typeof event.data === "string" ? onMessage(JSON.parse(event.data)) : onAudio(event.data));
  socket.onclose = () => { if (state.joined) leave(false); setTimeout(connect, 1500); };
}
const send = (message) => state.socket?.readyState === 1 && state.socket.send(JSON.stringify(message));

function onMessage(message) {
  switch (message.type) {
    case "status": return onStatus(message);
    case "welcome": return onWelcome(message);
    case "snapshot": return onSnapshot(message);
    case "peer_joined": return addPeer(message.peer, false);
    case "peer_left": return removePeer(message.id);
    case "rtc": return onSignal(message.from, message.data);
    case "partial": $("partial").textContent = (message.speaker ? message.speaker + ": " : "") + message.text; return scrollDown("talk");
    case "line": return addLine(message.line);
    case "scores": state.history.push(message.p); if (state.history.length > 240) state.history.shift(); return drawPulse();
    case "wake": return document.querySelector(`.line[data-id="${message.line}"]`)?.classList.add("woke");
    case "agent": return setAgent(message);
    case "agent_stop": stopAgentAudio(); return setAgent({ state: "idle" });
    case "said": return addSaid(message);
    case "chat": return addMessage(message.message, true);
    case "stage": return setStage(message.stage);
    case "stroke":
      if (message.by !== state.me?.id) replayStroke(message.stroke);       // our own stroke is already on screen
      state.stage.strokes.push(message.stroke); state.stage.open = true; return showStage();
    case "card": return addCard(message.card, true);
    case "ended": return toast("Meeting ended");
    case "error": return toast(message.message, 6000);
  }
}

function onStatus(status) {
  state.status = status;
  const ready = status.gate && status.voice;
  $("joinButton").disabled = !status.gate;
  $("replayButton").hidden = !status.saved_run;
  $("lobbyNote").textContent = status.gate_error || (!status.gate ? "Loading…" : !status.voice ? status.voice_error : status.people ? `${status.people} in the meeting` : "");
  $("count").textContent = status.people > 1 ? `${status.people} people` : "";
  if (!ready && state.joined && status.voice_error) toast(status.voice_error, 6000);
  if (state.watching && status.source === null) { state.watching = false; showLobby(); }
}

// ---------- lobby and room ----------

function showLobby() { $("room").hidden = true; $("lobby").hidden = false; }
function showRoom() { $("lobby").hidden = true; $("room").hidden = false; drawPulse(); }

$("joinForm").onsubmit = async (event) => {
  event.preventDefault();
  audioContext();
  await startMedia();
  send({ type: "join", name: $("nameInput").value.trim() });
};
$("replayButton").onclick = () => { audioContext(); state.watching = true; resetRoom(); showRoom(); send({ type: "start", source: "replay" }); };
$("leaveButton").onclick = () => (state.watching ? (send({ type: "stop" }), state.watching = false, showLobby()) : leave(true));

function resetRoom() {
  for (const id of ["lines", "messages", "noteList", "events", "tiles"]) $(id).replaceChildren();
  $("partial").textContent = "";
  state.history = [];
  addAgentTile();
}

function onWelcome(message) {
  state.me = message.you;
  state.joined = true;
  resetRoom();
  addTile(state.me.id, state.me.name, true).video.srcObject = state.local;
  refreshLocalTile();
  onSnapshot(message);
  for (const peer of message.peers) addPeer(peer, true);        // the newcomer calls everyone already here
  showRoom();
}

function onSnapshot(snapshot) {
  for (const line of snapshot.lines || []) addLine(line);
  for (const message of snapshot.chat || []) addMessage(message, false);
  $("events").replaceChildren(); $("noteList").replaceChildren();
  for (const event of (snapshot.events || []).slice(0, 6)) addCard({ kind: "event", ...event }, false);
  for (const note of snapshot.notes || []) addCard({ ...note, kind: "note", note_kind: note.kind }, false);
  if (snapshot.stage) setStage(snapshot.stage);
}

function leave(tell) {
  if (tell) send({ type: "leave" });
  state.joined = false;
  for (const id of [...state.peers.keys()]) removePeer(id);
  stopMedia();
  showLobby();
}

// ---------- tiles ----------

function addTile(id, name, mine) {
  const tile = document.createElement("div");
  tile.className = "tile" + (mine ? " me" : "");
  tile.dataset.id = id;
  // Video only: voices come through the server (see onAudio), which works on networks where browser calls fail.
  const video = Object.assign(document.createElement("video"), { autoplay: true, playsInline: true, muted: true });
  const avatar = Object.assign(document.createElement("div"), { className: "avatar", textContent: (name[0] || "?").toUpperCase() });
  const label = Object.assign(document.createElement("div"), { className: "label", textContent: mine ? `${name} (you)` : name });
  tile.append(video, avatar, label);
  $("tiles").append(tile);
  return { tile, video };
}
function addAgentTile() {
  const tile = document.createElement("div");
  tile.className = "tile agent"; tile.id = "agentTile"; tile.dataset.state = "idle";
  tile.append(Object.assign(document.createElement("div"), { className: "core" }),
              Object.assign(document.createElement("div"), { className: "label", textContent: state.status.agent_name || "Cue" }));
  $("tiles").append(tile);
}
function setAgent(message) {
  $("orb").dataset.state = message.state;
  if ($("agentTile")) $("agentTile").dataset.state = message.state;
  if (message.latency_ms) state.latency = message.latency_ms;
}

// ---------- camera, microphone, calls between browsers ----------

const RTC = { iceServers: [{ urls: "stun:stun.l.google.com:19302" }] };

async function startMedia() {
  const audio = { echoCancellation: true, noiseSuppression: true, autoGainControl: true };
  try { state.local = await navigator.mediaDevices.getUserMedia({ audio, video: { width: 640, height: 360 } }); }
  catch { try { state.local = await navigator.mediaDevices.getUserMedia({ audio }); state.camOn = false; }
          catch { state.local = new MediaStream(); state.micOn = state.camOn = false; toast("No microphone: you can still type in the chat"); } }
  state.micOn = state.local.getAudioTracks().length > 0;
  state.camOn = state.local.getVideoTracks().length > 0;
  if (state.micOn) await startHearing();
  refreshButtons();
}
function stopMedia() {
  state.local?.getTracks().forEach((track) => track.stop());
  state.hearing?.source.disconnect();
  state.local = state.hearing = null;
}
function refreshButtons() {
  $("micButton").className = "round " + (state.micOn ? "on" : "off");
  $("camButton").className = "round " + (state.camOn ? "on" : "off");
}
function refreshLocalTile() {
  document.querySelector(".tile.me")?.classList.toggle("video-on", state.camOn);
}
$("micButton").onclick = () => {
  const track = state.local?.getAudioTracks()[0];
  if (!track) return toast("No microphone");
  state.micOn = track.enabled = !track.enabled;
  refreshButtons();
};
$("camButton").onclick = () => {
  const track = state.local?.getVideoTracks()[0];
  if (!track) return toast("No camera");
  state.camOn = track.enabled = !track.enabled;
  refreshButtons(); refreshLocalTile();
};

function addPeer(peer, call) {
  if (state.peers.has(peer.id) || !state.joined) return;
  const { tile, video } = addTile(peer.id, peer.name, false);
  const connection = new RTCPeerConnection(RTC);
  const entry = { connection, tile, video, polite: !call, making: false, voice: peer.voice };
  state.peers.set(peer.id, entry);
  state.local?.getTracks().forEach((track) => connection.addTrack(track, state.local));
  connection.ontrack = (event) => {
    video.srcObject = event.streams[0];
    const refresh = () => tile.classList.toggle("video-on", event.streams[0].getVideoTracks().some((t) => !t.muted && t.readyState === "live"));
    event.track.onunmute = event.track.onmute = refresh; refresh();
  };
  connection.onicecandidate = (event) => event.candidate && send({ type: "rtc", to: peer.id, data: { candidate: event.candidate } });
  connection.onnegotiationneeded = async () => {
    try { entry.making = true; await connection.setLocalDescription(); send({ type: "rtc", to: peer.id, data: { description: connection.localDescription } }); }
    finally { entry.making = false; }
  };
}
async function onSignal(from, data) {
  if (!state.peers.has(from)) addPeer({ id: from, name: "Guest" }, false);
  const entry = state.peers.get(from), connection = entry.connection;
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
  const entry = state.peers.get(id);
  if (!entry) return;
  entry.connection.close(); entry.tile.remove(); state.peers.delete(id);
}

// ---------- what the AI hears: this microphone, only while someone is speaking ----------

async function startHearing() {
  const context = audioContext();
  await context.audioWorklet.addModule("/worklet.js");
  const source = context.createMediaStreamSource(new MediaStream(state.local.getAudioTracks()));
  const node = new AudioWorkletNode(context, "capture");
  const recent = [];
  let quietFor = 99, loudFor = 0, bargeSent = false;
  node.port.onmessage = (event) => {
    if (!state.joined || !state.micOn) return;
    const samples = new Int16Array(event.data);
    let sum = 0;
    for (let i = 0; i < samples.length; i += 4) sum += samples[i] * samples[i];
    const level = Math.sqrt(sum / (samples.length / 4)) / 32768;
    // Turn-taking: talking over the AI stops it at once. Its own voice leaking from the speakers into this mic
    // must not count, so the echo is measured while it talks and only speech clearly above it is an interruption.
    const cue = cueLevelNow();
    if (cue > 0.004) {
      if (level > Math.max(BARGE_FLOOR, cue * echo.ratio * 2.5)) {
        if (++loudFor >= BARGE_CHUNKS && !bargeSent) { bargeSent = true; stopAgentAudio(); send({ type: "barge_in" }); }
      } else {
        loudFor = 0;
        echo.ratio = 0.9 * echo.ratio + 0.1 * Math.min(1, level / cue);       // learn how loud the echo is
      }
    } else { loudFor = 0; bargeSent = false; }
    const speaking = level > 0.012;
    quietFor = speaking ? 0 : quietFor + 1;
    document.querySelector(".tile.me")?.classList.toggle("speaking", quietFor < 4);
    if (quietFor < 12) {                               // speech plus about a second of trailing silence
      while (recent.length) state.socket?.readyState === 1 && state.socket.send(recent.shift());
      if (state.socket?.readyState === 1) state.socket.send(event.data);
    } else { recent.push(event.data); if (recent.length > 3) recent.shift(); }
  };
  source.connect(node);
  state.hearing = { source, node };
}

// ---------- audio out: the AI's voice (and recordings) ----------

let audio = null;
const BARGE_FLOOR = 0.03, BARGE_CHUNKS = 3;      // an interruption: louder than this (and the echo) for 0.3 s
const echo = { ratio: 0.3 };                       // how much of the AI's voice comes back into this mic
let agentChunks = [];                              // the AI's queued audio: { node, start, end, level }
function cueLevelNow() {
  if (!audio) return 0;
  const now = audio.currentTime;
  agentChunks = agentChunks.filter((chunk) => chunk.end > now - 0.2);
  return agentChunks.find((chunk) => chunk.start <= now && now < chunk.end)?.level ?? 0;
}
function stopAgentAudio() {
  for (const chunk of agentChunks) { try { chunk.node.stop(); } catch {} }
  agentChunks = [];
  playhead[2] = 0;
}
const playhead = {};            // audio tag -> when its queued sound ends: 1 recording, 2 the AI, 10+ each person
const VOICE_FIRST = 10;
function audioContext() {
  audio ??= new AudioContext({ latencyHint: "interactive" });
  if (audio.state === "suspended") audio.resume();
  return audio;
}
function onAudio(buffer) {
  if (!audio) return;
  const view = new DataView(buffer), tag = view.getUint8(0), rate = view.getUint32(1, true);
  const samples = new Int16Array(buffer.slice(5));
  if (!samples.length) return;
  const data = audio.createBuffer(1, samples.length, rate), channel = data.getChannelData(0);
  for (let i = 0; i < samples.length; i++) channel[i] = samples[i] / 32768;
  const node = audio.createBufferSource();
  node.buffer = data; node.connect(audio.destination);
  // People's voices get a little more buffer, so network jitter doesn't chop them up.
  const start = Math.max(audio.currentTime + (tag >= VOICE_FIRST ? 0.12 : 0.03), playhead[tag] ?? 0);
  node.start(start);
  playhead[tag] = start + data.duration;
  if (tag === 2) {
    let sum = 0;
    for (let i = 0; i < channel.length; i += 4) sum += channel[i] * channel[i];
    agentChunks.push({ node, start, end: start + data.duration, level: Math.sqrt(sum / (channel.length / 4)) });
  }
  if (tag >= VOICE_FIRST) showTalking(tag, start + data.duration - audio.currentTime);
}
function showTalking(voice, seconds) {
  const entry = [...state.peers.values()].find((peer) => peer.voice === voice);
  if (!entry) return;
  entry.tile.classList.add("speaking");
  clearTimeout(entry.quietTimer);
  entry.quietTimer = setTimeout(() => entry.tile.classList.remove("speaking"), seconds * 1000 + 200);
}

// ---------- transcript, chat, notes ----------

const scrollDown = (id) => { const pane = $(id === "chat" ? "messages" : id); pane.scrollTop = pane.scrollHeight; };

function addLine(line) {
  for (const old of document.querySelectorAll(".line.recent")) old.classList.remove("recent");
  const element = document.createElement("div");
  element.className = "line recent"; element.dataset.id = line.id;
  if (line.speaker) element.append(Object.assign(document.createElement("b"), { textContent: line.speaker }));
  element.append(line.text);
  $("lines").append(element);
  $("partial").textContent = "";
  scrollDown("talk");
}
function addSaid(message) {
  const element = document.createElement("div");
  element.className = "said";
  const who = Object.assign(document.createElement("b"), { textContent: state.status.agent_name || "Cue" });
  if (state.latency) { who.append(Object.assign(document.createElement("small"), { textContent: `${(state.latency / 1000).toFixed(1)} s` })); state.latency = null; }
  element.append(who, message.text);
  $("lines").append(element);
  scrollDown("talk");
}
function addMessage(message, fresh) {
  const element = document.createElement("div");
  element.className = "message" + (message.agent ? " agent" : "");
  element.append(Object.assign(document.createElement("b"), { textContent: message.from }), message.text);
  if (message.url) { element.append(document.createElement("br"), Object.assign(document.createElement("a"), { href: message.url, target: "_blank", rel: "noopener", textContent: message.url })); }
  $("messages").append(element);
  scrollDown("chat");
  if (fresh && message.agent) showTab("chat");
}
$("chatForm").onsubmit = (event) => {
  event.preventDefault();
  const text = $("chatInput").value.trim();
  if (text) send({ type: "chat", text });
  $("chatInput").value = "";
};

const when = (iso) => new Date(iso).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" });
function addCard(card, fresh) {
  const element = document.createElement("div");
  element.className = "card" + (fresh ? " fresh" : "");
  if (card.kind === "event") {
    element.append(Object.assign(document.createElement("b"), { textContent: card.title }), Object.assign(document.createElement("span"), { textContent: when(card.start) }));
    fresh ? $("events").prepend(element) : $("events").append(element);
  } else if (card.kind === "note") {
    const tag = card.note_kind === "action" ? (card.owner ? `Task · ${card.owner}` : "Task") : "Decision";
    element.append(Object.assign(document.createElement("span"), { className: "tag", textContent: tag }), Object.assign(document.createElement("b"), { textContent: card.text }));
    $("noteList").append(element);
  } else if (card.kind === "link") return addMessage({ from: state.status.agent_name || "Cue", agent: true, text: card.title, url: card.url }, fresh);
  else return;
  if (fresh) showTab("notes");
}

function showTab(name) {
  for (const button of $("sideTabs").children) button.classList.toggle("on", button.dataset.tab === name);
  for (const id of ["talk", "chat", "notes"]) $(id).hidden = id !== name;
}
$("sideTabs").onclick = (event) => event.target.dataset.tab && showTab(event.target.dataset.tab);

// ---------- the shared board ----------

const panels = new Map();      // item id -> { element, item, model }

function setStage(stage) { state.stage = { open: false, strokes: [], items: [], ...stage }; showStage(); }

function makePanel(item) {
  const element = document.createElement("div");
  element.className = "panel " + item.kind;
  const close = document.createElement("button");
  close.className = "panel-close"; close.textContent = "\u00d7"; close.title = "Remove"; close.setAttribute("aria-label", "Remove");
  close.onclick = () => send({ type: "stage", action: "remove", id: item.id });
  const panel = { element, item, model: null, born: performance.now() };
  if (item.kind === "model") {
    const holder = document.createElement("div"); holder.className = "model";
    element.append(holder, close);
    panel.model = createModel(holder, item.data).catch(() => { toast("3D view could not load"); return null; });
  } else {
    element.append(document.createElement("canvas"), close);
  }
  $("items").append(element);
  return panel;
}

function showStage(live = null) {
  const stage = state.stage, open = !!stage.open;
  $("stage").hidden = !open;
  $("center").classList.toggle("staged", open);
  $("stageButton").classList.toggle("active", open);
  if (!open) return;
  const wanted = new Set(stage.items.map((item) => item.id));
  for (const [id, panel] of panels) {
    if (wanted.has(id)) continue;
    panel.model?.then((view) => view?.dispose());
    panel.element.remove();
    panels.delete(id);
  }
  for (const item of stage.items) if (!panels.has(item.id)) panels.set(item.id, makePanel(item));
  $("items").dataset.count = Math.min(stage.items.length, 4);
  $("stageEmpty").hidden = !!(stage.items.length || stage.strokes.length || live);
  drawStage(live);
}

// Charts and diagrams draw themselves in over ENTRY_MS after they arrive; strokes from others replay at drawing speed.
// One frame loop runs only while something is still moving.
const ENTRY_MS = { chart: 1300, diagram: 1500 };
let frameRequested = false;
function drawStage(live = null) {
  const now = performance.now();
  let moving = false;
  for (const { element, item, born } of panels.values()) {
    if (!(item.kind in ENTRY_MS)) continue;
    const t = STILL ? 1 : Math.min(1, (now - born) / ENTRY_MS[item.kind]);
    moving ||= t < 1;
    (item.kind === "chart" ? renderChart : renderDiagram)(element.querySelector("canvas"), item.data, t);
  }
  renderBoard($("board"), state.stage, live);
  moving ||= state.stage.strokes.some(strokeDrawing);
  if (moving && !frameRequested) {
    frameRequested = true;
    requestAnimationFrame(() => { frameRequested = false; if (state.stage.open) drawStage(); });
  }
}
$("stageButton").onclick = () => (state.joined ? send({ type: "stage", action: "open", open: !state.stage.open }) : (state.stage.open = !state.stage.open, showStage()));
$("closeStage").onclick = () => send({ type: "stage", action: "open", open: false });
$("clearBoard").onclick = () => send({ type: "stage", action: "clear" });
$("boardTools").onclick = (event) => {
  const button = event.target.closest("[data-color]");
  if (!button) return;
  state.color = button.dataset.color;                      // "" is the pointer: turn models, remove things, no drawing
  for (const other of $("boardTools").querySelectorAll("[data-color]")) other.classList.toggle("on", other === button);
  $("stage").classList.toggle("drawing", !!state.color);
};
setupBoard($("board"), () => state.color, (stroke) => send({ type: "stage", action: "stroke", stroke: { ...stroke, points: stroke.points.map((v) => +v.toFixed(4)) } }),
           (live) => renderBoard($("board"), state.stage, live));
new ResizeObserver(() => state.stage.open && showStage()).observe($("stage"));

// ---------- gate activity (one hairline per responsibility) ----------

function drawPulse() {
  const canvas = $("pulse"), width = canvas.clientWidth, height = canvas.clientHeight, scale = devicePixelRatio || 1;
  if (!width) return;
  if (canvas.width !== width * scale) { canvas.width = width * scale; canvas.height = height * scale; }
  const context = canvas.getContext("2d");
  context.setTransform(scale, 0, 0, scale, 0, 0);
  context.clearRect(0, 0, width, height);
  const points = state.history;
  if (points.length < 2) return;
  const step = width / 239, offset = width - (points.length - 1) * step;
  for (let series = 0; series < points[0].length; series++) {
    context.beginPath();
    points.forEach((p, index) => { const x = offset + index * step, y = height - 2 - (p[series] ?? 0) * (height - 4); index ? context.lineTo(x, y) : context.moveTo(x, y); });
    context.strokeStyle = "#7c9cff";
    context.globalAlpha = 0.25 + 0.6 * (points.at(-1)[series] ?? 0);
    context.lineWidth = 1.2;
    context.stroke();
  }
  context.globalAlpha = 1;
}
addEventListener("resize", drawPulse);

// ---------- settings ----------

function addRow(item = { kind: "", text: "", speak: true }) {
  const row = document.createElement("div");
  row.className = "row";
  const kind = Object.assign(document.createElement("input"), { value: item.kind, placeholder: "name", ariaLabel: "Name" });
  const text = Object.assign(document.createElement("input"), { value: item.text, placeholder: "Notify me when…", ariaLabel: "Responsibility" });
  const voice = document.createElement("button");
  voice.type = "button"; voice.className = "icon voice" + (item.speak ? " on" : ""); voice.title = "Speaks"; voice.ariaLabel = "Speaks";
  voice.innerHTML = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 10v4h3l5 4V6L7 10zM16 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11"/></svg>';
  voice.onclick = () => voice.classList.toggle("on");
  const remove = Object.assign(document.createElement("button"), { type: "button", className: "remove", textContent: "×", ariaLabel: "Remove" });
  remove.onclick = () => row.remove();
  row.append(kind, text, voice, remove);
  $("rows").append(row);
}
$("settingsButton").onclick = async () => {
  const config = await (await fetch("/api/config")).json();
  $("rows").replaceChildren();
  config.responsibilities.forEach(addRow);
  $("threshold").value = 0.45 - config.settings.threshold;      // right = more sensitive
  $("minimum").value = config.settings.minimum_probability;
  $("settings").showModal();
};
$("addRow").onclick = () => addRow();
$("settings").addEventListener("close", async () => {
  if ($("settings").returnValue !== "save") return;
  const responsibilities = [...document.querySelectorAll("#rows .row")].map((row) => {
    const [kind, text] = row.querySelectorAll("input");
    return { kind: kind.value.trim(), text: text.value.trim(), speak: row.querySelector(".voice").classList.contains("on") };
  });
  const response = await fetch("/api/config", { method: "PUT", headers: { "content-type": "application/json" },
    body: JSON.stringify({ responsibilities, settings: { threshold: +(0.45 - $("threshold").value).toFixed(2), minimum_probability: +$("minimum").value } }) });
  toast(response.ok ? "Saved" : (await response.json()).error);
});

// ---------- toast ----------

let toastTimer;
function toast(text, time = 3500) {
  if (!text) return;
  $("toast").textContent = text;
  $("toast").classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("toast").classList.remove("show"), time);
}

$("nameInput").value = localStorage.getItem("cue-name") || "";
$("nameInput").oninput = () => localStorage.setItem("cue-name", $("nameInput").value);
connect();
