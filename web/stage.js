// The shared board: one surface holding charts, diagrams and 3D models, with free drawing over all of it.

const PALETTE = ["#7c9cff", "#5fd0a0", "#f0b35a", "#f07a7a", "#b38cff", "#59c7e0"];
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

// Everything new on the board is drawn in, never popped in. `t` runs from 0 to 1 over the entry animation.
export const STILL = matchMedia("(prefers-reduced-motion: reduce)").matches;
const clamp = (t) => Math.min(Math.max(t, 0), 1);
const ease = (t) => 1 - Math.pow(1 - clamp(t), 3);                       // fast start, soft landing
const part = (t, start, length) => ease((t - start) / length);          // one step of a staggered entry
const overshoot = (t) => { t = clamp(t); const c = 1.6; return 1 + (c + 1) * Math.pow(t - 1, 3) + c * Math.pow(t - 1, 2); };

function fit(canvas) {
  const scale = devicePixelRatio || 1, width = canvas.clientWidth, height = canvas.clientHeight;
  if (canvas.width !== Math.round(width * scale) || canvas.height !== Math.round(height * scale)) {
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
  }
  const context = canvas.getContext("2d");
  context.setTransform(scale, 0, 0, scale, 0, 0);
  context.clearRect(0, 0, width, height);
  return { context, width, height };
}

// ---------- whiteboard ----------

function wrap(context, text, maxWidth) {
  const words = text.split(" "), lines = [];
  let line = "";
  for (const word of words) {
    const next = line ? line + " " + word : word;
    if (context.measureText(next).width > maxWidth && line) { lines.push(line); line = word; } else line = next;
  }
  if (line) lines.push(line);
  return lines.slice(0, 3);
}

function box(context, x, y, w, h, label, color, p = 1) {
  if (p <= 0) return;
  context.save();
  context.globalAlpha = clamp(p * 1.4);
  context.translate(x, y); context.scale(0.6 + 0.4 * overshoot(p), 0.6 + 0.4 * overshoot(p)); context.translate(-x, -y);
  context.fillStyle = color + "22";
  context.strokeStyle = color;
  context.lineWidth = 1.6;
  context.beginPath();
  context.roundRect(x - w / 2, y - h / 2, w, h, 10);
  context.fill();
  context.stroke();
  context.fillStyle = css("--text");
  const lines = wrap(context, label, w - 16);
  lines.forEach((line, index) => context.fillText(line, x, y + (index - (lines.length - 1) / 2) * 17));
  context.restore();
}

function arrow(context, x1, y1, x2, y2, p = 1) {
  if (p <= 0) return;
  x2 = x1 + (x2 - x1) * p; y2 = y1 + (y2 - y1) * p;                     // the line grows towards its target
  const angle = Math.atan2(y2 - y1, x2 - x1);
  context.strokeStyle = context.fillStyle = css("--muted");
  context.lineWidth = 1.4;
  context.beginPath(); context.moveTo(x1, y1); context.lineTo(x2, y2); context.stroke();
  context.beginPath();
  context.moveTo(x2, y2);
  context.lineTo(x2 - 9 * Math.cos(angle - 0.4), y2 - 9 * Math.sin(angle - 0.4));
  context.lineTo(x2 - 9 * Math.cos(angle + 0.4), y2 - 9 * Math.sin(angle + 0.4));
  context.fill();
}

// Shorten a segment so it ends at the edge of a box, not its centre.
function edge(x1, y1, x2, y2, w, h) {
  const dx = x2 - x1, dy = y2 - y1;
  const t = Math.min(Math.abs(dx) > 0.01 ? (w / 2 + 6) / Math.abs(dx) : 9, Math.abs(dy) > 0.01 ? (h / 2 + 6) / Math.abs(dy) : 9);
  return [x1 + dx * t, y1 + dy * t, x2 - dx * t, y2 - dy * t];
}

