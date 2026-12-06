import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import * as THREE from 'three';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { MapControls } from '@react-three/drei';
import { EffectComposer, N8AO, TiltShift2, HueSaturation, SMAA } from '@react-three/postprocessing';
import { LOOKS, SCENES } from './looks.js';
import { loadData, loadOrtho, viewToCamera, createWorld } from './world.js';

const Q = new URLSearchParams(location.search);
const LOOK = LOOKS[Q.get('look')] || LOOKS.w3;
const SCENE = SCENES[Q.get('scene')] || SCENES.today;
function initialView() {
  const v = Q.get('view');
  if (v) {
    const p = v.split(',').map(Number);
    if (p.length >= 3 && p.every((n) => Number.isFinite(n))) return { longitude: p[0], latitude: p[1], zoom: p[2], pitch: p[3] || 0, bearing: p[4] || 0 };
  }
  return SCENE.view;
}
const VIEW = initialView();
const FLOOD0 = ['river', 'coast', 'none'].includes(Q.get('flood')) ? Q.get('flood') : (Q.get('view') ? 'none' : SCENE.flood);
const SAT0 = Q.get('sat') === '1';
const UI = Q.get('ui') !== '0';
const POST = Q.get('post') !== '0';
const OFF = (Q.get('off') || '').split(',');
const T_START = performance.now();

function Scene({ data, sat, flood }) {
  const scene = useThree((s) => s.scene);
  const world = useMemo(() => createWorld(data, LOOK), [data]);
  const fog = useMemo(() => new THREE.Fog(LOOK.fog.color, 1e5, 1e6), []);
  const tilt = useRef();
  const tilt2 = useRef();
  const frames = useRef(0);
  const orbit = useRef(0);

  useEffect(() => {
    scene.fog = fog;
    window.__orbit = (deg) => { orbit.current = Number(deg) || 0; };
    window.__world = world;
    return () => { scene.fog = null; };
  }, [scene, fog, world]);
  useEffect(() => { world.setSat(sat); }, [world, sat, data.tex.core, data.tex.oldtown]);
  useEffect(() => { world.setFlood(flood); }, [world, flood]);

  useFrame((state, delta) => {
    const ctr = state.controls, cam = state.camera;
    if (!ctr) return;
    if (orbit.current) {
      const a = -orbit.current * Math.PI / 180 * Math.min(delta, 0.1);
      const dx = cam.position.x - ctr.target.x, dz = cam.position.z - ctr.target.z;
      const c = Math.cos(a), s = Math.sin(a);
      cam.position.x = ctr.target.x + dx * c - dz * s;
      cam.position.z = ctr.target.z + dx * s + dz * c;
      ctr.update();
    }
    const d = cam.position.distanceTo(ctr.target);
    cam.near = d / LOOK.camera.nearDiv;
    cam.far = d * LOOK.camera.farMul;
    cam.updateProjectionMatrix();
    fog.near = LOOK.fog.near * d;
    fog.far = LOOK.fog.far * d;
    world.update(cam, ctr.target, d);
    if (tilt.current) {
      const pitch = ctr.getPolarAngle() * 180 / Math.PI;
      const f = THREE.MathUtils.smoothstep(pitch, 45, 72);
      const t = LOOK.post.tilt;
      tilt.current.blur = t.blur[0] + (t.blur[1] - t.blur[0]) * f;
      if (tilt2.current) tilt2.current.blur = tilt.current.blur;
    }
    if (frames.current < 4 && ++frames.current === 3) {
      window.__readyMs = Math.round(performance.now() - T_START);
      window.__buildMs = Math.round(world.buildMs);
      document.body.dataset.ready = '1';
    }
  });

  const p = LOOK.post;
  return (
    <>
      <primitive object={world.group} />
      {POST && (
        <EffectComposer multisampling={Q.has('msaa') ? Number(Q.get('msaa')) : p.multisampling} enableNormalPass={false}>
          {!OFF.includes('ao') && <N8AO aoRadius={p.ao.radiusPx} distanceFalloff={p.ao.falloff} intensity={p.ao.intensity} color={p.ao.color} screenSpaceRadius halfRes={p.ao.halfRes} quality={p.ao.quality} />}
          {!OFF.includes('tilt') && <TiltShift2 ref={tilt} blur={p.tilt.blur[0]} taper={p.tilt.taper} start={[0, 0.5]} end={[1, 0.5]} samples={p.tilt.samples} direction={[1, 0]} />}
          {!OFF.includes('tilt') && <TiltShift2 ref={tilt2} blur={p.tilt.blur[0]} taper={p.tilt.taper} start={[0, 0.5]} end={[1, 0.5]} samples={p.tilt.samples} direction={[0, 1]} />}
          {!OFF.includes('hue') && <HueSaturation saturation={p.saturation} />}
          {!OFF.includes('smaa') && <SMAA />}
        </EffectComposer>
      )}
    </>
  );
}

function App() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [sat, setSat] = useState(SAT0);
  const [flood, setFlood] = useState(FLOOD0);
  const [, bump] = useState(0);

  useEffect(() => { loadData(SAT0).then(setData).catch((e) => setError(String(e))); }, []);
  useEffect(() => {
    if (!data || !sat) return;
    Promise.all([loadOrtho(data, 'core'), loadOrtho(data, 'oldtown')]).then(() => bump((n) => n + 1));
  }, [data, sat]);
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 's' || e.key === 'S') setSat((v) => !v);
      if (e.key === 'f' || e.key === 'F') setFlood((v) => (v === 'none' ? 'river' : v === 'river' ? 'coast' : 'none'));
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const cam = useMemo(() => (data ? viewToCamera(VIEW, data.meta.frame, window.innerHeight) : null), [data]);

  return (
    <>
      {cam && (
        <Canvas
          flat
          shadows
          dpr={[1, 1.5]}
          gl={{ antialias: false, powerPreference: 'high-performance' }}
          camera={{ fov: LOOK.camera.fov, position: cam.pos, near: cam.d / LOOK.camera.nearDiv, far: cam.d * LOOK.camera.farMul }}
        >
          <MapControls makeDefault target={cam.T} enableDamping dampingFactor={0.08} maxPolarAngle={Math.PI * 0.47} minDistance={60} maxDistance={120000} />
          <Scene data={data} sat={sat} flood={flood} />
        </Canvas>
      )}
      {error && <div className="msg">Could not load the city data: {error}</div>}
      {UI && data && (
        <div className="controls">
          <button className={sat ? 'on' : ''} onClick={() => setSat((v) => !v)}>Satellite (S)</button>
          <button className={flood !== 'none' ? 'on' : ''} onClick={() => setFlood((v) => (v === 'none' ? 'river' : v === 'river' ? 'coast' : 'none'))}>
            Flood: {flood} (F)
          </button>
        </div>
      )}
      <div className="attribution">PNOA CC BY 4.0 scne.es</div>
    </>
  );
}

createRoot(document.getElementById('root')).render(<App />);
