import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { setState, useStore } from "../lib/store.js";
import { sendChat } from "../lib/connection.js";
import { Icon, enter } from "./common.jsx";

const TABS = [["talk", "Transcript"], ["moments", "Moments"], ["notes", "Notes"], ["chat", "Chat"]];

export default function Side() {
  const tab = useStore((s) => s.tab);
  const chatCount = useStore((s) => s.chat.length), notesCount = useStore((s) => s.notes.length + s.events.length);
  const momentCount = useStore((s) => s.moments.length);
  const counts = useMemo(() => ({ chat: chatCount, notes: notesCount, moments: momentCount }), [chatCount, notesCount, momentCount]);
  const [seen, setSeen] = useState(counts);
  useEffect(() => { if (tab !== "talk") setSeen((old) => ({ ...old, [tab]: counts[tab] })); }, [tab, counts.chat, counts.notes, counts.moments]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <aside className="side">
      <nav className="tabs">
        {TABS.map(([id, label]) => (
          <button key={id} className={"tab" + (tab === id ? " on" : "")} onClick={() => setState({ tab: id })}>
            {tab === id && <motion.span layoutId="tab-bg" className="bg" transition={{ type: "spring", stiffness: 500, damping: 38 }} />}
            {label}
            {id !== "talk" && tab !== id && counts[id] > (seen[id] ?? 0) && <motion.span className="dot" initial={{ scale: 0 }} animate={{ scale: 1 }} />}
          </button>
        ))}
      </nav>
      <AnimatePresence mode="wait">
        <motion.div key={tab} style={{ display: "contents" }} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.15 }}>
          {tab === "talk" ? <Transcript /> : tab === "chat" ? <Chat /> : tab === "moments" ? <Moments /> : <Notes />}
        </motion.div>
      </AnimatePresence>
    </aside>
  );
}

function useStickToBottom(dep) {
  const ref = useRef(null);
  useLayoutEffect(() => { const el = ref.current; if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" }); }, [dep]);
  return ref;
}

function Transcript() {
  const lines = useStore((s) => s.lines), said = useStore((s) => s.said), woke = useStore((s) => s.woke);
  const partial = useStore((s) => s.partial), name = useStore((s) => s.status.agent_name || "Cue");
  // The agent's words sit right after the line it was answering.
  const items = useMemo(() => {
    const out = [];
    let next = 0;
    for (const line of lines) {
      while (next < said.length && said[next].after < line.id) out.push({ said: said[next++] });
      out.push({ line });
    }
    while (next < said.length) out.push({ said: said[next++] });
    return out;
  }, [lines, said]);
  const ref = useStickToBottom(items.length + (partial ? 1 : 0));
  const lastLine = lines.at(-1)?.id;
  return (
    <div className="pane" ref={ref}>
      {!items.length && !partial && <p className="empty">What people say appears here. {name} reads along and speaks up only when it can help.</p>}
      {items.map((item) =>
        item.line ? (
          <motion.div key={"l" + item.line.id} {...enter} className={"line" + (item.line.id === lastLine ? " recent" : "")}>
            {item.line.speaker && <b>{item.line.speaker}</b>}
            {woke[item.line.id] && <motion.span className="woke" initial={{ scale: 0 }} animate={{ scale: 1 }} title={`${name} noticed: ${woke[item.line.id]}`} />}
            {item.line.text}
          </motion.div>
        ) : (
          <motion.div key={"s" + item.said.at} {...enter} className="said">
            <b>{name}{item.said.latency ? <small>{(item.said.latency / 1000).toFixed(1)} s</small> : null}</b>
            {item.said.text}
          </motion.div>
        ),
      )}
      {partial && <div className="partial">{partial.speaker ? partial.speaker + ": " : ""}{partial.text}</div>}
    </div>
  );
}

function Chat() {
  const chat = useStore((s) => s.chat);
  const [text, setText] = useState("");
  const ref = useStickToBottom(chat.length);
  return (
    <>
      <div className="pane" ref={ref}>
        {!chat.length && <p className="empty">Type to the room. The AI reads the chat too.</p>}
        {chat.map((m, i) => (
          <motion.div key={m.id || i} {...enter} className={"message" + (m.agent ? " agent" : "")}>
            <b>{m.from}</b>{m.text}
            {m.url && <><br /><a href={m.url} target="_blank" rel="noopener noreferrer">{m.url}</a></>}
          </motion.div>
        ))}
      </div>
      <form className="chat-form" onSubmit={(e) => { e.preventDefault(); sendChat(text); setText(""); }}>
        <div style={{ position: "relative" }}>
          <input className="field" value={text} onChange={(e) => setText(e.target.value)} placeholder="Message" aria-label="Message" autoComplete="off" />
          <button className="icon-btn" style={{ position: "absolute", right: 4, top: 4 }} aria-label="Send"><Icon name="send" size={17} /></button>
        </div>
      </form>
    </>
  );
}

const when = (iso) => new Date(iso).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

function Notes() {
  const notes = useStore((s) => s.notes), events = useStore((s) => s.events);
  return (
    <div className="pane">
      <div className="section-title">Notes</div>
      {!notes.length && <p className="empty">Decisions and tasks land here.</p>}
      <AnimatePresence initial={false}>
        {notes.map((n, i) => (
          <motion.div key={n.id || n.text + i} layout {...enter} className={"card" + (n.fresh ? " fresh" : "")}>
            <span className="tag">{n.kind === "action" ? (n.owner ? `Task · ${n.owner}` : "Task") : "Decision"}</span>
            <b>{n.text}</b>
          </motion.div>
        ))}
      </AnimatePresence>
      <div className="section-title">Calendar</div>
      {!events.length && <p className="empty">Nothing coming up.</p>}
      <AnimatePresence initial={false}>
        {events.map((e) => (
          <motion.div key={e.id || e.start + e.title} layout {...enter} className={"card" + (e.fresh ? " fresh" : "")}>
            <b>{e.title}</b><span>{when(e.start)}</span>
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}

export const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
const MOMENT_COLOURS = { decision: "var(--good)", action: "var(--warn)", recall: "#9d7cf2", event: "var(--accent)" };

// The important moments of the meeting as they happen: the AI stepping in, decisions, tasks, visuals, bookings.
export function MomentList({ moments, empty }) {
  return (
    <div className="moments">
      {!moments.length && <p className="empty">{empty}</p>}
      <AnimatePresence initial={false}>
        {moments.map((m) => (
          <motion.div key={m.id} layout {...enter} className="moment">
            <span className="moment-time">{clock(m.at)}</span>
            <span className="moment-dot" style={{ background: MOMENT_COLOURS[m.kind] || "var(--muted)" }} />
            <div><b>{m.title}</b>{m.text && <p>{m.text}</p>}</div>
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}

function Moments() {
  const moments = useStore((s) => s.moments);
  const ref = useStickToBottom(moments.length);
  return <div className="pane" ref={ref}><MomentList moments={moments} empty="Key moments appear here as the meeting goes: answers, decisions, tasks, charts and bookings." /></div>;
}
