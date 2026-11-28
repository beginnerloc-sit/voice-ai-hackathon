// A chart the AI put on the board, drawn in: the frame first, then bars rise one by one, a line draws itself from
// left to right, or a pie sweeps round. Values fade in as each mark lands.
import { clamp, overshoot, step, useProgress, useSize } from "./common.jsx";

export const PALETTE = ["#6b8afd", "#a1a1aa", "#3ecf8e", "#f5a524", "#ef5d5d", "#9d7cf2"];
const nice = (v) => { const p = Math.pow(10, Math.floor(Math.log10(v || 1))); const f = v / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p; };
const short = (v) => (Math.abs(v) >= 1e6 ? +(v / 1e6).toFixed(1) + "M" : Math.abs(v) >= 1000 ? +(v / 1000).toFixed(1) + "k" : +(+v).toFixed(2) + "");

export default function Chart({ chart }) {
  const [ref, { width, height }] = useSize();
  const t = useProgress(1400);
  return (
    <div ref={ref} style={{ position: "absolute", inset: 0 }}>
      <div className="panel-title" style={{ opacity: step(t, 0, 0.25) }}>{chart.title}</div>
      {width > 0 && (
        <svg className="viz" viewBox={`0 0 ${width} ${height}`}>
          {chart.kind === "pie" ? <Pie chart={chart} t={t} width={width} height={height} /> : <Axes chart={chart} t={t} width={width} height={height} />}
        </svg>
      )}
    </div>
  );
}

function Legend({ chart, t }) {
  if (chart.series.length < 2) return null;
  let x = 22;
  return chart.series.map((series, i) => {
    const at = x;
    x += series.name.length * 7 + 34;
    return (
      <g key={i} opacity={step(t, 0.05, 0.3)}>
        <circle cx={at + 5} cy={52} r={4.5} fill={PALETTE[i % PALETTE.length]} />
        <text x={at + 15} y={56} fontSize={12.5} fill="var(--muted)">{series.name}</text>
      </g>
    );
  });
}

function Axes({ chart, t, width, height }) {
  const unit = chart.unit || "";
  const left = 58, right = width - 24, top = chart.series.length > 1 ? 78 : 64, bottom = height - 40;
  const all = chart.series.flatMap((s) => s.values);
  const peak = Math.max(...all, 0) || 1, tick = nice(peak / 4), max = Math.ceil((peak * 1.08) / tick) * tick, min = Math.min(0, ...all);
  const y = (v) => bottom - ((v - min) / (max - min || 1)) * (bottom - top);
  const band = (right - left) / chart.labels.length;
  const frame = step(t, 0, 0.3);
  const marks = chart.labels.length * chart.series.length, gap = 0.45 / Math.max(marks, 1);
  return (
    <>
      <Legend chart={chart} t={t} />
      <g opacity={frame}>
        {Array.from({ length: Math.round((max - min) / tick) + 1 }, (_, i) => {       // round steps: 0, 250k, 500k…
          const v = min + tick * i;
          return (
            <g key={i}>
              <line x1={left} x2={right} y1={y(v)} y2={y(v)} stroke="var(--line-strong)" strokeDasharray={i ? "3 5" : undefined} />
              <text x={left - 10} y={y(v) + 4} textAnchor="end" fontSize={12} fill="var(--faint)">{short(v) + unit}</text>
            </g>
          );
        })}
        {chart.labels.map((label, i) => <text key={i} x={left + band * (i + 0.5)} y={bottom + 22} textAnchor="middle" fontSize={12.5} fill="var(--muted)">{label}</text>)}
      </g>
      {chart.series.map((series, s) => {
        const color = PALETTE[s % PALETTE.length];
        if (chart.kind === "line") {
          const reach = step(t, 0.2 + s * 0.08, 0.65) * (series.values.length - 1);
          const points = series.values.map((v, i) => [left + band * (i + 0.5), y(v)]);
          let d = "";
          points.forEach(([px, py], i) => {
            if (i === 0) { d = `M${px},${py}`; return; }
            if (i - 1 > reach) return;
            const f = Math.min(1, reach - (i - 1)), [qx, qy] = points[i - 1];
            d += ` L${qx + (px - qx) * f},${qy + (py - qy) * f}`;
          });
          const area = reach >= series.values.length - 1 - 1e-6 && chart.series.length === 1;
          return (
            <g key={s}>
              {area && <path d={`${d} L${points.at(-1)[0]},${bottom} L${points[0][0]},${bottom} Z`} fill={color} opacity={0.08} />}
              <path d={d} fill="none" stroke={color} strokeWidth={2.8} strokeLinecap="round" strokeLinejoin="round" />
              {points.map(([px, py], i) => {
                const landed = clamp((reach - i + 0.35) / 0.35);
                if (landed <= 0) return null;
                return (
                  <g key={i}>
                    <circle cx={px} cy={py} r={4.5 * overshoot(landed)} fill="var(--surface-solid)" stroke={color} strokeWidth={2.4} />
                    {chart.series.length === 1 && <text x={px} y={py - 12} textAnchor="middle" fontSize={12.5} fontWeight={600} fill="var(--text)" opacity={landed}>{short(series.values[i]) + unit}</text>}
                  </g>
                );
              })}
            </g>
          );
        }
        const group = band * 0.62, bar = group / chart.series.length;
        return (
          <g key={s}>
            {series.values.map((value, i) => {
              const grow = step(t, 0.22 + (i * chart.series.length + s) * gap, 0.42);
              if (grow <= 0) return null;
              const shown = value * overshoot(grow), x = left + band * i + (band - group) / 2 + bar * s;
              const top0 = y(Math.max(shown, 0)), h = Math.abs(y(shown) - y(0));
              return (
                <g key={i}>
                  <rect x={x + 3} y={top0} width={Math.max(0, bar - 6)} height={h} rx={Math.min(7, bar / 4)} fill={color} />
                  {bar > 30 && <text x={x + bar / 2} y={top0 - 8} textAnchor="middle" fontSize={12.5} fontWeight={600} fill="var(--text)" opacity={clamp(grow * 2 - 1)}>{short(value) + unit}</text>}
                </g>
              );
            })}
          </g>
        );
      })}
    </>
  );
}

