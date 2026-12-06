# Realistic City Rendering Plan

Goal: Upgrade the generated 3D city viewer in [web/src/twin/](../../../web/src/twin) from flat extruded blocks and icosphere trees to a grounded, photoreal-feeling Mediterranean urban render, without duplicating the PNOA 0.25 m / Catastro / Photoreal Tiles work in sibling branches.

## Scope & Ownership

- **Touched:** `web/src/twin/Twin.tsx`, `web/src/twin/viewPreferences.ts`, `web/src/twin/geometry.worker.ts`, `web/src/twin/materials.ts`, `web/src/twin/scene/Trees.tsx`, `web/src/twin/scene/Ground.tsx`, `web/src/twin/scene/Atmosphere.tsx`, `web/src/twin/scene/CityMeshes.tsx`.
- **Untouched (owned by other branches):** `backend/`, `web/src/twin/scene/GoogleTiles.tsx`, `web/src/twin/world/PhotorealWorld.tsx`, `web/src/twin/e1/`.
- **`?look=model` preserved:** All visual realism upgrades apply to the default `photoreal` look (`!MODEL`) while leaving `MODEL` mode intact.

## Steps

1. **Defaults & Ambient Occlusion** ([Twin.tsx](../../../web/src/twin/Twin.tsx), [viewPreferences.ts](../../../web/src/twin/viewPreferences.ts))
   - Default `groundMode` to `"photo"` when `!MODEL` (unless `?ground=map` is passed), using the project's existing PNOA orthoimagery when loaded and gracefully falling back to map cover while loading or absent.
   - Enable `ambientOcclusion: true` (N8AO) in the `balanced` preset and refine `PhotorealEffects` N8AO / ToneMapping parameters.
   - Switch shadow map type to `THREE.PCFSoftShadowMap` for softer penumbras.

2. **Architectural Geometry & Street Profiles** ([geometry.worker.ts](../../../web/src/twin/geometry.worker.ts))
   - Add roof parapet rims and deterministic rooftop mechanical/penthouse volumes on larger buildings (`area > 90 m²`, `h >= 9 m`) verified inside the building footprint, baked directly into each tile's `BufferGeometry` (zero extra draw calls).
   - Encode building archetype hints and roof-part markers into vertex attributes without breaking `CITY_SINK` or `anchor` masks.
   - Widen drivable road ribbons slightly to carry sidewalk/curb border bands (`across` UV bands) so streets read with curbs rather than flat strips pasted onto terrain.

3. **PBR Facades, Roofs, Roads & Water Shaders** ([materials.ts](../../../web/src/twin/materials.ts))
   - Upgrade `createBuildingMaterial` (`!MODEL`) with 4 distinct architectural archetypes (historic Valencia stucco/limestone with tall shuttered windows and balconies, mid-century residential blocks with balcony bands, contemporary glass curtain-wall towers, low civic/industrial halls).
   - Add fragment-level analytical normal perturbation (`#include <normal_fragment_maps>`) for sunken window reveals, sills, balcony slabs, brick/plaster micro-relief, and rooftop tile ribs / membrane seams.
   - Add subtle parallax interior depth + Fresnel sky reflections on glass panes (`roughness: 0.06`, `metalness: 0.42`) and stronger ground-to-wall contact AO.
   - Upgrade `createRoadMaterial` with curb/sidewalk edge shading, normal-mapped curb step, asphalt aggregate grain, and slight specular sheen (`roughness` variation).
   - Upgrade `createWaterMaterial` with Fresnel sky reflection tint and finer capillary wave detail.

4. **Mediterranean Tree Canopies & Ground Detail** ([Trees.tsx](../../../web/src/twin/scene/Trees.tsx), [Ground.tsx](../../../web/src/twin/scene/Ground.tsx))
   - Replace faceted icosphere trees (`!MODEL`) with instanced multi-plane alpha-tested leaf-cluster canopies using a procedural Mediterranean foliage texture, outward-bent spherical vertex normals for soft volumetric lighting, textured bark trunks, gentle vertex wind sway (`shared.uTime`), and a matching alpha-tested `MeshDepthMaterial` for dappled leaf shadows.
   - Upgrade `Ground.tsx` with smooth multi-octave FBM variation in `"map"` mode and subtle micro-detail + roughness modulation over PNOA imagery in `"photo"` mode.

5. **Atmosphere, Ground-Bounce IBL & Shadow Precision** ([Atmosphere.tsx](../../../web/src/twin/scene/Atmosphere.tsx))
   - Add a warm ground-bounce hemisphere inside `<Environment>` so building overhangs, eaves, and vehicles receive realistic upward bounce light instead of black bottom reflections.
   - Raise `envIntensity` and tighten the distance-adaptive shadow frustum at street level so shadows stay sharp near the camera while still covering skyline views.

6. **Verification & Merge**
   - Run `npm --prefix web run typecheck`, `npm --prefix web run build`, and `uv run --project backend --locked pytest backend/tests/test_repo_layout.py`.
   - Render the Valencia twin in a real headless Chromium browser against the running app/preview to confirm zero WebGL shader compilation errors and inspect the visual result.
   - Merge into `main` cleanly.
