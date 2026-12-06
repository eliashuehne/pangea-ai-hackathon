# The Living City, stage 2: the grown network

The network in this folder is grown by the adaptive network model of Tero et al. (2010) on Valencia's roads outside the counted hazard zones. The model is the one the authors used to reproduce the Tokyo rail network with the slime mould *Physarum polycephalum*.

Source: Tero, A., Takagi, S., Saigusa, T., Ito, K., Bebber, D. P., Fricker, M. D., Yumiki, K., Kobayashi, R., Nakagaki, T. (2010). Rules for biologically inspired adaptive network design. *Science* 327, 439-442. [doi:10.1126/science.1177894](https://doi.org/10.1126/science.1177894)

## Model (p. 441 of the paper)

- Each road chain between two junctions is a tube with length L and conductivity D. The flux is Q = D (p_i - p_j) / L (Hagen-Poiseuille, eq. 1).
- In each time step one food source is the source with inflow I0 and another is the sink; inflow equals outflow at every other node.
- Tubes adapt: dD/dt = f(|Q|) - D with f(Q) = Q^gamma / (1 + Q^gamma). Tubes that carry flow thicken, the others die.
- Parameters: gamma and I0 as in the typical run of Fig. 4 of the paper. `meta.json` lists every parameter with its place in the paper, and every choice we made ourselves under `rules`.

## How it is applied here

- Food sources are the districts of the housing plan, drawn in proportion to their residents.
- Roads inside a counted zone are blocked, as the authors blocked sea and lakes with light. The candidate links of stage 1 (the shortest paths through a zone between road parts that hold districts) stay open, with each metre inside a zone counted several times in L.
- `meta.json` compares the grown network with stage 1 (shortest safe paths), the minimum spanning tree of the districts over the same roads, and all safe roads: length, road length inside zones, crossings, connected residents, fault tolerance (single tube failures, as in Fig. 3 of the paper) and mean trip length.

## Files

| File | Content |
|---|---|
| `tubes.geojson` | every tube of the model domain: geometry, `reach_m` (network distance from the start district), `first_frame`, `zone_m`, `hazards` (toolkit layer names), `class`, `road_ids`, `crossing` (id of the stage 1 crossing in `network/crossings.geojson` on the same roads), `growth_crossing` (id in `crossings.geojson` here), `alive`, `r_final` |
| `frames.json` | format `living-city-growth/1`: per frame `t` (share of the playback, 0 to 1), `t_model`, `phase` and `r`, the relative tube radius r = 255 (D / d_ref)^(1/4) of every tube as a list in the order of `tubes.geojson`. The first frames are an exploration front from the start district over the starting mesh; the last frame is the grown network |
| `final.geojson` | the grown network: the tubes with `alive` true. The last frame of `frames.json` equals `r_final`; all other tubes end at 0 |
| `crossings.geojson` | the places where the grown network passes a counted zone or leaves the city boundary, with the stage 1 crossings on the same tubes |
| `meta.json` | parameters with sources, rules, inputs with call ids, measures and comparison |
| `panels.svg` | four moments of the run, laid out as Fig. 4 of the paper |
| `strike/` | the worst case strikes: the network grows on all roads with the zones open, then the tubes in counted zones die except the candidate links of stage 1, and the network grows on. Same files as here; `frames.json` names the strike frame under `events` |
| `seeds.json` | the earlier housing plan's sensitivity analysis with seeds 1, 2 and 3: key measures and the share of the network that all three runs keep |
| `sweep.json`, `sweep.svg` | the earlier housing plan's sensitivity analysis for the I0 range of Fig. 3 of the paper and for the values closest to the Tokyo rail network: cost against transport and fault tolerance |

## Reproduce

```
cd backend
python3 -m twin_api.network_growth build
```

`python3 -m twin_api.network_growth strike` writes `strike/`. The code is `backend/twin_api/network_growth.py`; it reads the stage 1 network from `network/` and the housing plan from `plan/districts.geojson`. Standard library only; about four minutes on a laptop. `sweep` runs the parameter range (`--workers` processes), `fragment` writes the register fragment again from `meta.json`. The run is seeded, so the same inputs give the same network. The numbers go to `data/numbers.d/growth.json`.
