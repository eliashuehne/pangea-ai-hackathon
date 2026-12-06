# Team-Briefing: PangeAI-Challenge „Utopia vs the Earth“

Stand: Samstag, 05.12.2026, 17:30 Ortszeit. Die Stadt steht fest: Valencia. Die Rollen sind ein Vorschlag. Punkte und Stunden sind Schätzungen.

## 1. Ziel

Die meisten von 110 Punkten. Abgabe ist ein GitHub-Repo mit Code, Daten samt Stadtgrenze und Protokoll aller Toolkit-Aufrufe, Twin, Film von 60 Sekunden und README. Wir planen mit Sonntag, 06.12., 13:00; die Orga hat die Frist nicht bestätigt.

| Kategorie | Punkte | Unser Ziel |
|---|---|---|
| Hazard-proof | 30 | Null Einwohner und null Gebäudefläche in jeder gezählten Zone |
| Smart | 15 | Strom, Verkehr, Schatten und Schutzräume, jeder Standort mit Beleg |
| Sustainable | 15 | Solar und Wind an den besten Stellen, mehr Grün als heute |
| Flair | 40 | Ein flüssiger, schöner Twin und die eigene Idee |
| Bonus | +10 | Zehn sichere Funde des Satellitenmodells |

So wird geprüft: PangeAIs Agent Geoffrey liest das Repo mit. Die Jury rechnet fünf zufällige Zahlen nach. Bei der Vorführung fliegen wir drei Minuten durch den Twin und enden mit allen Worst Cases.

## 2. Ansatz

1. **Stadt:** Valencia, 860.025 Einwohner. Gezählte Zonen: Fluss 9,7 %, Küste 1,6 %, Waldbrand 3,9 % der Einwohner. Hitze gilt stadtweit und zählt bei Hazard-proof nicht.
2. **Grundplan:** Rund 111.000 Einwohner (13 %) wohnen heute in einer gezählten Zone. Sie ziehen auf sicheres, schon bebautes Land. Der Plan räumt jede Rasterzelle, die eine Zone berührt, und siedelt deshalb 169.936 Menschen um (20 %), im Mittel 1,8 km weit. Er ist mit dem Toolkit geprüft. Die geräumten Flächen werden grün. Alles außerhalb der Zonen bleibt stehen.
3. **Eigene Idee, „The Living City“:** Ein Netz wächst auf den heutigen Straßen wie im Schleimpilz-Versuch von 2010 und meidet die Zonen. In dem Versuch bildete ein Schleimpilz das Bahnnetz von Tokio nach. Unser Netz trägt Verkehr, Baumreihen, Strom und die Wege zu den Schutzräumen.
4. **Befund dazu:** Kappt man die Straßen in den Zonen, zerfällt Valencia entlang des alten Flussbetts in zwei Hälften: 355.624 Einwohner (51 %) im Norden und 312.692 (45 %) im Süden. Das Netz braucht deshalb wenige gehärtete Querungen über die Flusszone. Sie sind das Kernstück der Idee.
5. **Stufen:** Zuerst kürzeste sichere Wege. Das Wachstumsmodell kommt nur, wenn um 02:00 Zeit bleibt.
6. **Anlass in der Stadt:** Die Flut vom 29.10.2024 zerstörte den einzigen Leitstand der Metro. Die Südstrecke fuhr erst rund acht Monate später wieder. Der Standort des Leitstands liegt in keiner Zone des Toolkits, weil es die kleinen Flussläufe dieser Flut nicht modelliert. Diese Grenze nennen wir offen.
7. **Einstieg in den Pitch:** San Francisco. Nach einer ersten Schätzung liegt der Veranstaltungsort in der Verflüssigungszone. Vor der Nutzung brauchen wir dafür einen Beleg aus dem Toolkit.
8. **Bonusmodell:** Es ist für Valencia fertig, mit zehn belegten Funden.

## 3. Regeln, die Punkte kosten

- Eine erfundene Zahl setzt die Kategorie auf null. Zahlen kommen nur aus dem Register `data/numbers.json`, jede mit Beleg.
- Jede geplante Wohnfläche hat in jeder gezählten Zone den Anteil 0. Alle Wohnflächen zusammen ergeben 860.025 Einwohner.
- Der Twin muss sich öffnen und die Worst Cases abspielen, sonst wird er nicht bewertet.
- Die Jury sieht nur das Repo. Es muss für einen Agenten lesbar sein: README als Inhaltsverzeichnis, Flächen als GeoJSON, eigene Rechnungen mit einem Befehl wiederholbar. Anweisungen an den bewertenden Agenten kommen nicht hinein.
- Alle Toolkit-Aufrufe laufen über Johannes' Konto. Anfragen kommen als Datei ins Repo.
- Offen ansprechen: Das Flussmodell kennt vermutlich die Verlegung des Turia nach 1957 nicht.

## 4. Rollen (Vorschlag)

| Person | Übernimmt |
|---|---|
| Elias | Technische Leitung: Twin und Netzmodell. Er gibt klar umrissene Aufgaben an Johannes' Claude-Sitzungen und prüft deren Code. |
| Peter | Wohnungsplan, Daten und die Berechnung der Systeme (Strom, Verkehr, Schatten, Schutzräume). |
| Johannes | Rechenleistung und Produktion: Claude-Sitzungen für Toolkit-Aufrufe und Bonusmodell, Film, Vorführung, Texte, Zahlenregister, README, Orga. |

## 5. Was schon da ist

- Im Repo `eliashuehne/pangea-ai-hackathon`, Branch `main`: Basisdaten für Valencia, das Protokoll, der PangeAI-Zugang und die Netzprüfung.
- Der Wohnungsplan liegt vor und ist mit dem Toolkit geprüft. Das Bonusmodell ist fertig: zehn Funde und zehn Reserven, alle belegt.
- Es fehlen: die Gebäudehöhen. Der Export hängt bei PangeAI.

## 6. Zeitplan

Abstimmungen von zehn Minuten um 18:00, 21:00, 00:00, 07:00 und 10:00.

| Bis | Ergebnis |
|---|---|
| 18:00 | Rollen und Dateiformate stehen. |
| 21:00 | Der Wohnungsplan ist mit dem Toolkit geprüft. Der Twin zeigt die heutige Stadt und spielt die Worst Cases ab. Die Bonus-Funde sind belegt. |
| 02:00 | Alles für die 60 nachgeprüften Punkte liegt mit Belegen im Repo. Das Netz steht als kürzeste sichere Wege. Erste Probe mit Geoffrey. |
| 07:00 | Schlafen in Schichten. Eine Probeaufnahme des Films läuft. |
| 10:00 | Film, README und Schlusskontrolle. Zweite Probe mit Geoffrey um 09:00. |
| 12:30 | Die Vorführung ist dreimal geprobt. Abgabe vor 13:00. |

Wenn wir hinten liegen, fällt zuerst das Wachstumsmodell weg. Nie gestrichen werden Belege, Locks, das Abspielen der Worst Cases und der Film.

## 7. Offen

- Frist und Einreichungsweg bei der Orga.
- Fragen an PangeAI: wie aus dem Vergleich Punkte werden, ob Schutzbauten zählen, ob ein Konto für das Team reicht, ob Geoffrey ein privates Repo lesen kann.
- Der Beleg für die Lage des Veranstaltungsorts.
