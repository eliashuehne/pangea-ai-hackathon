import { useEffect, useImperativeHandle, useMemo, useRef } from 'react';
import { useFrame, useThree } from '@react-three/fiber';
import { createPlayback } from './playback.js';

const MAX_STEP_S = 0.25; // a longer gap between two frames (a hidden tab) does not skip the score ahead

/**
 * Leads the camera of a React Three Fiber scene along a motion score.
 *
 * It knows nothing about the scene. The scene gives it one function, `toScene`, that turns
 * longitude, latitude and height into scene coordinates.
 *
 * Time: the score time advances by the difference of the requestAnimationFrame timestamps. A recorder
 * that slows the page clock records the right speed. A recorder can also set the time of every
 * frame itself with control.step(t).
 *
 * props
 *   file      the parsed twin/motion/playback.json
 *   score     the id of a score, for example 'B2'
 *   toScene   (longitude, latitude, height_m) => [x, y, z]
 *   playing   start playing when mounted (default false: the first frame of the score is shown)
 *   range     [from_s, to_s]: play only this stretch, for example one run; default the whole score
 *   loop      start again at the end of the range
 *   lens      true (default): use the lens a run names; false: keep the perspective of a map view
 *   onFrame   ({ t, camera, target, distance, state, transition, layers, caption }) => void, every frame while the
 *             component leads the camera. camera and target are scene coordinates [x, y, z].
 *   onEnd     () => void, when the range has played
 *   control   a ref that receives { play(from_s?), pause(), seek(t), step(t), time(), playback }
 */
export function PlaybackCamera({ file, score, toScene, playing = false, range, loop = false, lens = true, onFrame, onEnd, control }) {
  const camera = useThree((s) => s.camera);
  const playback = useMemo(() => createPlayback(file, score), [file, score]);
  const from = range ? range[0] : 0;
  const to = range ? range[1] : playback.duration_s;
  const st = useRef({ t: from, playing, stamp: null, last: null, shown: -1 });

  // The clock: the timestamp that requestAnimationFrame hands to its callback.
  useEffect(() => {
    let id = 0;
    const tick = (stamp) => {
      st.current.stamp = stamp;
      id = requestAnimationFrame(tick);
    };
    id = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(id);
  }, []);

  useEffect(() => {
    st.current.t = from;
    st.current.shown = -1;
  }, [playback, from]);

  useImperativeHandle(control, () => ({
    playback,
    /** Play from the start of the range, or from a given time. */
    play(at) {
      st.current.t = at == null ? from : at;
      st.current.last = null;
      st.current.playing = true;
    },
    pause() {
      st.current.playing = false;
    },
    /** Show the moment t and stay there. */
    seek(t) {
      st.current.playing = false;
      st.current.t = t;
      st.current.shown = -1;
    },
    /** For a recorder: show the moment t as part of a take. Resolves when the picture has been drawn. */
    step(t) {
      st.current.playing = false;
      st.current.t = t;
      st.current.shown = -1;
      return new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve(t))));
    },
    time: () => st.current.t
  }), [playback, from]);

  useFrame(() => {
    const s = st.current;
    if (s.playing && s.stamp != null) {
      if (s.last != null) s.t += Math.min(MAX_STEP_S, Math.max(0, (s.stamp - s.last) / 1000));
      s.last = s.stamp;
      if (s.t >= to) {
        if (loop) s.t = from + ((s.t - to) % Math.max(0.001, to - from));
        else {
          s.t = to;
          s.playing = false;
          if (onEnd) onEnd();
        }
      }
    } else s.last = null;
    if (s.t === s.shown && !s.playing) return; // nothing changed: leave the camera to the scene
    s.shown = s.t;

    const c = playback.cameraAt(s.t, { lens });
    const p = toScene(c.position[0], c.position[1], c.position[2]);
    const q = toScene(c.target[0], c.target[1], c.target[2]);
    camera.position.set(p[0], p[1], p[2]);
    camera.up.set(0, 1, 0);
    camera.lookAt(q[0], q[1], q[2]);
    if (camera.isPerspectiveCamera && camera.fov !== c.fov_vertical_deg) {
      camera.fov = c.fov_vertical_deg;
      camera.updateProjectionMatrix();
    }
    if (onFrame) {
      onFrame({
        t: s.t,
        camera: p,
        target: q,
        distance: Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]),
        state: c,
        transition: playback.transitionAt(s.t),
        nextDissolve: playback.nextDissolve(s.t),
        layers: playback.layersAt(s.t),
        caption: playback.captionAt(s.t)
      });
    }
  }, -1); // before the scene's own frame work, so it sees the camera of this frame

  return null;
}
