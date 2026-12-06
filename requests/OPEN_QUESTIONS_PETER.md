# Offene Fragen und Toolkit-Anfragen von Peter an Johannes

Stand: Samstag, 05.12.2026, 19:15 PT, abgeglichen mit `main` 15b3930. Alle Toolkit-Aufrufe laufen über Johannes' Konto. Hier stehen alle offenen Punkte aus Peters Arbeitspaketen an einer Stelle. Neu seit 18:10: Abschnitt J mit den Befunden einer Jury-Nachprüfung; erledigte Punkte sind als „Erledigt“ oder „Überholt“ markiert. Neu: Abschnitt V mit Verbesserungen an den gemergten Modulen für Schatten und Schutzräume.

**So antwortest du:** Schreib unter den Punkt eine Zeile `Antwort:` (direkt in dieser Datei auf dem Branch `peter-open-questions`) oder kommentiere im PR mit der Nummer, zum Beispiel „J3: …“. Belege (call_id) bitte wie üblich in `data/calllog.jsonl` und die Dateien in `data/raw/`.

## J: Befunde der Jury-Nachprüfung (bitte zuerst)

Peters Orchestrator-Sitzung hat `main` so nachgeprüft, wie es die Jury tut (Stand 2f17170 und 91880b0, Seed `random.Random(20261205)`, 8 Stichproben je Bereich in 13 Bereichen). 94 von 94 Zahlen ließen sich aus dem Call-Log nachrechnen. Alle 1.804 Register-Einträge stimmen mit ihrer Quelle, jede call_id steht im Log, die Datenversion ist `2026-12-02b`. Die Locks halten: 128 Bezirke, Summe 860.025, zone_share 0 für alle fünf vergleichbaren Gefahren in 12 `read_sites`-Calls. Offen sind Stellen, an denen Text oder Zwilling etwas anderes zeigen als das Register:

- **J1. Bonus: Zahl der Funde.** `README.md` Zeile 74 sagt „It reports 10 finds“. Seit #48 zählt `data/bonus/valencia/finds.geojson` 15 Funde, und `scripts/bonus/README.md` sagt ebenfalls 15.
  Antwort:
- **J2. Bonus: Rundung.** `scripts/bonus/README.md` nennt F05 mit 7,0 m (Toolkit 7,054, also 7,1) und R07 mit 1,8 m (Toolkit 1,746, also 1,7). Ursache ist doppeltes Runden. Der Wert muss einmal aus dem Rohwert gerundet werden.
  Antwort:
- **J3. Zwilling: fehlende Register-ID und veraltetes Register.** Die Tour nutzt `valencia.network.crossings.count`; die ID fehlt im Register auf `main` (geprüft an 15b3930), im Flug stünde „receipt missing“. Das Register auf dem Branch `twin` ist älter als `main`: 356 statt 354 Schutzräume, frei werdende Fläche 40,3 statt 40,35 km². `twin` braucht einen Merge von `main` und den Netz-Eintrag.
  Antwort:
- **J4. Smart: Schutzräume ohne Standort-Beleg.** Auf `main` haben 302 von 354 Schutzräumen einen `read_sites`-Receipt (278 von 330 Bestandsgebäuden, 24 von 24 Neubauten). Die Texte in `data/numbers.d/shelters.json` sagen „0 means every shelter lies outside“. Entweder die 52 übrigen Bestandsgebäude belegen oder den Text auf die belegten Standorte beschränken. Außerdem ist `floor_area_needed_m2` mit Pythons `round` gerechnet (Halbe auf gerade Zahl), zum Beispiel 136 statt 137.
  Antwort:
- **J5. Smart: Strom-Standorte ohne Beleg.** Die 12 Freiflächen-PV-Anlagen (`ground_pv`, GS-01 bis GS-12) haben call_ids ihrer Eingaben, aber keinen `read_sites`-Receipt am Standort; die Windzelle WC-02 hat ihren Receipt beim Neulauf auf v0e verloren. Bitte `read_sites` auf diese 13 Standorte, Layer `solar_pvout`, `wind_speed_100m`, `flood_river`, `flood_coast`, `wildfire`.
  Antwort:
- **J6. Sustainable: frei werdende Fläche zweimal und mit verschiedenen Nutzungen.** Im Register stehen `valencia.plan.freed_land.area_km2` mit 40,35 km² (ganze 100-m-Zellen) und `valencia.green.freed_land.area_ha` mit 3.768,1 ha („inside Valencia“; der Text nennt noch `valencia_housing_v0`). Beide Texte müssen sagen, wie sie messen, oder eine Zahl fällt weg. Zwilling und Tour zeigen die Nutzungen der Fläche aus Plan v0, die Biomassebilanz rechnet mit anderen. Der Text der Grün-Einträge gehört zu Peters Grün-Bilanz, die Anzeige zum Zwilling.
  Antwort:
