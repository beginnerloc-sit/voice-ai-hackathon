// A 3D model the AI built from simple shapes. It springs up from the ground while the camera swings in, then turns
// slowly until someone grabs it (drag to orbit, scroll to zoom).
import { useMemo, useRef } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import { ContactShadows, OrbitControls } from "@react-three/drei";
import * as THREE from "three";
import { motion } from "motion/react";
import { useSize } from "./common.jsx";

const still = typeof matchMedia !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches;
const back = (t) => { t = Math.min(Math.max(t, 0), 1); const c = 1.6; return 1 + (c + 1) * Math.pow(t - 1, 3) + c * Math.pow(t - 1, 2); };

function Shape({ item }) {
  const [w, h, d] = item.size.map((v) => Math.max(0.05, Math.abs(v)));
  const axis = item.axis || "y";
  let rotation = [0, 0, 0];
  if (item.shape === "torus") rotation = axis === "y" ? [Math.PI / 2, 0, 0] : axis === "x" ? [0, Math.PI / 2, 0] : [0, 0, 0];
  else if (item.shape === "cylinder" || item.shape === "cone") rotation = axis === "x" ? [0, 0, -Math.PI / 2] : axis === "z" ? [Math.PI / 2, 0, 0] : [0, 0, 0];
  return (
    <mesh position={item.position} rotation={rotation} castShadow receiveShadow>
      {item.shape === "sphere" ? <sphereGeometry args={[w / 2, 48, 32]} />
        : item.shape === "cylinder" ? <cylinderGeometry args={[w / 2, w / 2, h, 48]} />
        : item.shape === "cone" ? <coneGeometry args={[w / 2, h, 48]} />
        : item.shape === "torus" ? <torusGeometry args={[w / 2, Math.max(0.04, h / 2), 24, 72]} />
        : <boxGeometry args={[w, h, d]} />}
      <meshStandardMaterial color={item.color} roughness={0.45} metalness={0.12} />
    </mesh>
  );
}

function Scene({ model, fit }) {
  const group = useRef();
  const born = useRef(null);
  useFrame(({ clock, camera }) => {
    born.current ??= clock.elapsedTime;
    const t = still ? 1 : (clock.elapsedTime - born.current) / 1.1;
    const s = Math.max(0.001, back(t));
    group.current.scale.setScalar(s);
    if (t < 1.2) {                                          // the camera eases in from further out while it grows
      const k = 1 - Math.pow(1 - Math.min(t, 1), 3);
      camera.position.setLength(fit.distance * (1.6 - 0.6 * k));
    }
  });
  return (
    <group ref={group} position={[-fit.center.x, -fit.bottom, -fit.center.z]}>
      {model.objects.map((item, i) => <Shape key={i} item={item} />)}
    </group>
  );
}

export default function Model3D({ model }) {
  const fit = useMemo(() => {
    const box = new THREE.Box3();
    for (const item of model.objects) {
      const half = new THREE.Vector3(...item.size.map((v) => Math.abs(v) / 2));
      const center = new THREE.Vector3(...item.position);
      box.expandByPoint(center.clone().sub(half)).expandByPoint(center.clone().add(half));
    }
    const size = box.getSize(new THREE.Vector3()), center = box.getCenter(new THREE.Vector3());
    return { center, bottom: box.min.y, height: size.y, distance: Math.max(3, Math.max(size.x, size.y, size.z) * 2.8) };
  }, [model]);
  // One entry per kind of part ("Desk Leg 1"…"Desk Leg 4" is just "Desk Leg"), and only a handful.
  const legend = [...new Map(model.objects.filter((o) => o.label).map((o) => [o.label.replace(/\s*\d+$/, ""), o.color])).entries()].slice(0, 5);
  const [ref, { width }] = useSize();
  return (
    <div ref={ref} style={{ position: "absolute", inset: 0 }}>
      <div className="panel-title">{model.title}</div>
      <Canvas shadows dpr={[1, 2]} camera={{ fov: 38, position: [fit.distance * 0.7, fit.distance * 0.45 + fit.height / 2, fit.distance * 0.7] }}
              style={{ position: "absolute", inset: 0 }}>
        <hemisphereLight args={["#ffffff", "#30343c", 1.3]} />
        <directionalLight position={[5, 9, 6]} intensity={1.8} castShadow shadow-mapSize={[1024, 1024]} />
        <directionalLight position={[-6, 4, -4]} intensity={0.5} color="#9fb0ff" />
        <Scene model={model} fit={fit} />
        <ContactShadows position={[0, -0.001, 0]} opacity={0.45} scale={fit.distance * 2} blur={2.4} far={fit.distance} />
        <OrbitControls makeDefault target={[0, fit.height / 2, 0]} enablePan={false} autoRotate={!still} autoRotateSpeed={0.8}
                       minDistance={1.5} maxDistance={80} />
      </Canvas>
      {legend.length > 0 && width > 380 && (
        <motion.div className="legend3d" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.8 }}>
          {legend.map(([label, color]) => <span key={label}><i style={{ background: color }} />{label}</span>)}
        </motion.div>
      )}
    </div>
  );
}