function drawDiagram(context, width, height, diagram, t = 1) {
  const nodes = diagram.nodes, count = nodes.length;
  // Boxes appear one after another; each arrow draws itself towards the box it points at as that box appears.
  const step = 0.7 / Math.max(count, 1);
  const shown = (i) => part(t, 0.12 + i * step, 0.3);
  const drawn = (i) => part(t, 0.05 + i * step, 0.28);
  context.font = "600 15px Inter, Segoe UI, sans-serif";
  context.textAlign = "left"; context.textBaseline = "top";
  context.fillStyle = css("--text");
  context.globalAlpha = part(t, 0, 0.2);
  if (diagram.title) context.fillText(diagram.title, 20, 16);
  context.globalAlpha = 1;
  context.font = "13.5px Inter, Segoe UI, sans-serif";
  context.textAlign = "center"; context.textBaseline = "middle";
  const top = 56, areaHeight = height - top - 20;
  const spots = [];
  let w, h = 58;
  if (diagram.layout === "cycle") {
    w = Math.min(150, width / 4.5);
    const radius = Math.min(width / 2 - w / 2 - 24, areaHeight / 2 - h / 2 - 8);
    nodes.forEach((_, i) => { const a = -Math.PI / 2 + (i / count) * Math.PI * 2; spots.push([width / 2 + radius * Math.cos(a), top + areaHeight / 2 + radius * Math.sin(a)]); });
    spots.forEach(([x, y], i) => { const [nx, ny] = spots[(i + 1) % count]; arrow(context, ...edge(x, y, nx, ny, w, h), drawn(i + 1 === count ? count : i + 1)); });
  } else if (diagram.layout === "tree") {
    const children = count - 1;
    w = Math.min(160, (width - 40) / Math.max(children, 1) - 14);
    spots.push([width / 2, top + areaHeight * 0.22]);
    for (let i = 0; i < children; i++) spots.push([20 + (width - 40) * ((i + 0.5) / children), top + areaHeight * 0.72]);
    for (let i = 1; i < count; i++) arrow(context, ...edge(spots[0][0], spots[0][1], spots[i][0], spots[i][1], w, h), drawn(i));
  } else {
    const perRow = count <= 5 ? count : Math.ceil(count / 2), rows = Math.ceil(count / perRow);
    w = Math.min(170, (width - 40) / perRow - 34);
    nodes.forEach((_, i) => { const row = Math.floor(i / perRow), col = i % perRow;
      spots.push([20 + (width - 40) * ((col + 0.5) / perRow), top + areaHeight * ((row + 0.5) / rows)]); });
    for (let i = 0; i < count - 1; i++) arrow(context, ...edge(spots[i][0], spots[i][1], spots[i + 1][0], spots[i + 1][1], w, h), drawn(i + 1));
  }
  nodes.forEach((label, i) => box(context, spots[i][0], spots[i][1], w, h, label, PALETTE[i % PALETTE.length], shown(i)));
}

// A stroke someone else drew is replayed at drawing speed instead of appearing whole.
const strokeProgress = (stroke) => (stroke.born && !STILL ? clamp((performance.now() - stroke.born) / stroke.duration) : 1);
export const strokeDrawing = (stroke) => strokeProgress(stroke) < 1;
export function replayStroke(stroke) {
  stroke.born = performance.now();
  stroke.duration = Math.min(1400, Math.max(250, stroke.points.length * 6));
}

function drawStroke(context, width, height, stroke) {
  const all = stroke.points, keep = Math.max(4, Math.ceil((all.length / 2) * strokeProgress(stroke)) * 2);
  const points = all.length > keep ? all.slice(0, keep) : all;
  if (points.length < 4) return;
  context.strokeStyle = stroke.color;
  context.lineWidth = stroke.width;
  context.lineCap = context.lineJoin = "round";
  context.beginPath();
  context.moveTo(points[0] * width, points[1] * height);
  for (let i = 2; i < points.length; i += 2) context.lineTo(points[i] * width, points[i + 1] * height);
  context.stroke();
}

export function renderDiagram(canvas, diagram, t = 1) {
  const { context, width, height } = fit(canvas);
  drawDiagram(context, width, height, diagram, STILL ? 1 : t);
}

export function renderBoard(canvas, stage, live) {
  const { context, width, height } = fit(canvas);
  for (const stroke of stage.strokes) drawStroke(context, width, height, stroke);
  if (live) drawStroke(context, width, height, live);
}