function arc(cx, cy, r, a0, a1) {
  const large = a1 - a0 > Math.PI ? 1 : 0;
  return `M${cx},${cy} L${cx + r * Math.cos(a0)},${cy + r * Math.sin(a0)} A${r},${r} 0 ${large} 1 ${cx + r * Math.cos(a1)},${cy + r * Math.sin(a1)} Z`;
}

function Pie({ chart, t, width, height }) {
  const values = chart.series[0].values.map((v) => Math.max(0, v)), total = values.reduce((a, b) => a + b, 0) || 1;
  const cx = width * 0.36, cy = height / 2 + 16, r = Math.min(width * 0.26, height * 0.34);
  const end = -Math.PI / 2 + Math.PI * 2 * step(t, 0.1, 0.75);
  let angle = -Math.PI / 2;
  return (
    <>
      {values.map((value, i) => {
        const full = (value / total) * Math.PI * 2, a0 = angle, a1 = Math.min(a0 + full, end);
        angle += full;
        if (a1 <= a0) return null;
        return <path key={i} d={arc(cx, cy, r, a0, a1)} fill={PALETTE[i % PALETTE.length]} stroke="var(--surface-solid)" strokeWidth={2} />;
      })}
      <circle cx={cx} cy={cy} r={r * 0.55} fill="var(--surface-solid)" />
      {chart.labels.map((label, i) => {
        const ly = cy - (chart.labels.length - 1) * 13 + i * 26, lx = cx + r + 44;
        return (
          <g key={i} opacity={step(t, 0.25 + (i / Math.max(chart.labels.length, 1)) * 0.6, 0.25)}>
            <circle cx={lx} cy={ly} r={5} fill={PALETTE[i % PALETTE.length]} />
            <text x={lx + 13} y={ly + 4} fontSize={13} fill="var(--text)">{label} <tspan fill="var(--muted)">{short(values[i]) + (chart.unit || "")} · {Math.round((values[i] / total) * 100)}%</tspan></text>
          </g>
        );
      })}
    </>
  );
}
