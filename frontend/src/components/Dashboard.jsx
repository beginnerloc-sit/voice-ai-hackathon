// What the meeting came to, shown when it ends: the numbers, who spoke, what was decided, who owes what, the
// important moments in order, what went on the board, and the full transcript.
import { useEffect, useMemo, useState } from "react";
import { motion, useReducedMotion } from "motion/react";
import { useStore } from "../lib/store.js";
import { closeSummary } from "../lib/connection.js";
import Chart from "./Chart.jsx";
import Diagram from "./Diagram.jsx";
import { MomentList, clock } from "./Side.jsx";

const rise = (i) => ({ initial: { opacity: 0, y: 14 }, animate: { opacity: 1, y: 0 }, transition: { delay: 0.12 + i * 0.07, duration: 0.45, ease: [0.2, 0.8, 0.2, 1] } });

function CountUp({ to }) {
  const still = useReducedMotion();
  const [value, setValue] = useState(still ? to : 0);
  useEffect(() => {
    if (still) return;
    let frame, start;
    const tick = (now) => {
      start ??= now;
      const t = Math.min(1, (now - start) / 900);
      setValue(Math.round(to * (1 - Math.pow(1 - t, 3))));
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [to, still]);
  return value;
}

function Stat({ label, children, i }) {
  return <motion.div className="stat" {...rise(i)}><span>{label}</span><b>{children}</b></motion.div>;
}

export default function Dashboard() {
  const summary = useStore((s) => s.summary);
  const demo = useStore((s) => s.demo);
  const [showTranscript, setShowTranscript] = useState(false);
  const transcript = useMemo(() => {
    if (!summary) return [];
    const out = [];
    let next = 0;
    for (const line of summary.lines) {
      while (next < summary.said.length && summary.said[next].after < line.id) out.push({ agent: true, text: summary.said[next++].text });
      out.push({ speaker: line.speaker, text: line.text });
    }
    while (next < summary.said.length) out.push({ agent: true, text: summary.said[next++].text });
    return out;
  }, [summary]);
  if (!summary) return null;
  const date = new Date(summary.started).toLocaleString([], { weekday: "long", day: "numeric", month: "long", hour: "numeric", minute: "2-digit" });
  const visuals = summary.board.filter((item) => item.kind === "chart" || item.kind === "diagram").slice(-2);
  const name = summary.agent_name || "Cue";
  return (
    <motion.div className="dash" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.4 }}>
      <motion.header className="dash-head" {...rise(0)}>
        <div><span className="eyebrow-plain">Meeting summary</span><h1>{date}</h1></div>
        {!demo && <button className="btn primary" onClick={closeSummary}>Done</button>}
      </motion.header>

      <div className="stats">
        <Stat i={1} label="Duration">{clock(summary.duration_seconds)}</Stat>
        <Stat i={2} label="People"><CountUp to={summary.people.length} /></Stat>
        <Stat i={3} label="Decisions"><CountUp to={summary.decisions.length} /></Stat>
        <Stat i={4} label="Tasks"><CountUp to={summary.actions.length} /></Stat>
        <Stat i={5} label={`${name} stepped in`}><CountUp to={summary.stepped_in} /></Stat>
      </div>

      <div className="dash-grid">
        <motion.section className="dash-card" {...rise(6)}>
          <h2>Decisions</h2>
          {!summary.decisions.length && <p className="empty">None recorded.</p>}
          {summary.decisions.map((note) => <div key={note.id} className="dash-item"><i style={{ background: "var(--good)" }} />{note.text}</div>)}
          <h2 style={{ marginTop: 18 }}>Tasks</h2>
          {!summary.actions.length && <p className="empty">None recorded.</p>}
          {summary.actions.map((note) => (
            <div key={note.id} className="dash-item"><i style={{ background: "var(--warn)" }} /><div>{note.text}{note.owner && <span className="owner">{note.owner}</span>}</div></div>
          ))}
        </motion.section>

        <motion.section className="dash-card" {...rise(7)}>
          <h2>Important moments</h2>
          <MomentList moments={summary.moments} empty="Nothing stood out." />
        </motion.section>

        <motion.section className="dash-card" {...rise(8)}>
          <h2>Who spoke</h2>
          {summary.people.map((person, i) => (
            <div key={person.name} className="talk">
              <div className="talk-row"><span>{person.name}</span><span className="muted">{Math.round(person.share * 100)}%</span></div>
              <div className="talk-track"><motion.div className="talk-bar" initial={{ width: 0 }} animate={{ width: `${Math.max(2, person.share * 100)}%` }}
                transition={{ delay: 0.8 + i * 0.1, duration: 0.8, ease: [0.2, 0.8, 0.2, 1] }} /></div>
            </div>
          ))}
          {visuals.length > 0 && <h2 style={{ marginTop: 18 }}>On the board</h2>}
          {visuals.map((item) => (
            <div key={item.id} className="dash-visual">{item.kind === "chart" ? <Chart chart={item.data} /> : <Diagram diagram={item.data} />}</div>
          ))}
        </motion.section>
      </div>

      <motion.section className="dash-card" {...rise(9)}>
        <button className="dash-toggle" onClick={() => setShowTranscript((open) => !open)}>
          <h2 style={{ margin: 0 }}>Full transcript</h2><span className="muted">{showTranscript ? "Hide" : `Show ${transcript.length} lines`}</span>
        </button>
        {showTranscript && (
          <div className="dash-transcript">
            {transcript.map((entry, i) => (
              <p key={i} className={entry.agent ? "agent" : ""}><b>{entry.agent ? name : entry.speaker || "Someone"}</b>{entry.text}</p>
            ))}
          </div>
        )}
      </motion.section>
    </motion.div>
  );
}