export function setupBoard(canvas, getColor, onStroke, redraw) {
  let live = null;
  const at = (event) => { const r = canvas.getBoundingClientRect(); return [(event.clientX - r.left) / r.width, (event.clientY - r.top) / r.height]; };
  canvas.addEventListener("pointerdown", (event) => { canvas.setPointerCapture(event.pointerId); live = { color: getColor(), width: 3, points: at(event) }; });
  canvas.addEventListener("pointermove", (event) => { if (!live) return; live.points.push(...at(event)); redraw(live); });
  const end = () => { if (!live) return; const done = live; live = null; if (done.points.length >= 4) onStroke(done); else redraw(null); };
  canvas.addEventListener("pointerup", end);
  canvas.addEventListener("pointercancel", end);
}

// ---------- charts ----------

const nice = (value) => { const p = Math.pow(10, Math.floor(Math.log10(value || 1))); const f = value / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p; };
const short = (value) => (Math.abs(value) >= 1000 ? (value / 1000).toFixed(value % 1000 ? 1 : 0) + "k" : +value.toFixed(2) + "");

export function renderChart(canvas, chart, t = 1) {
  const { context, width, height } = fit(canvas);
  if (!chart) return;
  if (STILL) t = 1;
  const text = css("--text"), muted = css("--muted"), line = css("--line");
  // Frame first (title, legend, grid), then the data grows in: bars rise one by one, a line draws left to right,
  // a pie sweeps round. Values fade in as each mark lands.
  const frame = part(t, 0, 0.3);
  context.globalAlpha = frame;
  context.font = "600 16px Inter, Segoe UI, sans-serif";
  context.fillStyle = text; context.textAlign = "left"; context.textBaseline = "top";
  context.fillText(chart.title || "", 24, 18);
  context.font = "12.5px Inter, Segoe UI, sans-serif";
  let legendX = 24;
  if (chart.series.length > 1 && chart.kind !== "pie") {
    chart.series.forEach((series, i) => {
      context.fillStyle = PALETTE[i % PALETTE.length]; context.beginPath(); context.arc(legendX + 5, 52, 4.5, 0, 7); context.fill();
      context.fillStyle = muted; context.fillText(series.name, legendX + 15, 45);
      legendX += context.measureText(series.name).width + 34;
    });
  }
  const unit = chart.unit || "";
  if (chart.kind === "pie") {
    const values = chart.series[0].values.map((v) => Math.max(0, v)), total = values.reduce((a, b) => a + b, 0) || 1;
    const cx = width * 0.38, cy = height / 2 + 14, radius = Math.min(width * 0.28, height * 0.36);
    let angle = -Math.PI / 2;
    const end = -Math.PI / 2 + Math.PI * 2 * part(t, 0.1, 0.75);
    context.globalAlpha = 1;
    values.forEach((value, i) => {
      const sweep = Math.min((value / total) * Math.PI * 2, Math.max(0, end - angle));
      context.fillStyle = PALETTE[i % PALETTE.length];
      if (sweep > 0) { context.beginPath(); context.moveTo(cx, cy); context.arc(cx, cy, radius, angle, angle + sweep); context.fill(); }
      angle += (value / total) * Math.PI * 2;
    });
    context.textBaseline = "middle";
    chart.labels.forEach((label, i) => {
      context.globalAlpha = part(t, 0.25 + (i / Math.max(chart.labels.length, 1)) * 0.6, 0.25);
      const y = cy - (chart.labels.length - 1) * 12 + i * 24, x = cx + radius + 40;
      context.fillStyle = PALETTE[i % PALETTE.length]; context.beginPath(); context.arc(x, y, 5, 0, 7); context.fill();
      context.fillStyle = text; context.fillText(`${label}  ${short(values[i])}${unit}  (${Math.round((values[i] / total) * 100)}%)`, x + 12, y);
    });
    context.globalAlpha = 1;
    return;
  }
  const left = 56, right = width - 24, top = 76, bottom = height - 44;
  const all = chart.series.flatMap((s) => s.values), top0 = Math.max(...all, 0) || 1, tick = nice(top0 / 4), max = Math.ceil((top0 * 1.08) / tick) * tick, min = Math.min(0, ...all);
  const y = (value) => bottom - ((value - min) / (max - min || 1)) * (bottom - top);
  context.textAlign = "right"; context.textBaseline = "middle";
  for (let i = 0; i <= 4; i++) {
    const value = min + ((max - min) * i) / 4;
    context.strokeStyle = line; context.lineWidth = 1;
    context.beginPath(); context.moveTo(left, y(value)); context.lineTo(right, y(value)); context.stroke();
    context.fillStyle = muted; context.fillText(short(value) + unit, left - 8, y(value));
  }
  const band = (right - left) / chart.labels.length;
  context.textAlign = "center"; context.textBaseline = "top";
  chart.labels.forEach((label, i) => { context.fillStyle = muted; context.fillText(label, left + band * (i + 0.5), bottom + 10); });
  context.globalAlpha = 1;
  const marks = chart.labels.length * chart.series.length, gap = 0.5 / Math.max(marks, 1);
  chart.series.forEach((series, s) => {
    const color = PALETTE[s % PALETTE.length];
    if (chart.kind === "line") {
      // The pen moves across the points; `reach` is how far along (in points) it has got.
      const reach = part(t, 0.2 + s * 0.08, 0.65) * (series.values.length - 1);
      context.strokeStyle = color; context.lineWidth = 2.5; context.lineJoin = context.lineCap = "round";
      context.beginPath();
      series.values.forEach((value, i) => {
        const x = left + band * (i + 0.5);
        if (i === 0) return context.moveTo(x, y(value));
        if (i - 1 > reach) return;
        const f = Math.min(1, reach - (i - 1)), px = left + band * (i - 0.5), py = y(series.values[i - 1]);
        context.lineTo(px + (x - px) * f, py + (y(value) - py) * f);
      });
      context.stroke();
      series.values.forEach((value, i) => {
        const x = left + band * (i + 0.5), landed = clamp((reach - i + 0.35) / 0.35);
        if (landed <= 0) return;
        context.fillStyle = color; context.beginPath(); context.arc(x, y(value), 4 * overshoot(landed), 0, 7); context.fill();
        if (chart.series.length === 1) { context.globalAlpha = landed; context.fillStyle = text; context.textBaseline = "bottom"; context.fillText(short(value) + unit, x, y(value) - 8); context.globalAlpha = 1; }
      });
    } else {
      const group = band * 0.64, bar = group / chart.series.length;
      series.values.forEach((value, i) => {
        const grow = part(t, 0.22 + (i * chart.series.length + s) * gap, 0.4);
        if (grow <= 0) return;
        const x = left + band * i + (band - group) / 2 + bar * s, shown = value * grow;
        context.fillStyle = color;
        context.beginPath(); context.roundRect(x + 2, y(Math.max(shown, 0)), bar - 4, Math.abs(y(shown) - y(0)), 5); context.fill();
        if (bar > 34) { context.globalAlpha = clamp(grow * 2 - 1); context.fillStyle = text; context.textBaseline = "bottom"; context.fillText(short(value) + unit, x + bar / 2, y(Math.max(shown, 0)) - 5); context.globalAlpha = 1; }
      });
    }
  });
}

