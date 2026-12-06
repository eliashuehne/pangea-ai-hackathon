# Drehbuch: Film und Flug durch den Twin

Valencia mit „The Living City“. Stand: Samstag, 05.12.2026, 17:40 Ortszeit. Die englischen Texte sind die Bildtexte und Sprechsätze. Sie sagen nur, was zu sehen und was belegt ist. Eine Angabe in eckigen Klammern fehlt noch; ohne Beleg entfällt der Satz.

**Platzhalter bis 02:00.** Johannes hat um 21:5x Plan v0f beschlossen: keine Zuzüge südlich des Turia-Kanals und keine auf Hafenflächen. Ob v0f oder v0e gilt, entscheidet der Lead Daten und Netz um 02:00. Bis dahin stehen Zahlen aus Plan und Netz als `{Register-ID}`. Der Wert dahinter ist der heutige Stand von v0e auf `main` und dient nur der Orientierung. Vor der Aufnahme wird jeder Platzhalter aus dem Register gefüllt.

## Zahlen mit Beleg

- 860.025 Einwohner; in den Zonen heute: Fluss 83.230, Küste 13.808, Waldbrand 33.610 (`check_city` `9924905561477caa`).
- Rund 111.000 Einwohner wohnen heute in mindestens einer Zone (eigene Rechnung, `scripts/grid_stats.py` auf `6b9539797ece4388`).
- Umzüge `{valencia.plan.moves.residents}` (v0e: 169.936), mittlere Weite `{valencia.plan.moves.mean_distance_m}` (v0e: 1.798 m), längster Umzug `{valencia.plan.moves.max_distance_m}` (v0e: 16.479 m).
- Dichte: Zuzüge füllen eine Zelle nur bis `{valencia.plan.density.cap_per_ha}` Einwohner je Hektar (v0e: 313,5). Ein Zehntel der bewohnten Zellen ist heute dichter als dieser Wert. `{valencia.plan.cells_above_cap_today.count}` Zellen liegen schon heute darüber (v0e: 924); sie behalten ihre Bewohner und bekommen niemanden dazu. Deshalb liegen `{valencia.plan.districts_above_cap.count}` Bezirke über dem Wert (v0e: 20).
- Einwohner in einer gezählten Zone nach dem Plan: `{valencia.plan.any_zone.residents}` (v0e: 0).
- Zwei Teile mit 355.624 und 312.692 Einwohnern, wenn die Straßen in den Zonen gesperrt sind (eigene Rechnung, `scripts/network_check.py`).
- Altes Flussbett 3,01 m tief an der Ciutat de les Arts i les Ciències (`read_sites` `ef05635ff47b6ea2`, `9d918270b8249ce8`).
- Netz: `{valencia.network.crossings.count}` gehärtete Querungen über Gefahrenzonen (v0e: 18), davon `{valencia.network.crossings.old_riverbed_count}` über das alte Flussbett (v0e: 6), 3 über den Turia-Kanal, 2 in der flachen Flusszone, 6 an der Küste am Hafen und 1 in der Waldbrandzone bei Pinedo. Alle 18 sind mit `read_sites` belegt, zum Beispiel X4 Pont del Regne de València mit 6,42 m Wassertiefe (`2026-12-05-netzmodell.md`).
- Wachstumsmodell (Lead Daten und Netz über die Orchestrierung, PR #32): Vor der Flut quert das gewachsene Netz die Flusszone `{valencia.growth.strike_before.crossings_river.count}`-mal (v0e: 35), danach `{valencia.growth.strike_after.crossings_river.count}`-mal (Register: 16, je nach Startwert 12 bis 16), und wer heute angebunden ist, bleibt verbunden. Wie viele dieser Querungen über das alte Flussbett führen, hängt vom Startwert ab (4 bis 6). Die Zahl 6 gehört deshalb nur zum Netzmodell und nie zum Wachstumsmodell.
- Nach dem Plan verbindet das Netz `{valencia.network.connected_residents.all_share_pct}` % aller Einwohner (v0e: 99,51). 16 Bezirke mit 4.335 Einwohnern (Netznotiz, ohne eigene Register-ID) sind schon heute nicht an das Straßennetz der Stadt angebunden; nur für die heute angebundenen Bezirke gilt, dass keiner abgeschnitten wird.
- Veranstaltungsort 144 Townsend St, San Francisco: Verflüssigungsklasse „high“, Anteil in der Verflüssigungszone 1; Erdbeben 0,41 g auf Fels bei 475 Jahren Wiederkehr; Flusstiefe 0 m, keine Küstenzone (`read_sites` `dca5dee6abeb0b7d`, Register `data/numbers.d/venue.json`, Branch `plan-v0e`).
- Leitstand der Metro: Valencia Plaza vom 18.11.2024 und 13.03.2025. Das ist eine Quelle, kein Toolkit-Beleg, und gehört mit Link ins README.
- Grenze der Daten: València Sud, der Standort des 2024 zerstörten Leitstands, liegt in keiner Zone des Toolkits. Die Flusstiefe ist dort 0 bei 100 und bei 500 Jahren Wiederkehr, alle Zonenanteile sind 0, das Gelände liegt auf 22 m (`read_sites` `155a288d6e32dd58`). Das Toolkit modelliert Flussfluten nur für Einzugsgebiete ab 500 km2, die kleinen Flussläufe der Flut von 2024 also nicht. Twin und Film zeigen den Leitstand deshalb nicht in einer Gefahrenzone, und die Texte trennen die Flut von 2024 vom Worst Case des Toolkits.

## Was noch fehlt


## Film: 60 Sekunden

Ersetzt seit 05.12., 22:26. Johannes hat den Film in der Sitzung „Mycelium city planning 1min video“ neu geplant. Maßgeblich ist die Shotliste `_agent/notizen/2026-12-05-film-shotliste.md`; diese Sitzung verantwortet den Film. Die Regeln zur Aufnahme oben gelten weiter.

## Flug durch den Twin: 3 Minuten, live

Eine Person fliegt, eine spricht. Jede Szene liegt auf einer Taste.

| Zeit | Taste | Bild | Sprechsatz |
|---|---|---|---|
| 0:00 bis 0:20 | 1 | San Francisco, Markierung am Veranstaltungsort, Zone eingeblendet | We are at 144 Townsend Street in San Francisco. In PangeAI's data this building stands on ground with high liquefaction susceptibility and lies in the liquefaction zone. The 475-year earthquake reaches 0.41 g on rock here. Our project is about Valencia, where a flood in October 2024 shut down the whole metro. |
| 0:20 bis 0:50 | 2 | Flug nach Valencia. Flussflut an, Zähler je Gefahr, die Stadt zerfällt. | Valencia has 860,025 residents. In the worst cases, 83,230 of them live in the river flood zone, 13,808 in the coastal flood zone and 33,610 in the wildfire zone. The old riverbed floods 3 metres deep. If the streets inside these zones are closed, the city splits into a northern part with 51 percent of the residents on safe land and a southern part with 45 percent. The flood of 2024 is not in this data: it came down small ravines, and the toolkit models river floods only for catchments of 500 square kilometres or more. At the site of the destroyed control room the toolkit shows no hazard. |
| 0:50 bis 1:25 | 3 | Der Plan: Zonen leeren sich und werden grün, Viertel verdichten sich. Klick auf ein Viertel. | In our plan nobody lives in a hazard zone and nobody leaves Valencia. {valencia.plan.moves.residents} residents move to safe land that is already built on, {valencia.plan.moves.mean_distance_m} metres on average. People who move fill a cell only up to {valencia.plan.density.cap_per_ha} residents per hectare. A tenth of Valencia's populated cells is denser than that today. Cells that are already denser keep their residents and take nobody new. The cleared land becomes parkland. Each district shows a zone share of zero and the receipt for it. |
| 1:25 bis 2:10 | 4 | Das Netz wächst. Querungen leuchten, Schutzräume an den Knoten. | The street network is designed with a rule from biology. In 2010, researchers fed a slime mould at points arranged like the cities around Tokyo, and it grew a network similar to Tokyo's rail system. We ran the same growth rule on Valencia's streets, with residents as the food and the hazard zones as blocked ground. Before the flood, the grown network crosses the river zone {valencia.growth.strike_before.crossings_river.count} times. With the zone flooded, it keeps {valencia.growth.strike_after.crossings_river.count} crossings, and everyone who is connected today stays connected. The plan hardens {valencia.network.crossings.count} crossings above the flood level, {valencia.network.crossings.old_riverbed_count} of them over the old riverbed. Tram lines, tree rows, power cables and the routes to the shelters follow this network. |
| 2:10 bis 2:35 | 5 | Solar- und Windstandorte, ein Fund des Satellitenmodells | The power supply is sized for the cooling demand of 2041 to 2060. Solar and wind sites are on the cells with the highest yield outside the zones. Our own model detects buildings and parks inside the zones from satellite images. Ten finds are documented in the repo. |
| 2:35 bis 3:00 | 6 | Alle Worst Cases zugleich, zwei Zahlen | All worst cases are now switched on together. {valencia.plan.any_zone.residents} residents live in a hazard zone. The network connects {valencia.network.connected_residents.all_share_pct} percent of the residents. The other 4,335 residents live in 16 districts that are not connected to the city's street network today either. Every number on screen links to its receipt. |

## Ausweichfassungen

- **Das Wachstumsmodell wird nicht gebaut** (Entscheidung um 02:00): Dann hat keine Wachstumsregel das Netz erzeugt, und die Sätze über den Schleimpilz entfallen in Film und Flug. Der Hook des Films wird die Metro. Clip 2 heißt dann: The network connects every district by the shortest routes outside the hazard zones.
- **Ein Zähler steht nicht auf null:** Dann nennt ihr die echte Zahl und den Grund.
