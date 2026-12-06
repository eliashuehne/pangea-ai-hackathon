# Briefing für Peter: Wohnungsplan, Daten und Systeme

Stand: Samstag, 05.12.2026, 17:40 Ortszeit. Stadt: Valencia. Das Team-Briefing gibt den Überblick, hier steht dein Teil.

## Dein Auftrag

Du verantwortest zwei Bewertungskategorien ganz und lieferst die Zahlen für eine dritte.

| Kategorie | Punkte | Was die Jury prüft | Dein Beitrag |
|---|---|---|---|
| Hazard-proof | 30 | Weniger Menschen und Gebäude in jeder Gefahrenzone als heute | Der Wohnungsplan |
| Sustainable | 15 | Sauberer Strom an den besten Stellen, das Land bleibt grün | Solar- und Windstandorte, Grün-Bilanz |
| Smart | 15 | Strom, Verkehr, Schatten und Schutzräume, jeder Standort mit Zahlen | Standorte und Zahlen der vier Systeme |

## Was schon da ist

Im Repo `eliashuehne/pangea-ai-hackathon`. Der neueste Stand liegt noch lokal bei Johannes und kommt mit dem nächsten Push.

- `data/raw/`: alle Daten für Valencia aus dem Toolkit. `data/calllog.jsonl`: das Protokoll mit den Belegen.
- `scripts/build_plan.py` baut den Wohnungsplan. `scripts/plan_batches.py` teilt ihn in Pakete für die Prüfung. `scripts/grid_stats.py` und `scripts/network_check.py` sind Auswertungen. Alle Skripte brauchen nur Python 3 ohne Zusatzpakete.
- `plan/`: Wohnungsplan v0e, mit `read_sites` geprüft.

Plan v0e in Zahlen (`plan/plan_meta.json`):

- 128 Wohnflächen mit zusammen 860.025 Einwohnern.
- 169.936 Einwohner ziehen um, im Mittel 1.798 m, höchstens 16.479 m.
- Zuzüge füllen eine Zelle nur bis 313,5 Einwohner je Hektar. Ein Zehntel der bewohnten Zellen ist heute dichter als dieser Wert. 924 Zellen liegen schon heute darüber, bis 960,1 je Hektar. Sie behalten ihre Bewohner und bekommen niemanden dazu.
- 322 geräumte Flächen mit 40,3 km2. Dort stehen heute 6,4 Millionen m2 Gebäudefläche.

## Aufgabe 1: den Wohnungsplan fertig machen (bis 21:00)

1. **Prüfung nachvollziehen.** Alle 128 Wohnflächen sind im Toolkit (`read_sites`) geprüft: Zonenanteil 0 für Fluss, Küste, Bodenverflüssigung, Erdrutsch und Waldbrand. Die Belege stehen in `plan/districts.geojson`. Nach jeder Änderung am Plan wird neu geprüft. Die Aufrufe macht Johannes' Sitzung.
2. **Weniger Umzüge.** Heute wohnen rund 111.000 Menschen in einer Zone. Der Plan siedelt 169.936 um, weil er jede 100-m-Zelle räumt, die eine Zone berührt. Prüfe, ob sich Zellen an der Zonengrenze teilen lassen. Für Fluss und Küste liegt ein 50-m-Raster vor. Der Zonenanteil muss danach sicher 0 bleiben.
3. **Kürzere Wege.** Sieh dir die weitesten Umzüge in `plan/moves.json` an. Vermutlich kommen sie aus den Dörfern im Süden der Gemeinde. Suche dort nähere sichere Flächen.
4. **Dichtegrenze.** Entscheide, ob die Grenze von 313,5 Einwohnern je Hektar für Zuzüge bleibt, und halte die Begründung fest.
5. **Geräumte Flächen.** Lege je Gefahr die neue Nutzung fest, zum Beispiel Park in der Flusszone. Die Gebäudefläche dort ist 0.
6. **Grün-Bilanz.** Grünfläche und Biomasse heute gegen den Plan, aus den Layern `land_cover` und `biomass`.

Fertig ist der Plan, wenn jede Wohnfläche einen Beleg mit Zonenanteil 0 hat, die Einwohner zusammen 860.025 ergeben und ein Befehl alles neu baut.