// ---------- 3D ----------

let three = null;

// One live 3D view inside `container`. Returns { dispose }.
export async function createModel(container, model) {
  three ??= await import("https://cdnjs.cloudflare.com/ajax/libs/three.js/0.160.0/three.module.min.js");
  const T = three;
  const title = document.createElement("div"); title.className = "model-title"; title.textContent = model.title || "";
  const legend = document.createElement("div"); legend.className = "model-legend";
  const renderer = new T.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(devicePixelRatio || 1);
  const element = renderer.domElement;
  container.append(element, title, legend);
  const scene = new T.Scene(), camera = new T.PerspectiveCamera(40, 1, 0.1, 500);
  scene.add(new T.HemisphereLight(0xffffff, 0x30343c, 1.5));
  const sun = new T.DirectionalLight(0xffffff, 1.6); sun.position.set(5, 9, 6); scene.add(sun);
  const group = new T.Group(); scene.add(group);
  const view = { yaw: 0.7, pitch: 0.4, distance: 10, dragging: false, last: 0, centerY: 0, alive: true, x: 0, y: 0 };

  element.style.touchAction = "none";
  element.addEventListener("pointerdown", (e) => { view.dragging = true; view.x = e.clientX; view.y = e.clientY; element.setPointerCapture(e.pointerId); });
  element.addEventListener("pointermove", (e) => { if (!view.dragging) return; view.yaw -= (e.clientX - view.x) * 0.008; view.pitch = Math.max(-1.2, Math.min(1.3, view.pitch + (e.clientY - view.y) * 0.006)); view.x = e.clientX; view.y = e.clientY; view.last = performance.now(); });
  element.addEventListener("pointerup", () => { view.dragging = false; });
  element.addEventListener("wheel", (e) => { e.preventDefault(); view.distance = Math.max(2, Math.min(80, view.distance * (1 + e.deltaY * 0.001))); }, { passive: false });

  const seen = new Set();
  const bounds = new T.Box3();
  for (const item of model.objects) {
    const [w, h, d] = item.size.map((v) => Math.max(0.05, Math.abs(v)));
    const geometry = item.shape === "sphere" ? new T.SphereGeometry(w / 2, 40, 28)
      : item.shape === "cylinder" ? new T.CylinderGeometry(w / 2, w / 2, h, 40)
      : item.shape === "cone" ? new T.ConeGeometry(w / 2, h, 40)
      : item.shape === "torus" ? new T.TorusGeometry(w / 2, Math.max(0.04, h / 2), 20, 60)
      : new T.BoxGeometry(w, h, d);
    const mesh = new T.Mesh(geometry, new T.MeshStandardMaterial({ color: item.color, roughness: 0.55, metalness: 0.1 }));
    mesh.position.set(...item.position);
    const axis = item.axis || "y";
    if (item.shape === "torus") { if (axis === "y") mesh.rotation.x = Math.PI / 2; else if (axis === "x") mesh.rotation.y = Math.PI / 2; }
    else if (item.shape === "cylinder" || item.shape === "cone") { if (axis === "x") mesh.rotation.z = -Math.PI / 2; else if (axis === "z") mesh.rotation.x = Math.PI / 2; }
    group.add(mesh);
    mesh.updateMatrixWorld();
    bounds.expandByObject(mesh);
    if (item.label && !seen.has(item.label)) {
      seen.add(item.label);
      const tag = document.createElement("span"), dot = document.createElement("i");
      dot.style.background = item.color; tag.append(dot, item.label); legend.append(tag);
    }
  }
  const size = bounds.getSize(new T.Vector3()), centre = bounds.getCenter(new T.Vector3());
  group.position.set(-centre.x, 0, -centre.z);
  view.centerY = centre.y;
  view.distance = Math.max(3, Math.max(size.x, size.y, size.z) * 2.2);

  const born = performance.now();
  const frame = (now) => {
    if (!view.alive) return;
    const grown = STILL ? 1 : clamp((now - born) / 900);                // the model grows in while the camera eases closer
    group.scale.setScalar(Math.max(0.001, overshoot(grown)));
    requestAnimationFrame(frame);
    const w = container.clientWidth, h = container.clientHeight;
    if (!w || !h) return;
    if (element.width !== Math.round(w * renderer.getPixelRatio()) || element.height !== Math.round(h * renderer.getPixelRatio())) { renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix(); }
    if (!view.dragging && now - view.last > 2500) view.yaw += 0.004;        // turn slowly when nobody is steering
    const distance = view.distance * (1 + 0.5 * (1 - ease(grown))), yaw = view.yaw - 0.8 * (1 - ease(grown));
    camera.position.set(distance * Math.cos(view.pitch) * Math.sin(yaw), distance * Math.sin(view.pitch) + view.centerY, distance * Math.cos(view.pitch) * Math.cos(yaw));
    camera.lookAt(0, view.centerY, 0);
    renderer.render(scene, camera);
  };
  requestAnimationFrame(frame);
  return { dispose() { view.alive = false; renderer.dispose(); renderer.forceContextLoss(); } };
}
