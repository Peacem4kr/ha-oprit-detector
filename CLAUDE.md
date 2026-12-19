# ha-oprit-detector

- Eerst alles in HA test (192.168.1.34) laten werken, pas daarna naar PROD.
- Deze repo is openbaar (nodig voor de add-on store): geen tokens, wachtwoorden of persoonlijke gegevens erin.
- Integratie bijwerken in HA test: kopieer `custom_components/oprit_detect` naar `\\192.168.1.34\config\custom_components\` en herlaad de integratie.
- Probleem: eigen grijze en zwarte auto worden soms gemist (camera achter glas, weerkaatsing 's nachts). Oplossing: model bijtrainen met de trainer en de teller stabieler maken.
- Melding moet snel komen (seconden, geen minuten).
