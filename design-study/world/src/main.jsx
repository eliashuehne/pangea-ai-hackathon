import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import * as THREE from 'three';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { MapControls } from '@react-three/drei';
import { EffectComposer, N8AO, TiltShift2, HueSaturation, SMAA } from '@react-three/postprocessing';
import { LOOKS, SCENES, SOURCES } from './looks.js';
import { loadData, loadOrtho, viewToCamera, cameraToView, createWorld, SHARP_PHOTOS } from './world.js';

// Shown at the foot of the page while aerial imagery is visible. Wording from the licence conditions
// of IGN Spain (scne.es) for a derived work: product, flight year, licence, producers.
const ATTRIBUTION = 'Obra derivada de PNOA 2024 CC-BY 4.0 scne.es';
const easeInOut = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

const Q = new URLSearchParams(location.search);
const BASE_LOOK = LOOKS[Q.get('look')] || LOOKS.w3;
// ?roofs=photo|height tries the other source of the roof colours without editing looks.js.
const LOOK = ['photo', 'height'].includes(Q.get('roofs')) ? { ...BASE_LOOK, buildings: { ...BASE_LOOK.buildings, roofFrom: Q.get('roofs') } } : BASE_LOOK;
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
const AO_FIXED = !!Q.get('ao');
const T_START = performance.now();

