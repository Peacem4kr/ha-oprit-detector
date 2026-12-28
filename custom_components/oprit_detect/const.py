"""Constanten voor de Oprit-detectie integratie."""

DOMAIN = "oprit_detect"
PLATFORMS = ["sensor", "button", "number", "camera"]
# Gebeurtenis bij een extra auto (aantal hoger dan de referentie).
EVENT_ARRIVED = "oprit_detect_auto_aangekomen"

CONF_NAME = "name"
CONF_DETECTOR_URL = "detector_url"
CONF_CAMERA_ENTITY = "camera_entity"
CONF_MOTION_ENTITY = "motion_entity"
CONF_DELAY = "delay_seconds"
CONF_MIN_SCORE = "min_score"
CONF_ZONE = "zone"
CONF_EXCLUDE = "exclude_zone"
CONF_AUTO_REFERENCE = "auto_reference"
CONF_REFERENCE_INTERVAL = "reference_interval"
CONF_REFERENCE_IDLE = "reference_idle_minutes"

DEFAULT_NAME = "Oprit"
DEFAULT_DETECTOR_URL = "http://192.168.1.34:8099"
DEFAULT_DELAY = 0
DEFAULT_MIN_SCORE = 0.5
# Twijfel: een extra kader in de zone tussen deze score en min_score geeft geen
# melding, maar de foto's gaan wel naar de trainer (hoogstens om de TWIJFEL_PAUZE s).
# Een twijfel telt pas als twee scans na elkaar hem zien; er gaan dan
# hoogstens TWIJFEL_MAX_FOTOS foto's rond dat moment naar de trainer.
TWIJFEL_MIN_SCORE = 0.2
TWIJFEL_PAUZE = 1800
TWIJFEL_MAX_FOTOS = 5
# Zone in pixels van een foto van 1280x800. Andere maten worden omgerekend.
# Hele oprit, inclusief de parkeerplek linksonder.
DEFAULT_ZONE = "0,285 250,255 500,225 700,205 980,200 1050,800 0,800"
# De straat telt niet mee.
DEFAULT_EXCLUDE = (
    "0,175 200,150 400,128 600,108 850,90 980,0 1280,0 1280,235 "
    "980,200 700,205 500,225 250,255 0,285"
)
DEFAULT_REFERENCE_INTERVAL = 5
DEFAULT_REFERENCE_IDLE = 0

REF_WIDTH = 1280
REF_HEIGHT = 800
VEHICLE_LABELS = ("car", "van", "truck", "bus", "motor", "motorcycle")
# De detector krijgt een lage drempel en filtert niet zelf op de ingestelde waarde.
DETECTOR_MIN_SCORE = 0.05
DETECTOR_TIMEOUT = 30
IMAGE_TIMEOUT = 15
# Bevestigingsscan buiten een reeks (knop, referentiecontrole).
RISE_CONFIRM_DELAY = 1
# Een daling telt pas na teller.DROP_HOLD (120 s); de controlescan komt net daarna.
DROP_CONFIRM_DELAY = 125
# Reeks scans na beweging: elke BURST_INTERVAL seconden, zolang er de laatste
# BURST_LINGER seconden beweging was, hoogstens BURST_MAX seconden lang.
BURST_INTERVAL = 1.0
BURST_LINGER = 5.0
BURST_MAX = 20.0
# Hoogstens zoveel foto's van een reeks naar de trainer bij een (tegengehouden) melding.
TRAINING_MAX_FOTOS = 25
