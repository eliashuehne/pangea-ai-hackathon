# Toolkit-Anfragen: Grün-Bilanz

Von der Sitzung Grün-Bilanz (Peter), für Johannes' Konto. Modul: `twin_api.plan.green_balance`, Ergebnisse: `plan/green_balance.json`, `data/numbers.d/green.json`.

## 1. Einheit der Biomasse klären: erledigt

- **Beleg:** `read_sites` `e53002a64899f76c` auf der Stadtgrenze `e39384d8b7900f24` mit `land_cover` und `biomass` (aus PR #13 ins Call-Log übernommen).
- **Ergebnis:** `values.biomass.mean` ist 29.228,36 und damit genau die Summe des Bands `biomass` im Raster `28b471bd4bc88dc6`. Das Maximum von 43,08 Mg C/ha passt zur dichtesten Rasterzelle mit 43,3 Mg C je Hektar Zellfläche. Die Rasterwerte sind also Mg C je Zelle, so wie die Band-Metadaten sagen. `data/layers.json` beschreibt mit „Mg C per hectare“ die Dichte des Layers, nicht den Rasterwert.
- **Folge:** Das Skript liest den heutigen Stand (Grünfläche und Biomasse) aus diesem Beleg, solange er im Call-Log steht. Die Änderung durch den Plan kommt weiter aus dem Raster.

## 2. Beleg für die geräumten Flächen (nach Plan v1)

- **Werkzeug:** `read_sites`
- **Datei:** `plan/freed_land.geojson`, sobald die Sitzung Wohnungsplan v1 sie neu gebaut hat
- **Layer:** `land_cover`, `biomass`, `greenness`
- **Wozu:** Ein Beleg aus dem Toolkit für die Ausgangslage, auf der die Bilanz aufbaut: den Anteil Bebauung (wird grün), den Anteil Grün (bleibt grün), den Anteil Wasser (bleibt Wasser) und die Biomasse auf den geräumten Flächen. Danach `uv run python -m twin_api.plan.green_balance` (aus `backend/`) neu laufen lassen.

## 3. Stadtgrenze in voller Auflösung: offen

- **Werkzeug:** welches die Geometrie zu `shapes_ref` `e39384d8b7900f24` als GeoJSON liefert. `find_place` (`6d3ee25abd3381f0`) gibt nur eine vereinfachte Vorschau mit 125 Punkten. Die Datei `data/boundary.geojson` in PR #14 ist dieselbe Vorschau.
- **Wozu:** Die Rasterzellen am Stadtrand reichen über die Grenze hinaus. Alle Zellen zusammen haben 14.747 ha, die Stadt laut `find_place` 13.953 ha. Das Skript gewichtet deshalb jede Randzelle mit demselben Faktor 0,539, damit die Fläche aufgeht. Mit der echten Grenze lässt sich der Anteil jeder Randzelle einzeln rechnen.
