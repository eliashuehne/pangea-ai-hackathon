// The camera in map terms: longitude, latitude, zoom, pitch, bearing, as deck.gl's MapView has them.
// The scene list of the flight (twin/tour/tour.json) and the camera data of the motion study are written
// in these terms, so a flight ported to this scene can use them unchanged.

import * as THREE from "three";
import type { CityMeta } from "../api";
import { lonLatToWorld } from "../frame";

export interface MapView {
  longitude: number;
  latitude: number;
  /** Web Mercator zoom: at zoom z the world is 512 * 2^z pixels wide. */
  zoom: number;
  /** Degrees from straight down. */
  pitch: number;
  /** Degrees clockwise from north: the compass direction the camera looks in. */
  bearing: number;
}

const EARTH_M = 40075016.686;
const rad = (deg: number) => (deg * Math.PI) / 180;

/** Metres of ground per screen pixel at the point in the screen centre. */
export function metresPerPixel(view: Pick<MapView, "latitude" | "zoom">): number {
  return (EARTH_M * Math.cos(rad(view.latitude))) / (512 * 2 ** view.zoom);
}

/**
 * Places the camera so that the point (longitude, latitude) is in the screen centre and as much ground is
 * visible there as in a map of that zoom in a viewport `height` pixels high. The field of view stays the
 * camera's own, so the perspective can differ slightly from deck.gl (which uses 2 atan(1/3)). Returns the
 * point the camera looks at.
 */
export function applyMapView(camera: THREE.PerspectiveCamera, height: number, meta: CityMeta, view: MapView, into = new THREE.Vector3()): THREE.Vector3 {
  const [x, z] = lonLatToWorld(meta, view.longitude, view.latitude);
  const d = (height * metresPerPixel(view)) / 2 / Math.tan(rad(camera.fov) / 2);
  const pitch = rad(Math.max(0, Math.min(89, view.pitch)));
  const bearing = rad(view.bearing);
  camera.position.set(x - d * Math.sin(pitch) * Math.sin(bearing), d * Math.cos(pitch), z + d * Math.sin(pitch) * Math.cos(bearing));
  // Looking straight down, "up" on screen is the compass direction of the view.
  if (pitch < 0.02) camera.up.set(Math.sin(bearing), 0, -Math.cos(bearing));
  else camera.up.set(0, 1, 0);
  camera.lookAt(x, 0, z);
  return into.set(x, 0, z);
}

/** The map view that a camera looking at `target` shows. The inverse of applyMapView. */
export function mapViewOf(camera: THREE.PerspectiveCamera, target: THREE.Vector3, height: number, meta: CityMeta): MapView {
  const o = meta.frame.origin;
  const dx = target.x - camera.position.x;
  const dy = camera.position.y - target.y;
  const dz = target.z - camera.position.z;
  const d = Math.hypot(dx, dy, dz);
  const latitude = o.lat + -target.z / o.m_per_deg_lat;
  const mpp = (2 * d * Math.tan(rad(camera.fov) / 2)) / height;
  return {
    longitude: o.lon + target.x / o.m_per_deg_lon,
    latitude,
    zoom: Math.log2((EARTH_M * Math.cos(rad(latitude))) / (512 * mpp)),
    pitch: (Math.atan2(Math.hypot(dx, dz), dy) * 180) / Math.PI,
    bearing: (Math.atan2(dx, -dz) * 180) / Math.PI,
  };
}

let scripted: MapView | null = null;
let shown: MapView | null = null;

/**
 * Who moves the camera. A flight (or ?view=) calls view.set() and the camera shows that view from the next
 * frame on, for as long as set() keeps being called or until release(). When the user grabs the camera the
 * scene calls release(), and the free camera goes on from where the view stood.
 */
export const view = {
  /** The camera now, as a map view. Null before the first frame. */
  get: (): MapView | null => shown,
  /** Takes the camera. Missing keys keep their value. Safe to call every frame. */
  set(v: Partial<MapView>) {
    const base = scripted ?? shown;
    if (!base && (v.longitude == null || v.latitude == null || v.zoom == null)) return;
    scripted = { longitude: 0, latitude: 0, zoom: 12, pitch: 0, bearing: 0, ...base, ...v };
  },
  /** Gives the camera back to the user. */
  release() {
    scripted = null;
  },
  /** The view a script has set, or null while the user steers. Read by the camera rig. */
  scripted: (): MapView | null => scripted,
  /** The camera rig reports what the camera shows. */
  report(v: MapView) {
    shown = v;
  },
};