## Aufgabe 2: Daten

- Du bist der Ansprechpartner für alles in `data/`.
- Toolkit-Aufrufe laufen nur über Johannes' Konto, damit es ein einziges Protokoll gibt. Schreib auf, was du brauchst (Werkzeug, Flächen, Layer), und gib es Johannes. Seine Sitzung führt den Aufruf aus und legt Datei und Beleg ins Repo.
- Die Datenversion ist `2026-12-02b`. Ändert sie sich, müssen alle zitierten Zahlen neu gezogen werden.
- Offen sind die Gebäudehöhen (`building_height_100m`). Der Export hängt bei PangeAI.

## Aufgabe 3: die vier Systeme rechnen (21:00 bis 02:00)

Für jedes System entstehen Standorte als GeoJSON in `systems/`, die Zahlen dazu im Register `data/numbers.json` und ein Skript, das alles neu rechnet.

| System | Der Brief verlangt | Eingaben | Rechnung | Datei |
|---|---|---|---|---|
| Strom | „Sun, wind and the grid, sized for the hottest projected cooling demand“ | Kühlgradtage 2041 bis 2060, Einwohner, Gebäudefläche, Solarertrag, Windleistung, 18 Umspannwerke, 117 Leitungen | Bedarf: Kühlgradtage mit einer zitierten Formel in Strom umrechnen. Angebot: Dachfläche mal Solarertrag, dazu Wind auf den besten Zellen außerhalb der Zonen und nicht auf Grün. Umspannwerke in Zonen finden. | `systems/energy.geojson` |
| Verkehr | „Transit and roads where people actually live“ | Einwohner nach dem Umzug, Straßen, Bahn, Netzprüfung | Zielpunkte mit Einwohnerzahl und mögliche Querungen über das alte Flussbett mit Wassertiefe an Elias geben. Sein Netzmodell wählt die Linien. Danach den Anteil der Einwohner im Umkreis von 400 m einer Linie rechnen. | `systems/demand_points.geojson`, `systems/crossings.geojson` |
| Schatten | „Shade, trees and water where the heat lands“ | Gebäudefläche, Baumhöhe, Grün | Hitze liegt nur stadtweit vor. Ersatzgröße: dicht bebaut und wenig Bäume. Baumreihen entlang des Netzes durch diese Zellen. Baumanteil vorher und nachher. | `systems/shade.geojson` |
| Schutzräume | „Shelters and routes out on safe ground, close to the people who need them“ | Einwohner nach dem Umzug, sichere Zellen | Standorte außerhalb aller Zonen so wählen, dass jeder Einwohner in höchstens 500 m einen erreicht. Kapazität je Standort. | `systems/shelters.geojson` |

Die 400 m und 500 m sind Vorschläge. Jeder Standort wird am Ende mit `read_sites` belegt.

## Übergaben

- An Elias: `plan/districts.geojson` und `plan/freed_land.geojson` für den Twin, Zielpunkte und Querungen für das Netz.
- An Johannes: die Zahlen für Register, README und Film, dazu deine Wünsche für Toolkit-Aufrufe.

## Regeln

- Keine Zahl ohne Beleg. Eigene Rechnungen nennen Quelle und Rechenschritt.
- Jedes Ergebnis lässt sich mit einem Befehl neu bauen.
- Du arbeitest in `plan/` und `systems/`. Kleine Commits, vor jedem Push pullen.
- Wo die Daten nicht reichen, steht das dabei. Beispiel: Hitze gibt es nur in Zellen von etwa 28 km.

## Deine Zeiten

| Bis | Ergebnis |
|---|---|
| 18:00 | Abstimmung: Dateiformate mit Elias |
| 21:00 | Verbesserungen am Wohnungsplan geprüft |
| 02:00 | Vier Systeme mit Belegen im Repo |
| 10:00 | Zahlen, Locks und Datenversion nachgeprüft |

## Erste 30 Minuten

1. Repo klonen oder pullen.
2. `python3 -I scripts/build_plan.py` laufen lassen und `plan/plan_meta.json` lesen.
3. Den Kopf von `scripts/build_plan.py` lesen. Dort stehen die Regeln des Plans.
4. Die zehn weitesten Umzüge in `plan/moves.json` ansehen.
