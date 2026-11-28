import { useEffect, useRef } from "react";
import { AnimatePresence, LayoutGroup, motion } from "motion/react";
import { setState, useStore } from "../lib/store.js";
import { leave, pulse, stageAction, toggleCamera, toggleMic } from "../lib/connection.js";
import { Icon, Orb, spring } from "./common.jsx";
import Stage from "./Stage.jsx";
import Side from "./Side.jsx";

export default function Room() {
  const stageOpen = useStore((s) => s.stage.open);
  return (
    <motion.div className="room" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.35 }}>
      <Topbar />
      <div className="main">
        <LayoutGroup>
          <motion.div className="center" layout>
            <AnimatePresence>{stageOpen && <Stage key="stage" />}</AnimatePresence>
            <Tiles strip={stageOpen} />
          </motion.div>
        </LayoutGroup>
        <Side />
      </div>
      <Controls />
    </motion.div>
  );
}

function Topbar() {
  const agent = useStore((s) => s.agent.state);
  const people = useStore((s) => s.status.people);
  const watching = useStore((s) => s.watching && !s.demo);
  const name = useStore((s) => s.status.agent_name || "Cue");
  return (
    <header className="topbar">
      <div className="brand"><Orb size={22} state={agent} /><span className="name">{name}</span></div>
      {watching ? <span className="pill">Replay</span> : <span className="pill live"><span className="dot-live" />Live</span>}
      <div className="spacer" />
      <Pulse />
      {people > 1 && <span className="pill">{people} people</span>}
      <button className="icon-btn" aria-label="Settings" title="What it listens for" onClick={() => setState({ settingsOpen: true })}>
        <Icon name="settings" size={18} />
      </button>
    </header>
  );
}

// One hairline per responsibility: how strongly the gate feels each one right now.
function Pulse() {
  const ref = useRef(null);
  useEffect(() => {
    let frame;
    const draw = () => {
      frame = requestAnimationFrame(draw);
      const canvas = ref.current, points = pulse.history;
      if (!canvas) return;
      const width = canvas.clientWidth, height = canvas.clientHeight, scale = devicePixelRatio || 1;
      if (canvas.width !== width * scale) { canvas.width = width * scale; canvas.height = height * scale; }
      const ctx = canvas.getContext("2d");
      ctx.setTransform(scale, 0, 0, scale, 0, 0);
      ctx.clearRect(0, 0, width, height);
      if (points.length < 2) return;
      const step = width / 239, offset = width - (points.length - 1) * step;
      const accent = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim();
      for (let series = 0; series < points[0].length; series++) {
        ctx.beginPath();
        points.forEach((p, i) => { const x = offset + i * step, y = height - 2 - (p[series] ?? 0) * (height - 4); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
        ctx.strokeStyle = accent;
        ctx.globalAlpha = 0.2 + 0.7 * (points.at(-1)[series] ?? 0);
        ctx.lineWidth = 1.2;
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
    };
    draw();
    return () => cancelAnimationFrame(frame);
  }, []);
  return <canvas ref={ref} className="pulse" title="What the listener is noticing" />;
}

function Tiles({ strip }) {
  const me = useStore((s) => s.me);
  const peers = useStore((s) => s.peers);
  const speaking = useStore((s) => s.speaking);
  const local = useStore((s) => s.localStream);
  const camOn = useStore((s) => s.camOn);
  const micOn = useStore((s) => s.micOn);
  const cast = useStore((s) => s.cast), castSpeaking = useStore((s) => s.castSpeaking);
  return (
    <motion.div layout className={"tiles" + (strip ? " strip" : "")} transition={spring}>
      <AgentTile small={strip} />
      {me && <Tile key={me.id} name={`${me.name} (you)`} stream={local} video={camOn} talking={speaking[me.id]} mutedMic={!micOn} mirror />}
      {!me && cast.map((name) => <Tile key={"cast-" + name} name={name} talking={castSpeaking === name} />)}
      <AnimatePresence>
        {peers.map((peer) => (
          <Tile key={peer.id} name={peer.name} stream={peer.stream} video={peer.camera !== false}
                talking={peer.mic !== false && speaking[peer.id]} mutedMic={peer.mic === false} />
        ))}
      </AnimatePresence>
    </motion.div>
  );
}

function Tile({ name, stream, video, talking, mutedMic, mirror }) {
  const ref = useRef(null);
  useEffect(() => { if (ref.current && ref.current.srcObject !== stream) ref.current.srcObject = stream || null; }, [stream]);
  const hasVideo = video && stream?.getVideoTracks().some((t) => t.readyState === "live");
  return (
    <motion.div layout className={"tile" + (talking ? " talking" : "")} transition={spring}
      initial={{ opacity: 0, scale: 0.94 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.94 }}>
      <div className="avatar">{(name[0] || "?").toUpperCase()}</div>
      <video ref={ref} autoPlay playsInline muted style={{ opacity: hasVideo ? 1 : 0, transform: mirror ? "scaleX(-1)" : undefined, transition: "opacity .3s" }} />
      <div className="label">{name}</div>
      <AnimatePresence>
        {mutedMic && (
          <motion.div className="muted-badge" title="Muted" aria-label="Muted"
            initial={{ scale: 0.6, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ scale: 0.6, opacity: 0 }}>
            <Icon name="micOff" size={15} />
          </motion.div>
        )}
      </AnimatePresence>
    </motion.div>
  );
}

function AgentTile({ small }) {
  const agent = useStore((s) => s.agent);
  const said = useStore((s) => s.said.at(-1));
  const name = useStore((s) => s.status.agent_name || "Cue");
  const fresh = said && Date.now() - said.at < 9000 && agent.state !== "idle";
  return (
    <motion.div layout className="tile agent" transition={spring}>
      <div style={{ marginTop: small ? -18 : 0 }}><Orb size={small ? 40 : 72} state={agent.state} /></div>
      <AnimatePresence>
        {(fresh || agent.lead_in) && agent.state === "speaking" && (
          <motion.div key={said?.at ?? agent.lead_in} className="caption" initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
            {fresh ? said.text : agent.lead_in}
          </motion.div>
        )}
      </AnimatePresence>
      <div className="label">{name}{agent.state !== "idle" && <span className="faint" style={{ color: "#c9cffb" }}>· {agent.state}</span>}</div>
    </motion.div>
  );
}

function Controls() {
  const micOn = useStore((s) => s.micOn), camOn = useStore((s) => s.camOn);
  const stageOpen = useStore((s) => s.stage.open), watching = useStore((s) => s.watching);
  const toggleStage = () => (watching ? setState((s) => ({ stage: { ...s.stage, open: !s.stage.open } })) : stageAction("open", { open: !stageOpen }));
  const button = { whileTap: { scale: 0.92 }, whileHover: { y: -2 } };
  return (
    <footer className="controls">
      {!watching && <motion.button {...button} className={"round" + (micOn ? "" : " off")} onClick={toggleMic} aria-label="Microphone" title="Microphone"><Icon name={micOn ? "mic" : "micOff"} /></motion.button>}
      {!watching && <motion.button {...button} className={"round" + (camOn ? "" : " off")} onClick={toggleCamera} aria-label="Camera" title="Camera"><Icon name={camOn ? "cam" : "camOff"} /></motion.button>}
      <motion.button {...button} className={"round" + (stageOpen ? " active" : "")} onClick={toggleStage} aria-label="Board" title="Board"><Icon name="board" /></motion.button>
      <motion.button {...button} className="round leave" onClick={() => leave(true)} aria-label="Leave" title="Leave"><Icon name="leave" /></motion.button>
    </footer>
  );
}
