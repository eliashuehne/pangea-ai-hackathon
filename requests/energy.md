# Toolkit-Anfragen: Strom

Erzeugt von `cd backend && python3 -m twin_api.systems.energy`. Bitte über Johannes' Konto ausführen; die call_ids landen in `data/calllog.jsonl`. Danach das Modul neu laufen lassen, es hängt die Belege selbst an.

## 1. read_sites: Windprüfung WT-01

- WT-01 liegt jetzt bei 39.423914, -0.313961 (lat, lon).

Wozu: Für diesen Standort im aktuellen Wohnungsplan fehlt ein passender Punktbeleg. read_sites belegt, dass der Punkt außerhalb jeder gezählten Zone liegt, und liefert Windleistung, Windgeschwindigkeit und Landbedeckung.

Argumente:

```json
{
 "boundary_ref": "e39384d8b7900f24",
 "layers": [
  "wind_power_100m",
  "wind_speed_100m",
  "land_cover",
  "population",
  "flood_river",
  "flood_coast",
  "liquefaction",
  "landslide",
  "wildfire"
 ],
 "sites": [
  {
   "id": "WT-01",
   "geometry": {
    "type": "Point",
    "coordinates": [
     -0.313961,
     39.423914
    ]
   },
   "properties": {
    "kind": "wind_turbine"
   }
  }
 ]
}
```

## 2. Weitere Standorte ohne Beleg

Keine.
