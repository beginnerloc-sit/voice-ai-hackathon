// The demo video's director. Opened as /?demo=showcase.wav it shows a title card, plays that recording into the
// meeting, names each feature on screen as it happens, moves to the dashboard at the end, and closes on a card
// listing what was shown. tools/record_demo.py films this page.
import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { setState, useStore } from "../lib/store.js";
import { showSummary, startDemo } from "../lib/connection.js";
import { Orb } from "./common.jsx";

const FEATURES = ["Live transcript", "Steps in to speak", "Memory recall", "Note-taking", "Important moments", "Post-meeting dashboard"];
const CAPTIONS = {
  lookup: ["Steps in to speak", "Nobody asked it. It knew the answer, so it asked for the floor."],
  chart: ["Puts it on the board", "Ask for a visual and it draws one while it explains."],
  recall: ["Memory recall", "It remembers what earlier meetings decided."],
  decision: ["Note-taking", "It confirms a decision before writing it down."],
  event: ["Books the meeting", "It finds a time everyone has free."],
};

export default function Demo({ file }) {
  const ready = useStore((s) => s.status.gate && s.status.voice);
  const phase = useStore((s) => s.phase);
  const moments = useStore((s) => s.moments);
  const lineCount = useStore((s) => s.lines.length);
  const agentState = useStore((s) => s.agent.state);
  const [scene, setScene] = useState("intro");            // intro -> live -> summary -> outro
  const [caption, setCaption] = useState(null);
  const timers = useRef([]);
  const later = (ms, action) => timers.current.push(setTimeout(action, ms));
  const say = (title, detail, ms = 5200) => { const id = Date.now(); setCaption({ id, title, detail }); later(ms, () => setCaption((c) => (c?.id === id ? null : c))); };

  useEffect(() => () => timers.current.forEach(clearTimeout), []);

  // Title card, then the meeting starts.
  useEffect(() => {
    if (!ready || scene !== "intro") return;
    const timer = setTimeout(() => { startDemo(file); setScene("live"); }, 4800);
    return () => clearTimeout(timer);
  }, [ready, scene, file]);

  useEffect(() => { if (scene === "live" && lineCount === 1) say("Live transcript", "Every word, as it is said, with who said it."); }, [lineCount, scene]); // eslint-disable-line react-hooks/exhaustive-deps

  // Each important moment names its feature; a decision also shows the notes and then the moments list.
  const seen = useRef(0);
  useEffect(() => {
    if (scene !== "live" || moments.length <= seen.current) return;
    const moment = moments[moments.length - 1];
    seen.current = moments.length;
    const words = CAPTIONS[moment.kind];
    if (words) say(...words);
    if (moment.kind === "decision") {
      later(5600, () => { setState({ tab: "moments" }); say("Important moments", "The meeting's key moments, collected as they happen."); });
      later(11200, () => setState({ tab: "talk" }));
    } else if (moment.kind === "event") later(4500, () => setState({ tab: "talk" }));
  }, [moments, scene]); // eslint-disable-line react-hooks/exhaustive-deps

  // After the wrap-up has been spoken, go to the dashboard.
  const wrapped = moments.some((m) => m.kind === "wrapup");
  useEffect(() => {
    if (scene !== "live" || !wrapped || agentState !== "idle") return;
    const timer = setTimeout(() => showSummary(), 1400);
    return () => clearTimeout(timer);
  }, [wrapped, agentState, scene]);

  useEffect(() => {
    if (phase !== "summary" || scene === "summary" || scene === "outro") return;
    setScene("summary");
    setCaption(null);
    later(900, () => say("Post-meeting dashboard", "Decisions, tasks, key moments and who spoke, ready when the meeting ends.", 7500));
    later(10500, () => setScene("outro"));
    later(16500, () => { window.__demoDone = true; });
  }, [phase, scene]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <>
      <AnimatePresence>
        {caption && scene !== "intro" && scene !== "outro" && (
          <motion.div key={caption.id} className={"demo-caption" + (scene === "summary" ? " low" : "")} initial={{ opacity: 0, y: 18, scale: 0.96 }} animate={{ opacity: 1, y: 0, scale: 1 }}
                      exit={{ opacity: 0, y: 10 }} transition={{ type: "spring", stiffness: 380, damping: 30 }}>
            <b>{caption.title}</b><span>{caption.detail}</span>
          </motion.div>
        )}
      </AnimatePresence>
      <AnimatePresence>
        {scene === "intro" && (
          <motion.div key="intro" className="demo-card" exit={{ opacity: 0 }} transition={{ duration: 0.6 }}>
            <motion.div initial={{ scale: 0.6, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} transition={{ duration: 0.8, ease: [0.2, 0.8, 0.2, 1] }}><Orb size={96} state="speaking" /></motion.div>
            <motion.h1 initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.5, duration: 0.6 }}>Cue</motion.h1>
            <motion.p initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 1.1, duration: 0.6 }}>The colleague that knows when to speak.</motion.p>
            <motion.small initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 2.2, duration: 0.8 }}>It listens to the whole meeting. Nobody has to call it.</motion.small>
          </motion.div>
        )}
        {scene === "outro" && (
          <motion.div key="outro" className="demo-card" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.6 }}>
            <Orb size={64} state="idle" />
            <h1 style={{ fontSize: 44 }}>Cue</h1>
            <div className="demo-features">
              {FEATURES.map((feature, i) => (
                <motion.span key={feature} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.5 + i * 0.28 }}>
                  <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>
                  {feature}
                </motion.span>
              ))}
            </div>
            <motion.p initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 2.6 }}>In the room when you need it. Quiet when you don't.</motion.p>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  );
}
