// The shared whiteboard: Excalidraw (hand-drawn shapes, arrows, text, pen), kept in sync between everyone in the
// meeting. Each change is sent as the whole scene; scenes are merged element by element, the newer version winning,
// so two people drawing at the same time both keep their work, and deletions travel too.
import { useEffect, useRef } from "react";
import { CaptureUpdateAction, Excalidraw } from "@excalidraw/excalidraw";
import "@excalidraw/excalidraw/index.css";
import { getState } from "../lib/store.js";
import { onSketch, stageAction } from "../lib/connection.js";

const dark = () => matchMedia("(prefers-color-scheme: dark)").matches;
const signature = (elements) => elements.map((e) => e.id + ":" + e.version).join("|");

function merge(local, remote) {
  const byId = new Map(local.map((e) => [e.id, e]));
  for (const e of remote) {
    const mine = byId.get(e.id);
    if (!mine || e.version > mine.version || (e.version === mine.version && e.versionNonce < mine.versionNonce)) byId.set(e.id, e);
  }
  return [...byId.values()];
}

export default function Sketch({ readOnly }) {
  const api = useRef(null);
  const last = useRef("");                 // the scene as last sent or received, so only real edits are sent
  const timer = useRef(null);

  useEffect(() => onSketch((remote, cleared) => {
    const scene = api.current;
    if (!scene) return;
    const merged = cleared ? [] : merge(scene.getSceneElementsIncludingDeleted(), remote);
    last.current = signature(merged);
    scene.updateScene({ elements: merged, captureUpdate: CaptureUpdateAction.NEVER });
  }), []);

  const changed = () => {
    if (readOnly || !api.current) return;
    const elements = api.current.getSceneElementsIncludingDeleted();
    const now = signature(elements);
    if (now === last.current) return;
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      const latest = api.current.getSceneElementsIncludingDeleted();
      last.current = signature(latest);
      stageAction("sketch", { elements: latest });
    }, 120);
  };

  const initial = getState().stage.sketch || [];
  last.current = signature(initial);
  return (
    <div className="sketch">
      <Excalidraw
        excalidrawAPI={(instance) => { api.current = instance; }}
        // Excalidraw's dark theme inverts the canvas, so a white background shows as dark there.
        initialData={{ elements: initial, appState: { viewBackgroundColor: "#ffffff" } }}
        theme={dark() ? "dark" : "light"}
        viewModeEnabled={readOnly}
        onChange={changed}
        UIOptions={{ canvasActions: { loadScene: false, saveToActiveFile: false, changeViewBackgroundColor: false } }}
      />
    </div>
  );
}
