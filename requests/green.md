# Toolkit-Anfragen: Grün-Bilanz

Von der Sitzung Grün-Bilanz (Peter), für Johannes' Konto. Modul: `twin_api.plan.green_balance`, Ergebnisse: `plan/green_balance.json`, `data/numbers/green.json`.

## 1. Einheit der Biomasse klären (wichtig)

- **Widerspruch:** Der Exportraster `28b471bd4bc88dc6` nennt für das Band `biomass` die Einheit „Mg C per cell“ mit Aggregation `sum`. `data/layers.json` (`e4ed8844b6adfe00`) nennt für denselben Layer „Mg C per hectare“.
- **Werkzeug:** `read_sites`
- **Fläche:** Stadtgrenze `shapes_ref` `e39384d8b7900f24`
- **Layer:** `biomass`
- **Wozu:** Gibt `read_sites` eine Summe oder einen Mittelwert je Hektar zurück, entscheidet das die Lesart. Die Werte zum Vergleich, beide aus dem Raster gerechnet:
  - Lesart „je Zelle“ (so rechnet das Skript): Summe 29.228 Mg C, im Mittel 1,98 Mg C/ha.
  - Lesart „je Hektar“: Summe 22.440 Mg C, im Mittel 1,52 Mg C/ha.
- **Folgen:** Die prozentuale Änderung bleibt fast gleich, weil alle Zellen etwa gleich groß sind. Die absoluten Mg-C-Zahlen im Register hängen aber an der Lesart.

## 2. Beleg für die geräumten Flächen (nach Plan v1)

- **Werkzeug:** `read_sites`
- **Datei:** `plan/freed_land.geojson`, sobald die Sitzung Wohnungsplan v1 sie neu gebaut hat
- **Layer:** `land_cover`, `biomass`, `greenness`
- **Wozu:** Ein Beleg aus dem Toolkit für die Ausgangslage, auf der die Bilanz aufbaut: den Anteil Bebauung (wird grün), den Anteil Grün (bleibt grün), den Anteil Wasser (bleibt Wasser) und die Biomasse auf den geräumten Flächen. Danach `python3 -I scripts/green_balance.py` neu laufen lassen.

## 3. Stadtgrenze in voller Auflösung

- **Werkzeug:** welches die Geometrie zu `shapes_ref` `e39384d8b7900f24` als GeoJSON liefert. `find_place` (`6d3ee25abd3381f0`) gibt nur eine vereinfachte Vorschau mit 125 Punkten.
- **Wozu:** Randzellen zählen heute mit voller Fläche. So kommen alle Zellen zusammen auf 14.747 ha statt der amtlichen 13.953 ha. Das Skript gibt dazu eine Empfindlichkeitsrechnung aus, die alle Randzellen mit demselben Faktor 0,539 gewichtet. Mit der echten Grenze lässt sich der Anteil jeder Randzelle genau rechnen.
