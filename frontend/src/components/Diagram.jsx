// A diagram the AI drew: the boxes pop in one after another and each arrow draws itself towards the box it points at.
import { motion, useReducedMotion } from "motion/react";
import { useSize } from "./common.jsx";
import { PALETTE } from "./Chart.jsx";

function edge(x1, y1, x2, y2, w, h) {
  const dx = x2 - x1, dy = y2 - y1;
  const t = Math.min(Math.abs(dx) > 0.01 ? (w / 2 + 8) / Math.abs(dx) : 9, Math.abs(dy) > 0.01 ? (h / 2 + 8) / Math.abs(dy) : 9);
  return [x1 + dx * t, y1 + dy * t, x2 - dx * t, y2 - dy * t];
}

function layout(diagram, width, height) {
  const count = diagram.nodes.length, top = 58, area = height - top - 20;
  const spots = [], links = [];
  let w, h = 60;
  if (diagram.layout === "cycle") {
    w = Math.min(150, width / 4.5);
    const r = Math.min(width / 2 - w / 2 - 24, area / 2 - h / 2 - 8);
    for (let i = 0; i < count; i++) { const a = -Math.PI / 2 + (i / count) * Math.PI * 2; spots.push([width / 2 + r * Math.cos(a), top + area / 2 + r * Math.sin(a)]); }
    for (let i = 0; i < count; i++) links.push([i, (i + 1) % count]);
  } else if (diagram.layout === "tree") {
    const children = count - 1;
    w = Math.min(160, (width - 40) / Math.max(children, 1) - 14);
    spots.push([width / 2, top + area * 0.22]);
    for (let i = 0; i < children; i++) spots.push([20 + (width - 40) * ((i + 0.5) / children), top + area * 0.72]);
    for (let i = 1; i < count; i++) links.push([0, i]);
  } else {
    // As many boxes per row as fit at a readable width (at least ~110 px each), wrapping onto more rows if needed.
    const fits = Math.max(1, Math.floor((width - 40) / 146));
    const perRow = Math.min(count <= 5 ? count : Math.ceil(count / 2), fits), rows = Math.ceil(count / perRow);
    w = Math.min(170, (width - 40) / perRow - 36);
    h = Math.min(60, Math.max(44, area / rows - 34));
    for (let i = 0; i < count; i++) { const row = Math.floor(i / perRow), col = i % perRow; spots.push([20 + (width - 40) * ((col + 0.5) / perRow), top + area * ((row + 0.5) / rows)]); }
    for (let i = 0; i < count - 1; i++) links.push([i, i + 1]);
  }
  return { spots, links, w, h };
}

function wrap(text, max) {
  const words = text.split(" "), lines = [];
  let line = "";
  for (const word of words) { const next = line ? line + " " + word : word; if (next.length * 7.2 > max && line) { lines.push(line); line = word; } else line = next; }
  if (line) lines.push(line);
  return lines.slice(0, 3);
}

export default function Diagram({ diagram }) {
  const [ref, { width, height }] = useSize();
  const still = useReducedMotion();
  const step = 0.9 / Math.max(diagram.nodes.length, 1);
  const { spots, links, w, h } = width ? layout(diagram, width, height) : { spots: [], links: [] };
  return (
    <div ref={ref} style={{ position: "absolute", inset: 0 }}>
      <motion.div className="panel-title" initial={{ opacity: 0 }} animate={{ opacity: 1 }}>{diagram.title}</motion.div>
      {width > 0 && (
        <svg className="viz" viewBox={`0 0 ${width} ${height}`}>
          <defs>
            <marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M0,0 L10,5 L0,10 z" fill="var(--muted)" />
            </marker>
          </defs>
          {links.map(([a, b], i) => {
            const [x1, y1, x2, y2] = edge(spots[a][0], spots[a][1], spots[b][0], spots[b][1], w, h);
            return (
              <motion.path key={i} d={`M${x1},${y1} L${x2},${y2}`} stroke="var(--muted)" strokeWidth={1.6} fill="none" markerEnd="url(#arrow)"
                initial={still ? false : { pathLength: 0, opacity: 0 }} animate={{ pathLength: 1, opacity: 1 }}
                transition={{ delay: 0.15 + (b === 0 ? diagram.nodes.length : b) * step, duration: 0.45, ease: "easeOut" }} />
            );
          })}
          {diagram.nodes.map((label, i) => {
            const [x, y] = spots[i], color = PALETTE[i % PALETTE.length], lines = wrap(label, w - 18);
            return (
              <motion.g key={i} style={{ originX: `${x}px`, originY: `${y}px` }}
                initial={still ? false : { opacity: 0, scale: 0.6 }} animate={{ opacity: 1, scale: 1 }}
                transition={{ delay: 0.25 + i * step, type: "spring", stiffness: 420, damping: 22 }}>
                <rect x={x - w / 2} y={y - h / 2} width={w} height={h} rx={14} fill={color} fillOpacity={0.14} stroke={color} strokeWidth={1.6} />
                {lines.map((line, j) => (
                  <text key={j} x={x} y={y + 5 + (j - (lines.length - 1) / 2) * 17} textAnchor="middle" fontSize={13.5} fontWeight={500} fill="var(--text)">{line}</text>
                ))}
              </motion.g>
            );
          })}
        </svg>
      )}
    </div>
  );
}
