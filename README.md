# Oprit detector (YOLO) – Home Assistant add-on

Deze repository bevat de add-on **Oprit detector (YOLO)**. De add-on telt voertuigen in een foto met YOLO11s (model getraind op VisDrone: auto's van bovenaf) en geeft JSON terug op poort 8099.

## Installeren

1. Open in Home Assistant **Instellingen > Add-ons > Add-on store**.
2. Klik rechtsboven op de drie puntjes en kies **Repositories**.
3. Vul de URL van deze repository in.
4. Klik op **Toevoegen** en sluit het venster.
5. De add-on **Oprit detector (YOLO)** staat nu in de store. Installeer en start hem.

## Controleren

Open `http://<HA-ip>:8099/health`. De detector moet antwoorden.

## Integratie

De integratie `oprit_detect` staat in `/config/custom_components/oprit_detect`. Voeg hem toe via **Instellingen > Apparaten & diensten > Integratie toevoegen** met detector-URL `http://<HA-ip>:8099`.
