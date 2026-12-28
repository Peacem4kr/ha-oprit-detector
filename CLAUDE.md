# ha-oprit-detector

- Eerst alles in HA test (192.168.1.34) laten werken, pas daarna naar PROD (192.168.1.54).
- PROD draait sinds 28/12: add-on + integratie (camera `camera.m3204_1`) + automation "Bezoek toegekomen" (badge "Bezoek" op Mushroom). Trainen alleen in HA test; een nieuw model upload je in beide trainers.
- Deze repo is openbaar (nodig voor de add-on store): geen tokens, wachtwoorden of persoonlijke gegevens erin.
- Integratie bijwerken in HA test: kopieer `custom_components/oprit_detect` naar `\\192.168.1.34\config\custom_components\` en herstart HA (herladen laadt geen nieuwe Python-code).
- Eigen grijze en zwarte auto werden gemist (camera achter glas, weerkaatsing 's nachts). Aanpak: model bijtrainen (`training/`), oude trainingsfoto's altijd bewaren.
- Gebruik: automation staat alleen aan bij "bezoek verwacht"; melding bij elke bevestigde stijging van het aantal.
- Melding moet snel komen (seconden, geen minuten).