function Scene({ data, sat, flood }) {
  const scene = useThree((s) => s.scene);
  const world = useMemo(() => createWorld(data, LOOK, Q.get('tiles') === '0' ? {} : SOURCES), [data]);
  const fog = useMemo(() => new THREE.Fog(LOOK.fog.color, 1e5, 1e6), []);
  const tilt = useRef();
  const tilt2 = useRef();
  const aoPass = useRef();
  const frames = useRef(0);
  const orbit = useRef(0);
  const flight = useRef(null); // { from, to, t, duration_s, linear }
  const get = useThree((s) => s.get);

  useEffect(() => {
    scene.fog = fog;
    window.__orbit = (deg) => { orbit.current = Number(deg) || 0; };
    window.__world = world;
    // Camera in the same terms as the deck.gl twin: {longitude, latitude, zoom, pitch, bearing}.
    const place = (v) => {
      const s = get();
      const c = viewToCamera(v, data.meta.frame, s.size.height);
      s.camera.position.set(c.pos[0], c.pos[1], c.pos[2]);
      s.controls.target.set(c.T[0], c.T[1], c.T[2]);
      s.controls.update();
    };
    const view = {
      get: () => { const s = get(); return cameraToView(s.camera.position, s.controls.target, data.meta.frame, s.size.height); },
      set: (v) => { flight.current = null; place({ ...view.get(), ...v }); },
      /** Animated move on the requestAnimationFrame clock. */
      flyTo: (v, { duration_s = 3 } = {}) => {
        const from = view.get();
        const to = { ...from, ...v };
        to.bearing = from.bearing + ((((to.bearing - from.bearing) % 360) + 540) % 360) - 180; // the short way round
        flight.current = { from, to, t: 0, duration_s: Math.max(0.001, duration_s) };
      },
      place
    };
    // What the camera draws right now: triangles of the world and trees in view (for performance checks).
    const stats = () => {
      const s = get();
      const fr = new THREE.Frustum().setFromProjectionMatrix(new THREE.Matrix4().multiplyMatrices(s.camera.projectionMatrix, s.camera.matrixWorldInverse));
      let triangles = 0, treesDrawn = 0, treeCells = 0;
      world.group.traverse((o) => {
        if (!o.isMesh || !o.visible) return;
        const g = o.geometry;
        const n = (g.index ? g.index.count : g.attributes.position.count) / 3;
        if (o.isInstancedMesh) {
          if (!o.boundingSphere) o.computeBoundingSphere();
          if (o.frustumCulled && !fr.intersectsSphere(o.boundingSphere)) return;
          triangles += n * o.count; treesDrawn += o.count; treeCells++;
        } else triangles += n;
      });
      return { triangles: Math.round(triangles), treesDrawn, treeCells, treesTotal: world.trees.total };
    };
    window.twin = Object.assign(window.twin || {}, { view, world, stats });
    return () => { scene.fog = null; };
  }, [scene, fog, world, data, get]);
  useEffect(() => { world.setSat(sat); }, [world, sat, data.tex.city, data.tex.core, data.tex.oldtown]);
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
    const fl = flight.current;
    if (fl) {
      fl.t = Math.min(1, fl.t + delta / fl.duration_s);
      const k = easeInOut(fl.t);
      const v = {};
      for (const key of ['longitude', 'latitude', 'zoom', 'pitch', 'bearing']) v[key] = fl.from[key] + (fl.to[key] - fl.from[key]) * k;
      window.twin.view.place(v);
      if (fl.t >= 1) flight.current = null;
    }
    const d = cam.position.distanceTo(ctr.target);
    cam.near = d / LOOK.camera.nearDiv;
    cam.far = d * LOOK.camera.farMul;
    cam.updateProjectionMatrix();
    fog.near = LOOK.fog.near * d;
    fog.far = LOOK.fog.far * d;
    world.update(cam, ctr.target, d, state.size.height, Math.min(delta, 0.1));
    // For recorders: "loading" while aerial tiles of the current view are on their way.
    const tilesState = world.tiles && world.tiles.pending > 0 ? 'loading' : 'ready';
    if (document.body.dataset.tiles !== tilesState) document.body.dataset.tiles = tilesState;
    // Ambient occlusion follows the camera distance (looks.js, post.ao).
    const ao = aoPass.current;
    if (ao && ao.configuration && !AO_FIXED) {
      const A = LOOK.post.ao;
      const k = THREE.MathUtils.smoothstep(d, A.near.distance, A.far.distance);
      const intensity = A.near.intensity + (A.far.intensity - A.near.intensity) * k;
      const radius = A.near.radiusPx + (A.far.radiusPx - A.near.radiusPx) * k;
      if (Math.abs(ao.configuration.intensity - intensity) > 0.01) ao.configuration.intensity = intensity;
      if (Math.abs(ao.configuration.aoRadius - radius) > 0.05) ao.configuration.aoRadius = radius;
    }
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

  // ?ao=intensity,radiusPx,halfRes(0|1),quality fixes the ambient occlusion at these values, for tuning.
  const p = useMemo(() => {
    const A = LOOK.post.ao;
    const ao = { ...A, intensity: A.far.intensity, radiusPx: A.far.radiusPx };
    const o = (Q.get('ao') || '').split(',');
    if (AO_FIXED) {
      if (o[0]) ao.intensity = Number(o[0]);
      if (o[1]) ao.radiusPx = Number(o[1]);
      if (o[2]) ao.halfRes = o[2] === '1';
      if (o[3]) ao.quality = o[3];
    }
    return { ...LOOK.post, ao };
  }, []);
  return (
    <>
      <primitive object={world.group} />
      {POST && (
        <EffectComposer multisampling={Q.has('msaa') ? Number(Q.get('msaa')) : p.multisampling} enableNormalPass={false}>
          {!OFF.includes('ao') && <N8AO ref={aoPass} aoRadius={p.ao.radiusPx} distanceFalloff={p.ao.falloff} intensity={p.ao.intensity} color={p.ao.color} screenSpaceRadius halfRes={p.ao.halfRes} quality={p.ao.quality} />}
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

  useEffect(() => { loadData(SAT0, LOOK.buildings.roofFrom === 'photo').then(setData).catch((e) => setError(String(e))); }, []);
  useEffect(() => {
    if (!data || !sat) return;
    Promise.all(SHARP_PHOTOS.map((n) => loadOrtho(data, n))).then(() => bump((n) => n + 1));
  }, [data, sat]);
  useEffect(() => {
    // State in the same spirit as the deck.gl twin: twin.set({ sat: true, flood: 'river' }).
    window.twin = Object.assign(window.twin || {}, {
      set: (p = {}) => {
        if (p.sat != null) setSat(!!p.sat);
        if (p.flood != null) setFlood(['river', 'coast'].includes(p.flood) ? p.flood : 'none');
      }
    });
  }, []);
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
          shadows="percentage"
          dpr={[1, 1.5]}
          gl={{ antialias: false, powerPreference: 'high-performance' }}
          camera={{ fov: LOOK.camera.fov, position: cam.pos, near: cam.d / LOOK.camera.nearDiv, far: cam.d * LOOK.camera.farMul }}
        >
          <MapControls makeDefault target={cam.T} enableDamping dampingFactor={0.08} zoomToCursor zoomSpeed={0.9} rotateSpeed={0.6} maxPolarAngle={Math.PI * 0.47} minDistance={60} maxDistance={120000} />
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
      <div className="attribution">{ATTRIBUTION}</div>
    </>
  );
}

createRoot(document.getElementById('root')).render(<App />);
