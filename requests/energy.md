# Toolkit-Anfragen: Strom

Erzeugt von `cd backend && python3 -m twin_api.systems.energy`. Bitte über Johannes' Konto ausführen; die call_ids landen in `data/calllog.jsonl`. Danach das Modul neu laufen lassen, es hängt die Belege selbst an.

## 1. read_sites: Windprüfung WC-02

- WC-02 liegt jetzt bei 39.504762, -0.374148 (lat, lon).
  Der Beleg 02831327866b1b18 gilt dem früheren Punkt 39.530813, -0.359775 und passt nicht mehr.

Wozu: Die Prüfung wurde auf Plan v0e neu gerechnet und liegt auf einer anderen Zelle. read_sites belegt, dass der Punkt außerhalb jeder gezählten Zone liegt, und liefert Windleistung, Windgeschwindigkeit und Landbedeckung.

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
   "id": "WC-02",
   "geometry": {
    "type": "Point",
    "coordinates": [
     -0.374148,
     39.504762
    ]
   },
   "properties": {
    "kind": "wind_cell"
   }
  }
 ]
}
```

## 2. Weitere Standorte ohne Beleg

ground_pv: 12. Die Argumente schreibt `cd backend && python3 -m twin_api.systems.energy --requests <Datei>` (höchstens 50 Standorte je Aufruf).
