// Everything this page plays (the AI, recordings, other people's voices) and what it hears (this microphone).
//
// Echo: whatever comes out of these speakers is picked up again by this microphone. Chrome's echo canceller only
// removes sound it knows was played, and it reliably knows about audio that arrived over a WebRTC connection.
// So all playback is mixed into one stream, sent through a loopback WebRTC connection inside this page, and played
// from an <audio> element. The microphone (captured with echoCancellation on) then has the AI and the other people
// removed before anything is sent. If the loopback cannot be set up, playback goes straight to the speakers.

export const TAG_RECORDING = 1, TAG_AGENT = 2, TAG_VOICE_FIRST = 10;

const BARGE_FLOOR = 0.03;     // an interruption must be at least this loud…
const BARGE_CHUNKS = 3;       // …for this many 100 ms pieces in a row

let context = null;
let output = null;            // where every sound is connected: the loopback mix, or the speakers
const playhead = {};          // audio tag -> when its queued sound ends
let agentChunks = [];         // the AI's queued audio: { node, start, end, level }
const echo = { ratio: 0.3 };  // how much of the AI's voice still comes back into this microphone
let onVoice = () => {};       // (tag, seconds) -> someone's voice is playing for this long

export function audioContext() {
  if (!context) {
    context = new AudioContext({ latencyHint: "interactive" });
    output = context.destination;
    routeThroughEchoCanceller(context).catch(() => {});
  }
  if (context.state === "suspended") context.resume();
  return context;
}

async function routeThroughEchoCanceller(ctx) {
  if (!window.RTCPeerConnection) return;
  const mix = ctx.createMediaStreamDestination();
  const sender = new RTCPeerConnection(), receiver = new RTCPeerConnection();
  sender.onicecandidate = (e) => e.candidate && receiver.addIceCandidate(e.candidate).catch(() => {});
  receiver.onicecandidate = (e) => e.candidate && sender.addIceCandidate(e.candidate).catch(() => {});
  const arrived = new Promise((resolve) => { receiver.ontrack = (e) => resolve(e.streams[0] || new MediaStream([e.track])); });
  mix.stream.getTracks().forEach((track) => sender.addTrack(track, mix.stream));
  await sender.setLocalDescription(await sender.createOffer());
  await receiver.setRemoteDescription(sender.localDescription);
  await receiver.setLocalDescription(await receiver.createAnswer());
  await sender.setRemoteDescription(receiver.localDescription);
  const stream = await Promise.race([arrived, new Promise((_, reject) => setTimeout(() => reject(new Error("timeout")), 4000))]);
  const element = new Audio();
  element.autoplay = true;
  element.srcObject = stream;
  await element.play();
  output = mix;                                   // from now on, everything plays through the echo canceller
  window.__cueAudioRoute = "echo-cancelled";
}

export const audioRoute = () => window.__cueAudioRoute || "direct";

export function setVoiceListener(callback) { onVoice = callback; }

// A piece of audio from the server: [tag u8][rate u32 LE][16-bit PCM]
export function playFrame(buffer) {
  if (!context) return;
  const view = new DataView(buffer), tag = view.getUint8(0), rate = view.getUint32(1, true);
  const samples = new Int16Array(buffer.slice(5));
  if (!samples.length) return;
  const data = context.createBuffer(1, samples.length, rate), channel = data.getChannelData(0);
  for (let i = 0; i < samples.length; i++) channel[i] = samples[i] / 32768;
  const node = context.createBufferSource();
  node.buffer = data;
  node.connect(output);
  // People's voices get a little more buffer, so network jitter doesn't chop them up.
  const start = Math.max(context.currentTime + (tag >= TAG_VOICE_FIRST ? 0.12 : 0.03), playhead[tag] ?? 0);
  node.start(start);
  playhead[tag] = start + data.duration;
  if (tag === TAG_AGENT) {
    let sum = 0;
    for (let i = 0; i < channel.length; i += 4) sum += channel[i] * channel[i];
    agentChunks.push({ node, start, end: start + data.duration, level: Math.sqrt(sum / (channel.length / 4)) });
  } else if (tag >= TAG_VOICE_FIRST) {
    onVoice(tag, start + data.duration - context.currentTime);
  }
}

function agentLevelNow() {
  if (!context) return 0;
  const now = context.currentTime;
  agentChunks = agentChunks.filter((chunk) => chunk.end > now - 0.2);
  return agentChunks.find((chunk) => chunk.start <= now && now < chunk.end)?.level ?? 0;
}

export function stopAgentAudio() {
  for (const chunk of agentChunks) { try { chunk.node.stop(); } catch { /* already ended */ } }
  agentChunks = [];
  playhead[TAG_AGENT] = 0;
}

// ---------- the microphone ----------

let hearing = null;

// Sends 16 kHz PCM to the server while this person speaks (plus a short tail), and reports when they talk over
// the AI. `isOn()` says whether the mic is enabled; `send(bytes)` and `bargeIn()` go to the server.
export async function startHearing(stream, { isOn, send, bargeIn, onLevel }) {
  const ctx = audioContext();
  await ctx.audioWorklet.addModule("/worklet.js");
  const source = ctx.createMediaStreamSource(new MediaStream(stream.getAudioTracks()));
  const node = new AudioWorkletNode(ctx, "capture");
  const recent = [];
  let quietFor = 99, loudFor = 0, bargeSent = false;
  node.port.onmessage = (event) => {
    if (!isOn()) return;
    const samples = new Int16Array(event.data);
    let sum = 0;
    for (let i = 0; i < samples.length; i += 4) sum += samples[i] * samples[i];
    const level = Math.sqrt(sum / (samples.length / 4)) / 32768;
    // Talking over the AI stops it at once. Whatever echo the canceller leaves is measured while the AI talks,
    // and only speech clearly above it counts as an interruption.
    const agent = agentLevelNow();
    if (agent > 0.004) {
      if (level > Math.max(BARGE_FLOOR, agent * echo.ratio * 2.5)) {
        if (++loudFor >= BARGE_CHUNKS && !bargeSent) { bargeSent = true; stopAgentAudio(); bargeIn(); }
      } else {
        loudFor = 0;
        echo.ratio = 0.9 * echo.ratio + 0.1 * Math.min(1, level / agent);
      }
    } else { loudFor = 0; bargeSent = false; }
    const speaking = level > 0.012;
    quietFor = speaking ? 0 : quietFor + 1;
    onLevel?.(quietFor < 4);
    if (quietFor < 12) {                                  // speech plus about a second of trailing silence
      while (recent.length) send(recent.shift());
      send(event.data);
    } else { recent.push(event.data); if (recent.length > 3) recent.shift(); }
  };
  source.connect(node);
  hearing = { source, node };
}

export function stopHearing() {
  hearing?.source.disconnect();
  hearing?.node.port.close();
  hearing = null;
}
