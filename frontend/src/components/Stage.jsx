import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { setState, useStore } from "../lib/store.js";
import { stageAction } from "../lib/connection.js";
import { Icon, spring } from "./common.jsx";
import Chart from "./Chart.jsx";
import Diagram from "./Diagram.jsx";

const Model3D = lazy(() => import("./Model3D.jsx"));      // three.js loads only when a 3D model is shown
const Sketch = lazy(() => import("./Sketch.jsx"));        // so does Excalidraw, when the whiteboard opens
const VIEWS = [["board", "Board"], ["whiteboard", "Whiteboard"]];

export default function Stage() {
  const stage = useStore((s) => s.stage);
  const view = useStore((s) => s.boardView);
  const watching = useStore((s) => s.watching);
  const items = stage.items.slice(-4);
  // Something new from the AI while you're on the whiteboard: a dot on "Board" rather than pulling you away.
  const [seen, setSeen] = useState(stage.items.length);
  const fresh = view !== "board" && stage.items.length > seen;
  const count = useRef(stage.items.length);
  useEffect(() => { if (view === "board") setSeen(stage.items.length); count.current = stage.items.length; }, [view, stage.items.length]);

  const close = () => (watching ? setState((s) => ({ stage: { ...s.stage, open: false } })) : stageAction("open", { open: false }));
  return (
    <motion.section layout className="stage" transition={spring}
      initial={{ opacity: 0, y: 16, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 16, scale: 0.98 }}>
      <div className="stage-bar">
        <nav className="segmented" aria-label="Board view">
          {VIEWS.map(([id, label]) => (
            <button key={id} className={"seg" + (view === id ? " on" : "")} onClick={() => setState({ boardView: id })}>
              {view === id && <motion.span layoutId="seg-bg" className="seg-bg" transition={{ type: "spring", stiffness: 500, damping: 38 }} />}
              {label}
              {id === "board" && fresh && <motion.span className="seg-dot" initial={{ scale: 0 }} animate={{ scale: 1 }} />}
            </button>
          ))}
        </nav>
        {!watching && (stage.items.length > 0 || stage.sketch?.length > 0) && (
          <button className="btn ghost" style={{ height: 30 }} onClick={() => stageAction("clear")} title="Clear the board and the whiteboard">Clear all</button>
        )}
        <div className="grow" />
        <button className="icon-btn" onClick={close} aria-label="Close the board" title="Close"><Icon name="close" size={16} /></button>
      </div>
      <div className="stage-body">
        <AnimatePresence mode="wait" initial={false}>
          {view === "board" ? (
            <motion.div key="board" style={{ position: "absolute", inset: 0 }} initial={{ opacity: 0, x: -16 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -16 }} transition={{ duration: 0.22 }}>
              <motion.div layout className={"items n" + items.length}>
                <AnimatePresence mode="popLayout">
                  {items.map((item) => (
                    <motion.div key={item.id} layout className="panel" transition={spring}
                      initial={{ opacity: 0, scale: 0.94 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.94 }}>
                      {item.kind === "chart" && <Chart chart={item.data} />}
                      {item.kind === "diagram" && <Diagram diagram={item.data} />}
                      {item.kind === "model" && <Suspense fallback={<div className="stage-empty">Building the 3D view…</div>}><Model3D model={item.data} /></Suspense>}
                      {!watching && (
                        <button className="icon-btn panel-close" aria-label="Remove" title="Remove" onClick={() => stageAction("remove", { id: item.id })}>
                          <Icon name="close" size={15} />
                        </button>
                      )}
                    </motion.div>
                  ))}
                </AnimatePresence>
              </motion.div>
              <AnimatePresence>
                {!items.length && (
                  <motion.div className="stage-empty" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
                    <div style={{ textAlign: "center" }}>
                      Ask for a chart, a diagram or a 3D model.<br />
                      <button className="btn ghost" style={{ pointerEvents: "auto", marginTop: 8 }} onClick={() => setState({ boardView: "whiteboard" })}>Or open the whiteboard</button>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </motion.div>
          ) : (
            <motion.div key="whiteboard" style={{ position: "absolute", inset: 0 }} initial={{ opacity: 0, x: 16 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: 16 }} transition={{ duration: 0.22 }}>
              <Suspense fallback={<div className="stage-empty">Opening the whiteboard…</div>}><Sketch readOnly={watching} /></Suspense>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </motion.section>
  );
}