- **J7. Hazard-proof: Randfall ohne Register.** `data/README.md` nennt 123 Zellen und 27.042 Einwohner am Zonenrand; beide Zahlen stehen nicht im Register.
  Antwort:
- **J8. Zwilling: Worst-Case-Schalter fehlen.** Für Erdbeben/Verflüssigung und Hangrutsch gibt es keinen Schalter. Die Regel verlangt, dass sich jeder Worst Case einschalten lässt. In Valencia leben 0 Einwohner in diesen Zonen. Vorschlag: ein Schalter, der die leere Zone mit ihrer Quelle zeigt.
  Antwort:

## V: Verbesserungen an Schatten und Schutzräumen auf `main`

Peters Sitzung hat ihre Vergleichsversion (#25, geschlossen) mit den gemergten Modulen verglichen. Ergebnis: Die Versionen auf `main` sind bei Wirkung, Abdeckung und Belegen besser und bleiben. Sie haben aber Stellen, die eine Nachprüfung der Jury treffen kann. V1 und V2 sind an `main` 1ca4636 nachgeprüft, V3 bis V6 stammen aus dem Vergleich. Die Module gehören deinen Branches `schatten` und `schutzraeume`, deshalb ändert Peters Seite sie nicht.

- **V1. Schutzräume: Kapazität ist als Bedarf definiert (wichtig).** In `systems/shelters.geojson` ist bei allen 354 Standorten `capacity_people` gleich `residents_served`, zusammen 860.025. Der Text von `valencia.shelters.capacity.persons` („one for every resident of each catchment“) ist damit per Definition wahr. Die Standorte selbst haben 1.966.730 m² Geschossfläche (`building_floor_area_m2`), gebraucht werden 3.010.088 m² (`floor_area_needed_m2`), also 65 %. Der Rest kommt aus Gebäuden in 100 m (`floor_area_nearby_m2`). Vorschlag: zwei Zahlen getrennt ausweisen, die Plätze im Standort selbst und die Plätze mit den Nachbargebäuden, und den Text entsprechend fassen. Die Vergleichsversion nennt als Untergrenze nur das Erdgeschoss: 128.755 Plätze bei 3,5 m², 100.142 bei 4,5 m².
  Antwort:
- **V2. Schatten: Text passt nicht zum Lauf (wichtig).** `systems/shade_config.json` nennt in `plant_mode_why` Netz-Zahlen (61,5 km, 144.952 beschattete Einwohner). `systems/shade_meta.json` meldet aber `plant_mode` `streets` und `street_m_on_network` 0, weil `network/edges.geojson` auf `main` fehlt. Entweder den Text an den Lauf anpassen oder nach dem Merge des Netzes (#32) neu laufen lassen.
  Antwort:
- **V3. Schatten: Baumzahl fehlt.** Die Baumreihen haben Länge und Kronenfläche, aber keine Zahl der Bäume. Vorschlag: Zahl aus der gepflanzten Straßenlänge und einem zitierten Pflanzabstand. Die Vergleichsversion kommt mit 7,62 m Abstand auf 22.366 Bäume; die Quelle für den Abstand muss in der Config stehen.
  Antwort:
- **V4. Schutzräume: Abdeckung aufschlüsseln.** Die 100 % in 500 m setzen sich aus Wegen über Straßen, Luftlinie bis 150 m und 24 Neubauten zusammen, die 17.660 Einwohner versorgen. Vorschlag: die drei Anteile getrennt ausweisen. Dazu: `line_safe` prüft nur das 100-m-Raster, nicht das 50-m-Flutraster `b208de52e1b9ee72`; 111 von 330 Gebäuden haben eine angenommene Geschosszahl, Gebäude mit bekannter Geschosszahl sollten Vorrang haben.
  Antwort:
- **V5. Fluchtwege aus jeder Zonenzelle.** Mittlere Wege auf sicheren Grund über alle Straßen einschließlich `motorway` und `trunk` laut Vergleichsversion: Fluss 1.153 m, Küste 1.901 m, Waldbrand 1.801 m. Netzteile, die nur über die Stadtgrenze hinaus einen Ausweg haben, als eigene Kennzahl führen (dazu T8).
  Antwort:
- **V6. Schatten: Empfindlichkeit der Schwellen.** Ausweisen, wie sich Hitzezellen und beschattete Einwohner ändern, wenn die Schwelle für beschattet bei 0,15 oder 0,25 statt 0,20 liegt, und wie viele dichte Zellen 2 bis 5 % Bäume haben und knapp herausfallen.
  Antwort:

## K: Koordination

- **K1.** Welche Version wird je Thema weitergeführt?
  Erledigt: Elias' Review-Sitzung hat am 5.12. zwischen 18:08 und 18:32 PT #7, #11 mit #18, #13 ohne Grün-Teil, #15, #16 und #21 gemergt, danach #27, #28, #31 und #37. #12 ist geschlossen, sein Bedarfsmodell kam mit #51 nach `main`. #23 (Plan v1) hat Peter geschlossen, #25 (Vergleichsversion Schatten und Schutzräume) ist geschlossen. Plan v0e ist die Abgabe.
- **K2.** Startet deine Sitzung weitere Pakete aus Peters Bereich (Verkehr, Daten)?
  Überholt: Verkehr ist mit #21 und #37 auf `main`.
- **K3.** Welches ID-Muster gilt für `data/numbers.d/`?
  Erledigt: Seit #14 folgen alle IDs `<city>.<area>.<subject>.<measure>`; das Register auf `main` hat 1.819 Einträge (15b3930).

## T: Toolkit-Aufrufe

- **T1. Biomasse: Einheit.**
  Erledigt: `read_sites` `e53002a64899f76c` auf `e39384d8b7900f24` meldet für `biomass` `mean` 29.228,36 bei `max` 43,08, also eine Summe. Es gilt „Mg C je Zelle“, die Stadt hat 29.228 Mg C. Die Grün-Bilanz liest heute aus diesem Call (#27).
- **T2. Geräumte Flächen belegen.** `read_sites` auf `plan/freed_land.geojson`, Layer `land_cover`, `biomass`, `greenness`.
  Stand 19:15: Plan v1 ist geschlossen. Die Anfrage gilt für die Fläche von Plan v0e auf `main`, falls die Grün-Bilanz sie noch braucht.
  Antwort:
- **T3. Stadtgrenze in voller Auflösung.** `find_place` (`6d3ee25abd3381f0`) liefert nur eine Vorschau mit 125 Punkten; die Rasterzellen ergeben 14.747 ha statt 13.953 ha.
  Stand 19:15: `e53002a64899f76c` meldet `area_m2` 139.534.001, also 13.953 ha; #14 hat `data/boundary.geojson` nach `main` gebracht. Offen nur, falls die Grenze dort noch die Vorschau ist.
  Antwort:
- **T4. Fluss-Querungen prüfen.** `read_sites` auf die 18 Nord-Süd-Querungen in `systems/crossings.geojson`.
  Stand 19:15: Das Netzmodell (`network/crossings.geojson`, Branch `netzmodell`) hat 18 gewählte Querungen mit `read_sites`-Beleg. Vorschlag: Der Zwilling zeigt diese, und T4 gilt nur noch für Querungen, die das Netz nicht belegt hat. Offen bleibt die Frage, warum in manchen 100-m-Zellen die 1-in-100- und 1-in-10-Tiefe größer ist als die 1-in-500-Tiefe (zum Beispiel `X-road-f2e0d767`, Pont de les Arts).
  Antwort:
- **T5. Schutzräume prüfen.**
  Überholt: #28 hat die Schutzraum-Belege gebaut. Rest siehe J4.
- **T6. Hitzezellen belegen (Schatten).**
  Überholt: #31 hat die Schatten-Belege gebaut; auf `main` haben alle 50 Hitzeinseln, 48 Baumreihen und 8 Feuchtgebiete einen Receipt.
- **T7. Wohnflächen prüfen (Wohnungsplan v1).**
  Entfällt: #23 ist geschlossen; Plan v0e ist mit 12 `read_sites`-Calls für alle 128 Bezirke belegt.
- **T8. Straßen über die Stadtgrenze hinaus (optional).** `export_features`, kind `roads`, Begrenzungsrahmen der Stadt plus etwa 5 km. Die Fluchtwege aus dem Süden (Albufera) und dem Norden führen nur über Nachbargemeinden auf sicheren Grund.
  Antwort:

## P: Fragen an PangeAI (über Discord)

- **P1.** `street_heat` steht in `list_layers` als angekündigt. Wann ist es live? Es würde die Hitze-Ersatzgröße für Schatten ersetzen.
  Antwort:
- **P2.** Kann `export_features` Bahnhöfe oder Haltestellen für `e39384d8b7900f24` liefern? Ohne sie misst die 400-m-Erreichbarkeit den Abstand zur Linie, nicht zur Station.
  Antwort:
