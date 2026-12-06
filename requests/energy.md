# Toolkit-Anfragen: Strom

Erzeugt von `python3 -I scripts/systems/energy.py`. Bitte über Johannes' Konto ausführen und die
call_ids in `data/calllog.jsonl` eintragen. Danach setzt das Skript `verified`.

## 1. read_sites: neue Umspannwerke

Werkzeug `read_sites`, Layer: flood_river, flood_coast, liquefaction, landslide, wildfire.
Wozu: Beleg, dass jeder neue Standort den Zonenanteil 0 hat (Punkte, Zellmitte).

| id | lat | lon |
|---|---|---|
| SUBNEW-07 | 39.438287 | -0.322944 |
| SUBNEW-09 | 39.463440 | -0.348995 |
| SUBNEW-11 | 39.445473 | -0.378640 |
| SUBNEW-15 | 39.434693 | -0.388521 |
| SUBNEW-16 | 39.497576 | -0.410081 |

## 2. read_sites: heutige Umspannwerke

Gleiche Layer, dazu flood_river_rp100. Wozu: die Zonenlage der heutigen Werke
mit dem Toolkit statt mit dem 100-m-Raster belegen.

| id | lat | lon | Name |
|---|---|---|---|
| SUB-01 | 39.350012 | -0.323208 |  |
| SUB-02 | 39.500964 | -0.379491 |  |
| SUB-03 | 39.493841 | -0.377293 |  |
| SUB-04 | 39.483041 | -0.368756 | SET Viveros |
| SUB-05 | 39.471405 | -0.394321 | ST Nou Moles |
| SUB-06 | 39.483240 | -0.338473 | SET Cabanyal |
| SUB-07 | 39.439146 | -0.341697 | Subestación de La Punta |
| SUB-08 | 39.456418 | -0.332317 | Subestació del Grau |
| SUB-09 | 39.456296 | -0.347515 | ST Alameda |
| SUB-10 | 39.444737 | -0.366001 |  |
| SUB-11 | 39.441171 | -0.372660 |  |
| SUB-12 | 39.459042 | -0.369194 |  |
| SUB-13 | 39.457982 | -0.382530 | ST Parque Central |
| SUB-14 | 39.455522 | -0.391706 | Subestació elèctrica de Patraix |
| SUB-15 | 39.439190 | -0.373476 | SET Fuente San Luis |
| SUB-16 | 39.494252 | -0.408755 | SET Beniferri |

## 3. read_sites: Windzellen

Gleiche Layer plus wind_power_100m, wind_speed_100m, land_cover. Wozu: die
übrig gebliebenen Zellen belegen (sie werden nicht empfohlen).

| id | lat | lon |
|---|---|---|
| WIND-117-136 | 39.461643 | -0.310368 |

## 4. Welche Perzentile trägt der CDD-Export?

Werkzeug `list_layers` oder `get_dataset` für `cooling_degree_days`. `data/layers.json`
nennt als Worst Case das 90. Perzentil der Modelle; der Export `28b471bd4bc88dc6`
hat aber nur ein Band ohne Angabe. Bei `hot_days` ist Band 3 das P90. Wozu: belegen,
dass der Bedarf auf dem Worst Case beruht. Ist das Band der Median, bitte
`export_grid` mit dem P90-Band.

## 5. Kraftwerke

`export_features` `power_plants` meldet 0 in der Gemeinde mit dem Hinweis, dass 0
nicht „keine“ heißt. Optional: eine zweite Quelle für Kraftwerke und
Solaranlagen im Umkreis von 20 km, falls das Toolkit eine hat.
