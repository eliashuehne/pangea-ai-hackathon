# Toolkit-Anfragen: Strom

Erzeugt von `cd backend && python3 -m twin_api.systems.energy`. Bitte über Johannes' Konto ausführen; die call_ids landen in `data/calllog.jsonl`. Danach das Modul neu laufen lassen, es hängt die Belege selbst an.

## 1. read_sites: Windprüfungen

Jede Windprüfung hat einen Beleg.

## 2. Weitere Standorte ohne Beleg

wind_turbine: 1. Die Argumente schreibt `cd backend && python3 -m twin_api.systems.energy --requests <Datei>` (höchstens 50 Standorte je Aufruf).
