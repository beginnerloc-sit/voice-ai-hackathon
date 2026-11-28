import { useEffect, useRef, useState } from "react";
import { motion, useReducedMotion } from "motion/react";

const paths = {
  mic: <><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></>,
  micOff: <><path d="M9 9v2a3 3 0 0 0 5.1 2.1M15 10V6a3 3 0 0 0-5.7-1.3M5 11a7 7 0 0 0 11.5 5.4M19 11a7 7 0 0 1-.6 2.8M12 18v3M3 3l18 18" /></>,
  cam: <><rect x="3" y="6" width="13" height="12" rx="2" /><path d="M16 10l5-3v10l-5-3z" /></>,
  camOff: <><path d="M16 16H5a2 2 0 0 1-2-2V8M8 6h6a2 2 0 0 1 2 2v3l5-3v10M3 3l18 18" /></>,
  board: <><rect x="3" y="4" width="18" height="13" rx="2" /><path d="M8 21h8M12 17v4M7 13l3-3 3 2 4-4" /></>,
  leave: <path d="M3 14c5-5 13-5 18 0l-2.5 2.5-3-1.5v-2.5a9 9 0 0 0-7 0V15l-3 1.5z" />,
  settings: <><path d="M4 7h10M18 7h2M4 17h2M10 17h10" /><circle cx="16" cy="7" r="2" /><circle cx="8" cy="17" r="2" /></>,
  close: <path d="M6 6l12 12M18 6L6 18" />,
  pointer: <path d="M5 3l14 8-6 2-2 6z" />,
  speaker: <path d="M4 10v4h3l5 4V6L7 10zM16 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11" />,
  send: <path d="M4 12l16-8-6 16-2-7z" />,
};

export function Icon({ name, size = 20, ...rest }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="1.8"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...rest}>{paths[name]}</svg>
  );
}

// The AI as a living orb: calm when idle, breathing while it thinks, rippling while it speaks.
export function Orb({ state = "idle", size = 56 }) {
  const still = useReducedMotion();
  const thinking = state === "thinking", speaking = state === "speaking";
  return (
    <div className="orb" style={{ width: size, height: size, "--size": size + "px" }}>
      {speaking && !still && [0, 1].map((i) => (
        <motion.span key={i} className="ring" initial={{ scale: 0.8, opacity: 0.8 }} animate={{ scale: 1.9, opacity: 0 }}
                     transition={{ duration: 1.4, repeat: Infinity, delay: i * 0.7, ease: "easeOut" }} />
      ))}
      <motion.span className="core swirl-host"
        animate={still ? {} : thinking ? { scale: [1, 1.12, 1], filter: ["hue-rotate(0deg)", "hue-rotate(40deg)", "hue-rotate(0deg)"] }
                                       : speaking ? { scale: [1, 1.08, 0.98, 1.05, 1] } : { scale: [1, 1.03, 1] }}
        transition={{ duration: thinking ? 1.1 : speaking ? 0.9 : 3.2, repeat: Infinity, ease: "easeInOut" }}>
        <span className="swirl" style={{ background: "inherit", animationDuration: thinking ? "2.5s" : speaking ? "4s" : "9s" }} />
      </motion.span>
    </div>
  );
}

// 0 → 1 over `ms` after mounting: drives draw-in animations of charts and diagrams.
export function useProgress(ms) {
  const still = useReducedMotion();
  const [t, setT] = useState(still ? 1 : 0);
  useEffect(() => {
    if (still) return;
    let frame, start;
    const tick = (now) => {
      start ??= now;
      const value = Math.min(1, (now - start) / ms);
      setT(value);
      if (value < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [ms, still]);
  return t;
}

export const clamp = (t) => Math.min(Math.max(t, 0), 1);
export const ease = (t) => 1 - Math.pow(1 - clamp(t), 3);
export const step = (t, start, length) => ease((t - start) / length);
export const overshoot = (t) => { t = clamp(t); const c = 1.6; return 1 + (c + 1) * Math.pow(t - 1, 3) + c * Math.pow(t - 1, 2); };

// The size of an element, kept up to date.
export function useSize() {
  const ref = useRef(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => setSize({ width: entry.contentRect.width, height: entry.contentRect.height }));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return [ref, size];
}

export const spring = { type: "spring", stiffness: 380, damping: 32 };
export const enter = { initial: { opacity: 0, y: 8 }, animate: { opacity: 1, y: 0 }, transition: { duration: 0.32, ease: [0.2, 0.8, 0.2, 1] } };
