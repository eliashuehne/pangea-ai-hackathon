// Substations: the ones that stand in the city today and the replacement sites of the plan, from the city
// systems (GET /layers/systems.sites, kinds substation_today and substation_new, backend/twin_api/systems/energy.py).
//
// Today: every substation the toolkit lists stands as a lit post. The ones whose point lies in a counted hazard
// zone (in_zone, from read_sites) go dark once the river flood, as the flood layer draws it, reaches their point;
// a substation in the zone whose point the drawn surface does not reach goes dark when the surface has finished
// rising. In the plan the substations in zones give way and their replacement sites rise on safe ground.
//
// The light is a picture of the flood and the plan. It does not model the power grid, and no text here says that
// an area loses power. Every value on a card comes from the feature and names its receipt.

import { useFrame, type ThreeEvent } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { getLayer, type CityMeta, type Feature, type Grid } from "../../api";
import { shared } from "../../core/expose";
import { smooth, twin, type Card, type CardRow } from "../../core/store";
import { lonLatToLocal } from "../../frame";
import { e1Set } from "../../e1/code";
import { floodStages, riverLevel } from "../../scene/Hazards";
import { useWorld } from "../../world/context";
import type { LayerContext, LayerDef } from "../types";

// ---- display assumptions. City systems take no hue of their own; power is the neutral slate of E1
// (docs/twin-design.md, section 3): #3e4e68 on a light ground, #aab6c8 on a dark ground. A square post without
// light of its own, no glow, no label. In service it stands in the colour of the ground set; once the flood reaches
// it, it takes the other colour of the pair and stays so. A replacement site of the plan has a ring in the plan hue.
const POST = { size: 16, height: 48 };
const RING = { inner: 34, outer: 40 }; // marks a replacement site on the ground
const COLOR = { day: "#3e4e68", night: "#aab6c8" }; // E1 power slate (docs/twin-design.md section 3)

const HAZARD_NAME: Record<string, string> = {
  flood_river: "river flood",
  flood_coast: "coastal flood",
  wildfire: "wildfire",
  liquefaction: "liquefaction",
  landslide: "landslide",
};

interface Site {
  id: string;
  kind: "substation_today" | "substation_new";
  x: number;
  z: number;
  inZone: boolean;
  /** Water depth at the point per river stage (metres; the last stage repeats). */
  depth: [number, number, number];
  props: Record<string, unknown>;
}

function depthAt(g: Grid, x: number, y: number): number {
  const [x0, y0, x1, y1] = g.extent;
  const c = Math.floor(((x - x0) / (x1 - x0)) * g.width);
  const r = Math.floor(((y1 - y) / (y1 - y0)) * g.height);
  if (c < 0 || r < 0 || c >= g.width || r >= g.height) return 0;
  return g.values[r * g.width + c] * (g.encoding.scale ?? 1);
}

function sitesOf(features: Feature[], meta: CityMeta, stages: Grid[]): Site[] {
  const out: Site[] = [];
  for (const f of features) {
    const kind = f.properties.kind;
    if ((kind !== "substation_today" && kind !== "substation_new") || f.geometry.type !== "Point") continue;
    const [lon, lat] = f.geometry.coordinates as [number, number];
    const [x, y] = lonLatToLocal(meta, lon, lat);
    const d = [0, 1, 2].map((k) => (stages.length ? depthAt(stages[Math.min(k, stages.length - 1)], x, y) : 0)) as [number, number, number];
    out.push({ id: String(f.properties.id ?? ""), kind, x, z: -y, inZone: f.properties.in_zone === true, depth: d, props: f.properties });
  }
  return out;
}

const str = (v: unknown) => (v === null || v === undefined ? null : String(v));
const firstCall = (p: Record<string, unknown>) => (Array.isArray(p.call_ids) && p.call_ids.length ? String(p.call_ids[0]) : null);

function cardOf(s: Site, all: Site[]): Card {
  const p = s.props;
  const rows: CardRow[] = [];
  const volts = Number(p.voltage);
  if (Number.isFinite(volts) && volts > 0) rows.push({ label: "Voltage", value: volts / 1000, unit: "kV", receipt: firstCall(p) });
  if (s.kind === "substation_today") {
    const hz = Array.isArray(p.hazards) ? (p.hazards as string[]).map((h) => HAZARD_NAME[h] ?? h) : [];
    rows.push({ label: "Counted hazard zones at its point", value: hz.length ? hz.join(", ") : "none", receipt: str(p.receipt) });
    const repl = all.find((o) => o.kind === "substation_new" && o.props.replaces === s.id);
    if (repl) rows.push({ label: "In the plan", value: `replaced by ${repl.id}`, receipt: str(repl.props.receipt) });
  } else {
    if (p.replaces) rows.push({ label: "Replaces", value: String(p.replaces), receipt: firstCall(p) });
    const dist = Number(p.distance_m);
    if (Number.isFinite(dist)) rows.push({ label: "Distance from the substation it replaces", value: Math.round(dist), unit: "m", receipt: firstCall(p) });
    const shares = p.receipt_zone_shares as Record<string, number> | undefined;
    if (shares) rows.push({ label: "Largest hazard zone share at the site", value: Math.max(0, ...Object.values(shares).map(Number)), receipt: str(p.receipt) });
    const green = Number(p.green_share);
    if (Number.isFinite(green)) rows.push({ label: "Green share of the cell", value: Math.round(green * 100), unit: "%", receipt: firstCall(p) });
  }
  return {
    kicker: s.kind === "substation_today" ? "Substation today" : "Substation, plan",
    title: s.id,
    rows,
    note: str(p.text) ?? undefined,
    source: "City systems: systems.sites (energy), substations export and read_sites",
  };
}

/** True from the URL ?substations=1 (also ?on=substations, read by core/expose.ts). */
function fromUrl(): boolean {
  if (typeof window === "undefined") return false;
  const v = new URLSearchParams(window.location.search).get("substations");
  return v === "1" || v === "true" || v === "on";
}

function Scene({ project, meta, grids, time }: LayerContext) {
  const world = useWorld();
  const stages = useMemo(() => floodStages(grids).map((s) => s.grid), [grids]);
  const [features, setFeatures] = useState<Feature[] | null>(null);

  useEffect(() => {
    if (fromUrl()) twin.set({ on: { substations: true } }, { instant: true });
  }, []);

  useEffect(() => {
    const ctl = new AbortController();
    getLayer(project, "systems.sites", ctl.signal).then(
      (fc) => setFeatures(fc.features),
      () => undefined, // without the city systems the layer draws nothing
    );
    return () => ctl.abort();
  }, [project]);

  const sites = useMemo(() => (features ? sitesOf(features, meta, stages) : []), [features, meta, stages]);
  const geo = useMemo(
    () => ({
      post: new THREE.BoxGeometry(POST.size, POST.height, POST.size).translate(0, POST.height / 2, 0),
      ring: new THREE.RingGeometry(RING.inner, RING.outer, 48).rotateX(-Math.PI / 2),
    }),
    [],
  );
  const mats = useMemo(
    () =>
      sites.map(() => ({
        post: new THREE.MeshBasicMaterial({ color: COLOR.night, transparent: true }),
        ring: new THREE.MeshBasicMaterial({ color: e1Set("day").hue.plan, transparent: true, depthWrite: false, side: THREE.DoubleSide }),
      })),
    [sites],
  );
  const groups = useRef<(THREE.Group | null)[]>([]);
  // What each marker shows now, on window.twin.shared.substations for checks and recorders.
  const states = useMemo(() => sites.map(() => ({}) as Record<string, unknown>), [sites]);
  const night = time === "night";
  const inService = useMemo(() => new THREE.Color(night ? COLOR.night : COLOR.day), [night]);
  const out = useMemo(() => new THREE.Color(night ? COLOR.day : COLOR.night), [night]);
  const planHue = useMemo(() => new THREE.Color(e1Set(night ? "night" : "day").hue.plan), [night]);

  useFrame(() => {
    const s = twin.get();
    const show = smooth(s.progress.substations ?? (s.on.substations ? 1 : 0));
    const plan = smooth(s.plan);
    const p = s.progress.river ?? 0;
    const level = riverLevel(p, stages.length);
    const risen = stages.length > 0 && level >= stages.length;
    sites.forEach((site, i) => {
      const g = groups.current[i];
      const m = mats[i];
      if (!g || !m) return;
      // How much of the substation stands: the ones in zones give way in the plan, the new ones rise with it.
      const stand = site.kind === "substation_new" ? plan : site.inZone ? 1 - plan : 1;
      const k = show * stand;
      g.visible = k > 0.01;
      g.scale.set(1, Math.max(0.001, k), 1);
      m.ring.opacity = 0.9 * k;
      m.ring.color.copy(planHue);
      m.post.opacity = Math.min(1, k * 1.5);
      // Dark when the drawn flood stands at the point (same interpolation and limit as the flood surface).
      let dark = 0;
      if (site.kind === "substation_today" && site.inZone && stages.length && p > 0 && k > 0.01) {
        const [d0, d1, d2] = site.depth;
        const d = level <= 1 ? d0 * level : level <= 2 ? d0 + (d1 - d0) * (level - 1) : d1 + (d2 - d1) * (level - 2);
        const min = stages[0].encoding.scale ?? 0.05;
        dark = d >= min || risen ? 1 : 0;
      }
      m.post.color.copy(dark ? out : inService);
      states[i] = { id: site.id, kind: site.kind, in_zone: site.inZone, shown: k > 0.01, dark: dark > 0 };
    });
    shared.substations = states;
  });

  const onClick = (site: Site) => (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    twin.select(cardOf(site, sites));
  };

  if (!sites.length) return null;
  return (
    <group>
      {sites.map((site, i) => (
        <group
          key={site.id}
          ref={(el) => {
            groups.current[i] = el;
          }}
          position={[site.x, world.surfaceY(site.x, site.z), site.z]}
          visible={false}
          onClick={onClick(site)}
        >
          <mesh geometry={geo.post} material={mats[i].post} renderOrder={6} />
          {site.kind === "substation_new" ? <mesh geometry={geo.ring} material={mats[i].ring} position-y={1.2} renderOrder={6} /> : null}
        </group>
      ))}
    </group>
  );
}

const layer: LayerDef = {
  id: "substations",
  order: 40,
  controls: [{ id: "substations", label: "Substations", note: "today and the replacement sites of the plan", color: COLOR.day, group: "systems", duration_s: 1.5 }],
  Scene,
};

export default layer;
