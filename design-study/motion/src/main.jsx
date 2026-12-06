// Trial of the playback camera on the model city of the world study (design-study/world).
// This page reads that study and does not change it. Everything specific to that scene is here:
// the conversion of coordinates, near and far plane, fog, shadows, the flood and the caption.
// PlaybackCamera.jsx and playback.js know nothing of it.

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import * as THREE from 'three';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { EffectComposer, N8AO, TiltShift2, HueSaturation, SMAA } from '@react-three/postprocessing';
import { LOOKS } from '../../world/src/looks.js';
import { loadData, createWorld } from '../../world/src/world.js';
import { PlaybackCamera } from './PlaybackCamera.jsx';
import { MovesLayer } from './MovesLayer.jsx';
import { createMoves } from './moves.js';
import { createWorldBuildings } from './worldBuildings.js';
import playbackFile from '../../../twin/motion/playback.json';
import movesFile from '../../../twin/motion/moves.json';
import tour from '../../../twin/tour/tour.json';
import numbersFile from '../../../data/numbers.json';

const Q = new URLSearchParams(location.search);
const LOOK = LOOKS.w3;
const DIR = playbackFile.scores[(Q.get('dir') || 'B2').toUpperCase()] ? (Q.get('dir') || 'B2').toUpperCase() : 'B2';
const POST = Q.get('post') !== '0';
const LENS = Q.get('lens') !== '0';
const CAPTION = Q.get('caption') !== '0';
const MOVES = Q.get('moves') !== '0';
const SHADOWS = Q.get('shadows') !== '0';
const DEPTH_PER_RUN = Q.get('depth') !== 'frame'; // near and far plane held still inside a run
// The world study puts the near plane at a sixtieth of the camera distance. From that far away the depth
// buffer cannot tell roofs apart that lie a few centimetres above each other (overlapping footprints in the
// data), and whole roofs swap in single frames while the distance changes. In the views of a score nothing
// is closer to the camera than about 0.6 of the distance to the target, so the near plane can sit at 0.3.
const NEAR_SHARE = Q.has('near') ? Number(Q.get('near')) : 0.3;
const SNAPSHOT_LEAD_S = 0.25; // how long before a dissolve the outgoing picture is copied each frame

const smooth = (t) => t * t * (3 - 2 * t);
const clamp01 = (v) => Math.max(0, Math.min(1, v));
const INT = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 });
const TWO = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const NUMBERS = new Map((Array.isArray(numbersFile) ? numbersFile : numbersFile.numbers || []).map((n) => [n.id, n]));
const SCENES = new Map((tour.scenes || []).map((s) => [s.id, s]));

/** Caption text of the flight (twin/tour/tour.json) with the numbers of the registry; the first number takes the share. */
function captionHtml(c) {
  if (!c) return '';
  const scene = SCENES.get(c.scene);
  const text = scene && (c.step != null ? ((scene.steps || [])[c.step] || {}).caption : scene.caption);
  if (!text) return '';
  let first = true;
  return String(text).replace(/\{\{\s*([^}]+?)\s*\}\}/g, (m, key) => {
    const n = NUMBERS.get(key);
    if (!n || n.value == null || n.verified === false) return '<b>receipt missing</b>';
    const v = n.value * (first ? c.number_share : 1);
    first = false;
    return `<b>${Number.isInteger(n.value) ? INT.format(Math.round(v)) : TWO.format(v)}</b>`;
  });
}

