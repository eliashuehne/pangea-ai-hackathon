# Energy system for Valencia

The brief asks for "sun, wind and the grid, sized for the hottest projected cooling demand".

Built by `python3 -I scripts/systems/energy.py`. Every number below is in `data/numbers.d/energy.json`
with its formula, call_ids and source; the sites are in `systems/energy.geojson`.
Plan read: `valencia_housing_v0` (`plan/districts.geojson`, sha256 `834655efca21320c…`,
128 districts, 860,025 residents). Data version `2026-12-02b`.

## Demand

Degree-day method: cooling energy = 24 h × CDD × H; electricity = cooling energy / SEER.

- **CDD**: layer `cooling_degree_days` from export `28b471bd4bc88dc6`. Per `data/layers.json`
  (`e4ed8844b6adfe00`): scenario SSP5-8.5, years 2041-2060, base 18 °C,
  worst case "90th percentile of the climate models", cells of 27.8 km.
  Weighted by each cell's heat transfer coefficient after the plan: **1,809.82 K·d per year**.
- **Floor area**: GHSL built surface × storeys, storeys = max(1, GHSL building height / 3.21 m).
  The storey height is measured in the data: GHSL height against Overture `num_floors` over
  3,383 cells (median of the cells 2.99 m).
- **After the plan**: the stock outside the cleared land stays (68,673,044 m²);
  each of the 170,322 residents who move gets today's
  104.363 m² per resident in the new district (17,775,231 m²).
  Cooled floor area: **86,448,276 m²**. Design case: all of it is cooled.
- **H**: 1.944 W/(m²·K) per m² for the stock that stays (TABULA, Spanish Mediterranean
  apartment block 1960-1979) and 1.314 W/(m²·K) per m² for the new floor area (apartment block
  from 2007). H = 133.5 + 23.357
  = 156.857 MW/K.

**Cooling electricity: 1,481,128 MWh per year** (SEER 4.6).
Today's stock in the same climate, all of it at the 1960-1979 coefficient, would need
1,648,410 MWh per year; the plan changes that by
-10.1 % because the cleared stock is not rebuilt as it was and the new homes
for the residents who move follow the 2007 standard.

**Peak: 1,368.9 MW electric** = H × (46.8 °C − 18 °C) / EER 3.3.
Assumption for the peak: the outdoor temperature equals the record of 46.8 °C and every m²
is cooled at the same time. That is an upper bound; the projection for 2041-2060 may bring hotter days.

## Supply

**Rooftop PV** on the roofs of the stock that stays outside the zones (housing districts and other stock):
11,901,067 m² of roof × 0.4 suitable × 0.1631 kWp/m²
(0.233 kWp per m² of module × 0.7 module per m² of flat roof)
= **776.43 MWp**; × 4.5188 kWh/kWp per day × 365 × 0.956
(rooftop losses) = **1,224,252 MWh per year**, of which 1,186,854 MWh on the housing
districts. Cross-check of the roof area: all Overture buildings together cover
16,360,291 m².

**Wind does not pay inside the municipality.** Exclusions step by step (100 m cells):

| Step | Cells left |
|---|---|
| in municipality | 19,219 |
| outside counted zones | 7,154 |
| no green land cover | 1,661 |
| outside protected areas | 1,661 |
| at least 500 m from housing | 1 |

Even the best cell of the whole municipality has a mean wind speed of 5.39 m/s at 100 m
(243.1 W/m²). The US DOE counts about 6.5 m/s at 80 m as suitable
for a wind plant; the wind's energy at the best cell is 56.9 % of that, and wind at 80 m
is weaker than at 100 m. With the upper Spanish setback of 1000 m,
0 cells are left. Cells that pass every exclusion
are in the GeoJSON as `wind_cell` with `recommended: false`.

## Grid

18 substation points, merged into 16 sites (points under 50 m apart are one
substation). **6 sites lie in a counted zone** (100 m cell share > 0, the housing plan's rule):

| Site | Name | kV | Zone share | River depth RP500 (m) | Residents served today | after the plan | Action |
|---|---|---|---|---|---|---|---|
| SUB-01 | (no name) | 66.0 | flood_river 0.72, wildfire 1.00 | 0.20 | 10,231 | 1 | retire |
| SUB-02 | (no name) | ? | - | 0.00 | 20,387 | 27,232 | keep |
| SUB-03 | (no name) | ? | - | 0.00 | 78,163 | 82,066 | keep |
| SUB-04 | SET Viveros | 220.0 | - | 0.00 | 116,184 | 103,448 | keep |
| SUB-05 | ST Nou Moles | 220.0 | - | 0.00 | 125,080 | 117,157 | keep |
| SUB-06 | SET Cabanyal | 132.0 | - | 0.00 | 59,462 | 70,821 | keep |
| SUB-07 | Subestación de La Punta | 132.0 | flood_river 0.94 | 1.38 | 22,042 | 21,473 | relocate |
| SUB-08 | Subestació del Grau | 220.0 | - | 0.00 | 53,250 | 49,153 | keep |
| SUB-09 | ST Alameda | 220.0 | flood_river 0.73 | 0.45 | 75,704 | 66,118 | relocate |
| SUB-10 | (no name) | ? | - | 0.00 | 13,997 | 19,719 | keep |
| SUB-11 | (no name) | ? | flood_river 1.00 | 1.93 | 7,536 | 10,661 | relocate |
| SUB-12 | (no name) | ? | - | 0.00 | 85,888 | 90,819 | keep |
| SUB-13 | ST Parque Central | 220.0 | - | 0.00 | 46,162 | 49,570 | keep |
| SUB-14 | Subestació elèctrica de Patraix | ? | - | 0.00 | 69,066 | 70,957 | keep |
| SUB-15 | SET Fuente San Luis | 220.0 | flood_river 0.80 | 0.43 | 21,984 | 23,917 | relocate |
| SUB-16 | SET Beniferri | 220.0 | flood_river 0.10 | 0.07 | 54,891 | 56,913 | relocate |

Retired: SUB-01 (66.0 kV) serves 10,231 residents today and 1 after the plan, so it retires. Rule: a site in a zone retires when the plan leaves under
1% of the residents it serves today (service area = nearest site); otherwise it moves.
New sites: outside every counted zone (also on the 50 m flood grid), outside protected areas, on land
that is already built (built-up share ≥ 0.5, green < 0.5), each the eligible cell nearest to the load
centre of the area the old site serves after the plan. A new site on a housing cell means an indoor
(gas-insulated) substation in a building plot.

| New | Replaces | Location (lat, lon) | From old site (m) | From load centre (m) | Peak cooling served (MW) | Housing cell |
|---|---|---|---|---|---|---|
| SUBNEW-07 | SUB-07 | 39.43829, -0.32294 | 1615 | 231 | 41.2 | no |
| SUBNEW-09 | SUB-09 | 39.46344, -0.34900 | 800 | 7 | 98.5 | yes |
| SUBNEW-11 | SUB-11 | 39.44547, -0.37864 | 700 | 48 | 14.5 | yes |
| SUBNEW-15 | SUB-15 | 39.43469, -0.38852 | 1386 | 32 | 36.4 | yes |
| SUBNEW-16 | SUB-16 | 39.49758, -0.41008 | 385 | 56 | 100.9 | no |

Until a site moves: lift the switchgear above the RP500 flood depth. Power lines: 80 of
117 touch a zone, 38.67 of 62.2 km inside the
municipality (river 36.19 km, coast 21.96 km,
wildfire 24.15 km; a stretch in several zones counts in each). The action for
each line is in its `action` field. Power plants in the municipality per the WRI database: 0
(the toolkit warns that 0 does not mean none).

## Balance

- Energy: PV 1,224,252 MWh per year against 1,481,128 MWh per year of cooling
  electricity = **82.7 %**.
- Power: 776.43 MWp against a 1,368.9 MW peak =
  56.7 % (nameplate; PV gives less in the peak hour).
- Storage (rough): carry the full peak for 4 h after sunset:
  1,368.9 MW / **5,476 MWh**. Filling it once takes
  6,442 MWh of PV (round-trip efficiency 0.85); an average day yields
  3,354 MWh of rooftop PV, 52 % of
  one filling before any daytime cooling is served, so the rest has to come from the regional grid.

## Constants

| Constant | Value | Source |
|---|---|---|
| `h_floor_existing` | 1.944 W/(m2 K) per m2 of floor area | TABULA/EPISCOPE tabula-calculator.xlsx (20 Jul 2016), sheet Calc.Set.Building, row ES.ME.AB.04.Gen.ReEx.001.001 (Spain, Mediterranean, apartment block 1960-1979, existing state): h_Transmission 1.264 + h_Ventilation 0.68 W/(m2 K) per m2 of reference floor area, https://www.episcope.eu/fileadmin/tabula/public/calc/tabula-calculator.xlsx |
| `h_floor_new` | 1.314 W/(m2 K) per m2 of floor area | TABULA/EPISCOPE tabula-calculator.xlsx (20 Jul 2016), sheet Calc.Set.Building, row ES.ME.AB.06.Gen.ReEx.001.001 (Spain, Mediterranean, apartment block from 2007): h_Transmission 0.889 + h_Ventilation 0.425 W/(m2 K), https://www.episcope.eu/fileadmin/tabula/public/calc/tabula-calculator.xlsx |
| `degree_day_method` | 24 h per day | TABULA Calculation Method (Loga and Diefenbach, IWU, January 2013), Eq. (2), p. 7: Q = 0.024 kh/d x (H_tr + H_ve) x accumulated temperature difference; the cooling base temperature is the outdoor temperature above which a building needs cooling (BizEE, https://www.degreedays.net/introduction), https://www.episcope.eu/fileadmin/tabula/public/docs/report/TABULA_CommonCalculationMethod.pdf |
| `seer` | 4.6 - | Commission Regulation (EU) No 206/2012, Annex I point 2(c), Table 6: minimum SEER 4.60 from 1 Jan 2014 for air conditioners under 6 kW with refrigerant GWP > 150, https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32012R0206 |
| `eer_full_load` | 3.3 - | Viegand Maagoe and ARMINES for the European Commission, Review of Regulation 206/2012 and 626/2011, Task 4 report (May 2018), section 4.1.1.5, p. 19: EER 3.3 for a 7.1 kW split unit at T1 (35 C outdoor); 3.5 for a 3.5 kW unit. The lower value is used, https://www.energimyndigheten.se/globalassets/energieffektivisering_/jag-ar-saljare-eller-tillverkare/dokument/produkter-med-krav/luftkonditionering-och-luftluftvarmepumpar/task-4---technologies.pdf |
| `t_design` | 46.8 C | AEMET, Avance climatologico agosto 2023: 46.8 C at Valencia airport on 10 August 2023, https://www.aemet.es/es/noticias/2023/09/avance_agosto_2023 |
| `roof_usable` | 0.4 m2 of suitable roof per m2 of ground-floor area | IEA-PVPS T7-4:2002, Potential for Building Integrated Photovoltaics, Table 2, p. 6: utilisation factor 0.4 of the ground-floor area for roofs, https://iea-pvps.org/wp-content/uploads/2020/01/rep7_04.pdf |
| `module_kwp_per_m2` | 0.233 kWp per m2 of module | Fraunhofer ISE, Photovoltaics Report (updated 1 Dec 2026), slide 'Current Efficiencies and Power of Commercial PV Modules', p. 33: weighted average efficiency 23.3 %, https://www.ise.fraunhofer.de/content/dam/ise/de/documents/publications/studies/Photovoltaics-Report.pdf |
| `module_to_roof` | 0.7 m2 of module per m2 of suitable roof | Gagnon et al. 2016, Rooftop Solar Photovoltaic Technical Potential in the United States, NREL/TP-6A20-65298, Table 1, p. 13: ratio of module area to roof area 0.70 for flat roofs, https://docs.nlr.gov/docs/fy16osti/65298.pdf |
| `pv_rooftop_factor` | 0.956 - | Global Solar Atlas 2.0 Technical Report (Solargis for World Bank/ESMAP, 2019), Tables 1.1 and 3.5, p. 30: PVOUT is a free-standing system with 8.9 % losses; the small residential rooftop variant has 12.9 %; factor = (1 - 0.129) / (1 - 0.089), http://documents1.worldbank.org/curated/en/529431592893043403/txt/Global-Solar-Atlas-2-0-Technical-Report.txt |
| `wind_setback` | 500 m | McKenna et al. 2022, Renewable Energy 182, 659-684, Table 3, p. 664: minimum setback to settlements in Spain 500-1,000 m, https://repository.tudelft.nl/file/File_1d7b71e7-d964-457e-9a93-f7cab595a0fe |
| `wind_setback_upper` | 1000 m | McKenna et al. 2022, Table 3, p. 664 (as wind_setback) |
| `wind_viable_speed` | 6.5 m/s at 80 m | US DOE WINDExchange, Maps and Data: 'At 80-meter heights, areas with annual average wind speeds around 6.5 meters per second or greater are generally considered to have a resource suitable for wind energy plant development', https://www.energy.gov/cmei/systems/windexchange/maps-and-data |
| `storage_hours` | 4 h | Denholm et al. 2019, The Potential for Battery Energy Storage to Provide Peaking Capacity in the United States, NREL/TP-6A20-74184, p. 1: storage for peaking capacity mostly has 4 hours, https://docs.nlr.gov/docs/fy19osti/74184.pdf |
| `battery_rte` | 0.85 - | NREL/NLR Annual Technology Baseline 2025, Utility-Scale Battery Storage: round-trip efficiency 85 %, https://atb.nlr.gov/electricity/2025/utility-scale_battery_storage |

## Limits

- The degree-day method without solar gains and without diversity is a rough upper bound.
- The CDD layer has cells of 27.8 km; inside the city it has only
  9 distinct values.
- Only cooling electricity is modelled, not the city's other electricity use.
- No site is confirmed with `read_sites` yet (`verified: false`); see `requests/energy.md`.
