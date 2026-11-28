import { useState } from "react";
import { motion } from "motion/react";
import { useStore } from "../lib/store.js";
import { join, showSummary, watchLastMeeting } from "../lib/connection.js";
import { Orb } from "./common.jsx";


export default function Lobby() {
  const status = useStore((s) => s.status);
  const [name, setName] = useState(() => localStorage.getItem("cue-name") || "");
  const [joining, setJoining] = useState(false);
  const note = status.gate_error || (!status.gate ? "Getting the listener ready…" : !status.voice ? status.voice_error
             : status.people ? `${status.people} ${status.people === 1 ? "person" : "people"} in the meeting` : "The room is empty");

  async function submit(event) {
    event.preventDefault();
    if (!name.trim()) return;
    setJoining(true);
    try { await join(name.trim()); } finally { setJoining(false); }
  }

  return (
    <motion.div className="lobby" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0, scale: 0.98 }} transition={{ duration: 0.35 }}>
      <motion.form className="lobby-card" onSubmit={submit}
        initial={{ opacity: 0, y: 18, scale: 0.97 }} animate={{ opacity: 1, y: 0, scale: 1 }} transition={{ duration: 0.5, ease: [0.2, 0.8, 0.2, 1] }}>
        <div className="hero-orb"><Orb size={56} state={status.gate ? "idle" : "thinking"} /></div>
        <h1>{status.agent_name || "Cue"}</h1>
        <p className="muted">A colleague that listens to the meeting and steps in only when it can help.</p>
        <input className="field" value={name} onChange={(e) => setName(e.target.value)} placeholder="Your name" maxLength={24}
               autoComplete="name" aria-label="Your name" required />
        <button className="btn primary" disabled={!status.gate || joining}>{joining ? "Joining…" : "Join the meeting"}</button>
        {status.saved_run && <button type="button" className="btn ghost" onClick={watchLastMeeting}>Watch the last meeting</button>}
        {status.has_summary && <button type="button" className="btn ghost" style={{ marginTop: -8 }} onClick={showSummary}>See the last meeting's summary</button>}
        <p className="lobby-note muted">{note}</p>
      </motion.form>
    </motion.div>
  );
}
