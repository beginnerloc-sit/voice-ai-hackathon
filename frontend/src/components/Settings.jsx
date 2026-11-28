// What the AI listens for, and how sure it must be before it speaks up.
import { useEffect, useState } from "react";
import { motion } from "motion/react";
import { setState } from "../lib/store.js";
import { loadConfig, saveConfig } from "../lib/connection.js";
import { Icon } from "./common.jsx";

export default function Settings() {
  const [rows, setRows] = useState(null);
  const [threshold, setThreshold] = useState(0.15);
  const [minimum, setMinimum] = useState(0.6);
  useEffect(() => {
    loadConfig().then((config) => {
      setRows(config.responsibilities.map((r, i) => ({ ...r, key: i })));
      setThreshold(config.settings.threshold);
      setMinimum(config.settings.minimum_probability);
    });
  }, []);
  const close = () => setState({ settingsOpen: false });
  const update = (key, patch) => setRows((all) => all.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  async function save(event) {
    event.preventDefault();
    await saveConfig({
      responsibilities: rows.map(({ kind, text, speak }) => ({ kind: kind.trim(), text: text.trim(), speak })),
      settings: { threshold: +threshold, minimum_probability: +minimum },
    });
    close();
  }
  return (
    <motion.div className="scrim" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onMouseDown={(e) => e.target === e.currentTarget && close()}>
      <motion.form className="sheet" onSubmit={save} initial={{ opacity: 0, y: 24, scale: 0.97 }} animate={{ opacity: 1, y: 0, scale: 1 }}
                   exit={{ opacity: 0, y: 24, scale: 0.97 }} transition={{ type: "spring", stiffness: 420, damping: 34 }}>
        <h2>Listens for</h2>
        <div className="rows">
          {(rows || []).map((row) => (
            <motion.div key={row.key} className="row" layout initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }}>
              <input className="field" value={row.kind} placeholder="name" aria-label="Name" onChange={(e) => update(row.key, { kind: e.target.value })} />
              <input className="field" value={row.text} placeholder="Notify me when…" aria-label="Responsibility" onChange={(e) => update(row.key, { text: e.target.value })} />
              <button type="button" className={"icon-btn voice-toggle" + (row.speak ? " on" : "")} title={row.speak ? "Speaks" : "Works silently"}
                      aria-label="Speaks" onClick={() => update(row.key, { speak: !row.speak })}><Icon name="speaker" size={17} /></button>
              <button type="button" className="icon-btn" aria-label="Remove" onClick={() => setRows((all) => all.filter((r) => r.key !== row.key))}><Icon name="close" size={15} /></button>
            </motion.div>
          ))}
        </div>
        <button type="button" className="btn ghost" onClick={() => setRows((all) => [...all, { kind: "", text: "", speak: true, key: Date.now() }])}>Add</button>
        <label className="slider"><span>Sensitivity</span>
          <input type="range" min="0.05" max="0.4" step="0.01" value={0.45 - threshold} onChange={(e) => setThreshold(+(0.45 - e.target.value).toFixed(2))} />
        </label>
        <label className="slider"><span>Confidence</span>
          <input type="range" min="0.3" max="0.9" step="0.01" value={minimum} onChange={(e) => setMinimum(+e.target.value)} />
        </label>
        <div className="actions">
          <button type="button" className="btn ghost" onClick={close}>Cancel</button>
          <button className="btn primary" disabled={!rows}>Save</button>
        </div>
      </motion.form>
    </motion.div>
  );
}
