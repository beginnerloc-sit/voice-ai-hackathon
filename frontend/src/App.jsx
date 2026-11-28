import { useEffect } from "react";
import { AnimatePresence, motion } from "motion/react";
import { useStore } from "./lib/store.js";
import { connect } from "./lib/connection.js";
import Lobby from "./components/Lobby.jsx";
import Room from "./components/Room.jsx";
import Settings from "./components/Settings.jsx";
import Dashboard from "./components/Dashboard.jsx";
import Demo from "./components/Demo.jsx";

const demoFile = new URLSearchParams(location.search).get("demo");

let connected = false;

export default function App() {
  const phase = useStore((s) => s.phase);
  const toast = useStore((s) => s.toast);
  const settingsOpen = useStore((s) => s.settingsOpen);
  useEffect(() => { if (!connected) { connected = true; connect(); } }, []);
  return (
    <>
      <AnimatePresence mode="wait">
        {phase === "room" ? <Room key="room" /> : phase === "summary" ? <Dashboard key="summary" /> : demoFile ? <div key="blank" /> : <Lobby key="lobby" />}
      </AnimatePresence>
      {demoFile && <Demo file={demoFile} />}
      <AnimatePresence>{settingsOpen && <Settings key="settings" />}</AnimatePresence>
      <AnimatePresence>
        {toast && (
          <motion.div key={toast.id} className="toast" role="status"
            initial={{ opacity: 0, y: 12, scale: 0.97 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 8 }}>
            {toast.text}
          </motion.div>
        )}
      </AnimatePresence>
    </>
  );
}
