# Oprit detector (YOLO) – Home Assistant

Weet wanneer er een (extra) auto de oprit oprijdt, met de Axis-camera en een eigen herkenningsmodel.
Doel: melding als het verwachte bezoek aankomt (de automation wordt aangezet via het kaartje "bezoek verwacht").

## Onderdelen

| Map | Wat | Waar in Home Assistant |
|---|---|---|
| `oprit-detector/` | Add-on: zoekt voertuigen in een foto (YOLO, poort 8099) + trainer | Add-on store (deze repo als repository toevoegen) |
| `custom_components/oprit_detect/` | Integratie: scant bij beweging, telt auto's in de opritzone, stuurt `oprit_detect_auto_aangekomen` | `/config/custom_components/oprit_detect/` |
| `www/oprit-zones-panel.js` | Paneel om de opritzone en straatzone te tekenen (`/oprit-zones`) | `/config/www/oprit-zones-panel.js` |

## Installeren

1. **Add-on:** Instellingen > Add-ons > Add-on store > drie puntjes > Repositories > URL van deze repo. Installeer en start **Oprit detector (YOLO)**. Controle: `http://<HA-ip>:8099/health`.
2. **Integratie:** kopieer `custom_components/oprit_detect` en `www/oprit-zones-panel.js` naar `/config` (bv. via Samba), herstart HA, voeg **Oprit detectie** toe met detector-URL `http://<HA-ip>:8099`.

## Hoe het telt

- De Axis-bewegingsdetectie bewaakt alleen de oprit (venster ingesteld in de camera).
- Bij beweging scant de integratie meteen (wachttijd instelbaar, nu 1 s) en daarna elke seconde, zolang er de laatste 5 s beweging was (max. 20 s).
- Alleen voertuigen met het midden in de opritzone tellen; de straatzone telt nooit.
- Twee kaders rond dezelfde auto (een kader ligt voor meer dan 70% in een ander) tellen maar één keer.
- Een hoger aantal telt pas als 2 scans na elkaar het zeggen, een lager aantal pas na 2 minuten. Bij een bevestigde stijging volgt het event `oprit_detect_auto_aangekomen`.
- Elke 5 minuten een controlescan als vangnet. Tellogica testen: `python tests/test_teller.py` en `python tests/test_zones.py`.

## Logboek (valse meldingen meten)

- Werkt altijd, ook als de automation uit staat: elke melding wordt bijgehouden alsof de automation aan stond.
- Elke melding en elke **tegengehouden melding** (stijging die de tweede scan niet bevestigde) komt in `/config/oprit_detect_logboek/logboek.csv` (tijd, van→naar, bron, scores), met een foto in `fotos/` met kaders rond de getelde auto's.
- Tellers in HA: **Oprit Meldingen** en **Oprit Tegengehouden meldingen** (totaal; per dag in de attributen).
- Bij een (tegengehouden) melding gaan **alle foto's van die scanreeks** (max. 25, zonder kaders) naar de trainer, met `_melding` of `_tegengehouden` in de naam. In de trainer vind je ze met de knoppen **Meldingen** en **Tegengehouden**. Zo komen oprijdende auto's en valse beelden in de training. Is de trainer niet bereikbaar, dan komen ze in `oprit_detect_logboek/training/`.
- Een auto telt pas vanaf 50% zekerheid (instelling `min_score`). Ziet het model in twee scans na elkaar iets tussen 20% en 50% in de zone, dan komt er geen melding maar gaan 5 foto's als `_twijfel` naar de trainer (knop **Twijfel**, hoogstens om het half uur).
- Een daling telt pas als ze 2 minuten blijft duren. Zo geeft een weerkaatsing in het raam (licht binnen aan) geen valse melding als de eigen auto's weer zichtbaar worden.
- Daarna de foto's nakijken: echte aankomst of vals? Test: `python tests/test_logboek.py`.

## Trainer (model bijtrainen)

Open `http://<HA-ip>:8099/trainer/`: foto's nemen (ook automatisch), kaders rond auto's tekenen, dataset als zip downloaden, getraind ONNX-model terug uploaden. Voorstel-kaders (auto's en personen) komen pas vanaf 25% zekerheid, zonder dubbele kaders rond dezelfde auto. De kaders staan ook op de kleine foto's (doorlopend = opgeslagen, stippellijn = voorstel); met **Keur voorstellen goed** sla je de voorstellen van alle aangevinkte foto's in één keer op. Meerdere foto's tegelijk verwijderen: vink ze aan (Shift-klik voor een hele reeks) en klik op **Verwijder aangevinkte**. Label personen als **people**: het model leert dan het verschil met een auto; personen tellen nooit mee.
Duid alleen auto's aan ("car").

Trainen op de eigen pc (NVIDIA-kaart), in de map `training`:

```powershell
cd training
uv run python prepare.py data/dataset.zip 20261219   # zip uit de trainer; laatste argument = testdag(en)
uv run python train.py                               # enkele minuten; maakt runs/oprit/weights/best.onnx
uv run python evaluate.py ../oprit-detector/yolo11s_visdrone.onnx runs/oprit/weights/best.onnx
```

Foto's en modellen blijven lokaal (niet in Git). Een goed model upload je in de trainer onder "Model uploaden".