function Stage({ data }) {
  const scene = useThree((s) => s.scene);
  const world = useMemo(() => createWorld(data, LOOK), [data]);
  const fog = useMemo(() => new THREE.Fog(LOOK.fog.color, 1e5, 1e6), []);
  const control = useRef();
  const tilt = useRef();
  const tilt2 = useRef();
  const frames = useRef(0);
  const live = useRef({ armed: false, veil: 0, have: false, push: 0 });
  const target = useMemo(() => new THREE.Vector3(), []);
  const origin = data.meta.frame.origin;
  // The one thing the playback camera needs from the scene: x east, y up, z south, metres from the origin of the city data.
  const toScene = useMemo(() => (lon, lat, h) => [(lon - origin.lon) * origin.m_per_deg_lon, h, -(lat - origin.lat) * origin.m_per_deg_lat], [origin]);
  // The flood planes of the world study: found by their material, because the study does not hand them out.
  const floods = useMemo(() => world.group.children.filter((m) => m.isMesh && m.material && m.material.isMeshStandardMaterial && m.material.transparent && m.material.depthWrite === false && m.material.roughness === 0.55), [world]);
  const captionBox = useMemo(() => document.getElementById('caption'), []);
  const captionText = useMemo(() => document.getElementById('caption-text'), []);
  const overlay = useMemo(() => document.getElementById('dissolve'), []);
  const shown = useRef('');
  // The world study sizes and places its shadow by the camera distance and the target, and snaps it to the
  // shadow texels. While the camera pushes in slowly, that snap flips to and fro in single frames and the
  // shadows of the whole city jump. A take therefore holds the shadow still inside a run: one distance and
  // one target per run. Only a run in which the distance changes a lot gets its shadow in a few coarse steps.
  const shadowOf = useMemo(() => {
    const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
    return playbackFile.scores[DIR].runs.map((run) => {
      const rows = run.samples.map((r) => ({ p: toScene(...r.position), q: toScene(...r.target) }));
      const ds = rows.map((r) => dist(r.p, r.q));
      const max = Math.max(...ds);
      const mean = rows.reduce((acc, r) => [acc[0] + r.q[0] / rows.length, acc[1] + r.q[1] / rows.length, acc[2] + r.q[2] / rows.length], [0, 0, 0]);
      return { fixed: max / Math.min(...ds) < 1.3, distance: max, near: Math.min(...ds), target: new THREE.Vector3(...mean) };
    });
  }, [toScene]);
  const shadowTarget = useMemo(() => new THREE.Vector3(), []);
  // the moves of the score, if it has any, and the adapter that changes the buildings of this scene
  const layerValues = useRef({});
  const moves = useMemo(() => (MOVES ? createMoves(movesFile, DIR) : null), []);
  const buildings = useMemo(() => (moves ? createWorldBuildings(world, data, moves) : null), [moves, world, data]);

  useEffect(() => {
    scene.fog = fog;
    const duration = playbackFile.scores[DIR].duration_s;
    // The same handles as the deck.gl study, so the same recorder can take both.
    window.study = {
      moves: buildings ? buildings.counts : null,
      scores: playbackFile.scores,
      state: () => ({ dir: DIR, t: control.current ? control.current.time() : 0 }),
      play: (at) => control.current.play(at),
      seek: (t) => control.current.seek(t),
      step: (t) => {
        live.current.stepping = true;
        return control.current.step(Math.min(duration, t));
      }
    };
    const onKey = (e) => {
      if (e.key === ' ') {
        e.preventDefault();
        control.current.play();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => {
      scene.fog = null;
      window.removeEventListener('keydown', onKey);
    };
  }, [scene, fog]);

  const onFrame = ({ t, camera, target: q, distance, state, transition, nextDissolve, layers, caption }) => {
    const cam = scene.userData.camera;
    target.set(q[0], q[1], q[2]);
    // near and far plane, fog and shadows follow the distance, as in the world study
    // Near and far plane follow the distance, as in the world study, but inside a run they hold still:
    // when they change from frame to frame, surfaces at almost the same depth swap in single frames.
    const hold = DEPTH_PER_RUN && shadowOf[state.run].fixed ? shadowOf[state.run] : null;
    cam.near = (hold ? hold.near : distance) * NEAR_SHARE;
    cam.far = (hold ? hold.distance : distance) * LOOK.camera.farMul;
    cam.updateProjectionMatrix();
    fog.near = LOOK.fog.near * distance;
    fog.far = LOOK.fog.far * distance;
    const sh = shadowOf[state.run];
    if (sh.fixed) world.update(cam, sh.target, sh.distance);
    else {
      // coarse steps of 15 percent in distance and of a fifth of the distance in place
      const step = Math.pow(1.15, Math.ceil(Math.log(distance) / Math.log(1.15)));
      const grid = step / 5;
      shadowTarget.set(Math.round(q[0] / grid) * grid, 0, Math.round(q[2] / grid) * grid);
      world.update(cam, shadowTarget, step);
    }
    if (tilt.current) {
      const pitch = (Math.acos(clamp01((camera[1] - q[1]) / distance)) * 180) / Math.PI;
      const f = THREE.MathUtils.smoothstep(pitch, 45, 72);
      const b = LOOK.post.tilt.blur;
      tilt.current.blur = b[0] + (b[1] - b[0]) * f;
      if (tilt2.current) tilt2.current.blur = tilt.current.blur;
    }
    layerValues.current = layers;
    // layers: this scene has the river flood, so the water track drives it
    const water = clamp01(layers.water || 0);
    world.setFlood(water > 0.002 ? 'river' : 'none');
    for (const m of floods) m.material.opacity = smooth(water) * clamp01(layers.water_alpha == null ? 1 : layers.water_alpha);
    // caption
    const html = CAPTION ? captionHtml(caption) : '';
    if (html !== shown.current) {
      shown.current = html;
      captionText.innerHTML = html;
      captionBox.style.opacity = html ? '1' : '0';
    }
    // dissolve: keep the outgoing picture shortly before the cut, fade it out over the new shot
    live.current.armed = !!(nextDissolve && nextDissolve.at_s - t <= SNAPSHOT_LEAD_S && nextDissolve.at_s > t);
    live.current.veil = transition && live.current.have ? 1 - smooth(clamp01(transition.progress)) : 0;
    // The outgoing picture is a still. Scaled on at the speed of its last push, it does not stand while it fades.
    if (transition && live.current.have) {
      const run = playbackFile.scores[DIR].runs[transition.run];
      overlay.style.transform = `scale(${Math.exp(live.current.push * transition.progress * (run.in_s || 0))})`;
    } else overlay.style.transform = 'none';
    if (live.current.armed) {
      // rate of the push of the outgoing run, per second, from the camera distance of this frame and the last
      const prev = live.current.lastDistance;
      if (prev && live.current.lastT != null && t > live.current.lastT) live.current.push = Math.max(-0.05, Math.min(0.05, -(distance - prev) / prev / (t - live.current.lastT)));
    }
    live.current.lastDistance = distance;
    live.current.lastT = t;
    if (!transition && !live.current.armed) live.current.have = false;
    overlay.style.opacity = String(live.current.veil);
  };

  // After the picture is drawn (the composer draws at priority 1): copy it while a dissolve is near.
  useFrame(({ gl, scene: s, camera }) => {
    if (!POST) gl.render(s, camera);
    if (live.current.armed) {
      const c = gl.domElement;
      if (overlay.width !== c.width || overlay.height !== c.height) {
        overlay.width = c.width;
        overlay.height = c.height;
      }
      overlay.getContext('2d').drawImage(c, 0, 0);
      live.current.have = true;
    }
    if (frames.current < 4 && ++frames.current === 3) document.body.dataset.ready = '1';
  }, 2);

  const camera = useThree((s) => s.camera);
  scene.userData.camera = camera;
  const p = LOOK.post;
  return (
    <>
      <primitive object={world.group} />
      {moves && <MovesLayer moves={moves} toScene={toScene} layers={layerValues} buildings={buildings} />}
      <PlaybackCamera file={playbackFile} score={DIR} toScene={toScene} lens={LENS} playing={Q.get('autoplay') === '1'} loop={Q.get('loop') === '1'} onFrame={onFrame} control={control} />
      {POST && (
        <EffectComposer multisampling={p.multisampling} enableNormalPass={false}>
          <N8AO aoRadius={p.ao.radiusPx} distanceFalloff={p.ao.falloff} intensity={p.ao.intensity} color={p.ao.color} screenSpaceRadius halfRes={p.ao.halfRes} quality={p.ao.quality} />
          <TiltShift2 ref={tilt} blur={p.tilt.blur[0]} taper={p.tilt.taper} start={[0, 0.5]} end={[1, 0.5]} samples={p.tilt.samples} direction={[1, 0]} />
          <TiltShift2 ref={tilt2} blur={p.tilt.blur[0]} taper={p.tilt.taper} start={[0, 0.5]} end={[1, 0.5]} samples={p.tilt.samples} direction={[0, 1]} />
          <HueSaturation saturation={p.saturation} />
          <SMAA />
        </EffectComposer>
      )}
    </>
  );
}

function App() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    loadData(false).then(setData).catch((e) => setError(String(e)));
  }, []);
  return (
    <>
      {data && (
        <Canvas flat shadows={SHADOWS ? 'percentage' : false} dpr={[1, 1.5]} gl={{ antialias: false, powerPreference: 'high-performance' }} camera={{ fov: LOOK.camera.fov, near: 50, far: 200000, position: [0, 5000, 5000] }}>
          <Stage data={data} />
        </Canvas>
      )}
      {error && <div className="msg">Could not load the city data: {error}</div>}
    </>
  );
}

createRoot(document.getElementById('root')).render(<App />);
