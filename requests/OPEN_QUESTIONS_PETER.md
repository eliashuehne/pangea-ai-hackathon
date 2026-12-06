# Offene Fragen und Toolkit-Anfragen von Peter an Johannes

Stand: Samstag, 05.12.2026, 19:15 PT. Alle Toolkit-Aufrufe laufen über Johannes' Konto. Hier stehen alle offenen Punkte aus Peters Arbeitspaketen an einer Stelle.

**So antwortest du:** Schreib unter den Punkt eine Zeile `Antwort:` (direkt in dieser Datei auf dem Branch `peter-open-questions`) oder kommentiere im PR mit der Nummer, zum Beispiel „K1: …“. Belege (call_id) bitte wie üblich in `data/calllog.jsonl` und die Dateien in `data/raw/`.

## K: Koordination (bitte zuerst)

Deine Sitzungen haben mehrere PRs mit „(Peter)“ geöffnet, für die Peters Sitzungen parallel arbeiten:

| Thema | PR von Johannes' Sitzung | PR von Peters Sitzung |
|---|---|---|
| Wohnungsplan | #11 `plan-v0e` (read_sites-Belege), #18 `housing-plan` (Plan-Prüfung) | Sitzung Wohnungsplan v1, PR folgt |
| Strom und Grün | #13 `systeme-strom-gruen` | #12 Strom, #15 Grün-Bilanz |
| Schatten | #7 `schatten` | zweite Version in der Sitzung Schatten und Schutzräume, PR folgt |
| Schutzräume | #16 `schutzraeume` | in der Sitzung Schatten und Schutzräume, PR folgt |

- **K1.** Welche Version wird je Thema weitergeführt? Vorschlag: Peter vergleicht je Thema beide Versionen bis zur Sync um 21:00 und schließt danach den PR, der nicht weitergeführt wird. Bis dahin baut keine Seite neue Arbeit auf die andere Version.
  Antwort:
- **K2.** Startet deine Sitzung weitere Pakete aus Peters Bereich (Verkehr, Daten)? Peters Sitzung Verkehr liefert Nachfragepunkte und Fluss-Querungen für Elias bis 21:00.
  Antwort:
- **K3.** Die Register-IDs in #7 heißen `shade.SH-…`, laut `twin/README.md` gilt `<city>.<area>.<subject>.<measure>`. Peters Sitzungen schreiben `valencia.<area>.…`. Welches Muster gilt für `data/numbers.d/`, und welche Felder erwartet `scripts/numbers.py` in einem Fragment?
  Antwort:

## T: Toolkit-Aufrufe

- **T1. Biomasse: Einheit (Grün-Bilanz, PR #15, wichtig).** Das Exportraster `28b471bd4bc88dc6` nennt für `biomass` „Mg C per cell“ (Aggregation `sum`), `data/layers.json` (`e4ed8844b6adfe00`) nennt „Mg C per hectare“. Bitte `read_sites` auf die Stadtgrenze `e39384d8b7900f24`, Layer `biomass`. Je nach Lesart sind es 29.228 oder 22.440 Mg C; die prozentuale Änderung hängt kaum daran, die absoluten Zahlen im Register schon.
  Antwort:
- **T2. Geräumte Flächen belegen (Grün-Bilanz, nach Plan v1).** `read_sites` auf `plan/freed_land.geojson`, Layer `land_cover`, `biomass`, `greenness`.
  Antwort:
- **T3. Stadtgrenze in voller Auflösung (Wohnungsplan und Grün-Bilanz).** `find_place` (`6d3ee25abd3381f0`) liefert nur eine Vorschau mit 125 Punkten. Die Rasterzellen ergeben so 14.747 ha statt der amtlichen 13.953 ha. Gibt es ein Werkzeug, das die Geometrie zu `e39384d8b7900f24` liefert?
  Antwort:
- **T4. Fluss-Querungen prüfen (Verkehr, wichtig für Elias).** `read_sites` auf die 18 Nord-Süd-Querungen in `systems/crossings.geojson` (Liste der ids in `requests/transit.md` auf dem Verkehrs-Branch), Layer `flood_river`, `flood_river_rp100`, `flood_river_rp10`, `flood_coast`. Falls `read_sites` keine Linien nimmt: der Punkt `zone_mid_lonlat` je Querung. Offene Frage dabei: In manchen 100-m-Zellen ist die 1-in-100- und 1-in-10-Tiefe größer als die 1-in-500-Tiefe (zum Beispiel `X-road-f2e0d767`, Pont de les Arts).
  Antwort:
- **T5. Schutzräume prüfen.** `save_shapes` und `read_sites` auf alle Features mit `kind == "shelter"` in `systems/shelters.geojson`, Layer `flood_river`, `flood_coast`, `liquefaction`, `landslide`, `wildfire`.
  Antwort:
- **T6. Hitzezellen belegen (Schatten).** `save_shapes` und `read_sites` auf die Features mit `kind == "hot_cell"` in `systems/shade.geojson`, Layer `built_surface`, `building_height_100m`, `land_cover`, `tree_height`, `greenness`, `population`. Hängt von K1 ab.
  Antwort:
- **T7. Wohnflächen prüfen (Wohnungsplan v1).** `read_sites` auf alle Flächen in `plan/districts.geojson`, sobald Plan v1 im PR steht (Ziel 20:30), Layer `flood_river`, `flood_coast`, `liquefaction`, `landslide`, `wildfire`. Hängt von K1 ab, weil #11 schon Belege für v0e sammelt.
  Antwort:
- **T8. Straßen über die Stadtgrenze hinaus (optional).** `export_features`, kind `roads`, Begrenzungsrahmen der Stadt plus etwa 5 km. Die Fluchtwege aus dem Süden (Albufera) und dem Norden führen nur über Nachbargemeinden auf sicheren Grund.
  Antwort:

## P: Fragen an PangeAI (über Discord)

- **P1.** `street_heat` steht in `list_layers` als angekündigt. Wann ist es live? Es würde die Hitze-Ersatzgröße für Schatten ersetzen.
  Antwort:
- **P2.** Kann `export_features` Bahnhöfe oder Haltestellen für `e39384d8b7900f24` liefern? Ohne sie misst die 400-m-Erreichbarkeit den Abstand zur Linie, nicht zur Station.
  Antwort:
