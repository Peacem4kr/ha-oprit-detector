"""Losse test van de tellogica:  python tests/test_teller.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "custom_components" / "oprit_detect"))
from teller import Teller


def run(start, counts, step=1.0):
    """Eén scan per `step` seconden; een scan kan ook (aantal, seconden) zijn."""
    t = Teller(start)
    events = []
    now = 0.0
    for c in counts:
        if isinstance(c, tuple):
            c, now = c
        else:
            now += step
        u = t.update(c, now)
        if u.aankomst:
            events.append((u.vorige, c))
    return events, t.reference


CASES = [
    # (beschrijving, start, scans, verwachte meldingen (van, naar), eindreferentie)
    ("bezoek rijdt op: eerst nog op straat, dan op de oprit", 1, [1, 1, 2, 2, 2], [(1, 2)], 2),
    ("auto rijdt voorbij op straat", 2, [2, 2, 2, 2], [], 2),
    ("model ziet één keer een auto te veel", 1, [1, 2, 1, 1], [], 1),
    ("model mist één keer een eigen auto", 2, [2, 1, 2, 2], [], 2),
    ("eigen auto twee keer gemist, daarna weer gezien: geen melding meer", 2, [1, 1, 2, 2], [], 2),
    ("twee bezoekers na elkaar", 1, [2, 2, 3, 3], [(1, 2), (2, 3)], 3),
    ("eerste scan zonder referentie", None, [2, 2, 3, 3], [(2, 3)], 3),
    ("bezoek vertrekt (na 2 minuten bevestigd)", 3, [2, (2, 130)], [], 2),
    ("bezoek vertrekt, nog geen 2 minuten", 3, [2, 2, 2], [], 3),
    # Licht binnen aan (28/12 18:40): weerkaatsing verbergt de auto's een minuut,
    # een persoon in de weerkaatsing telt even als auto, daarna is alles terug.
    ("weerkaatsing in het raam", 2, [0, 0, 0, 1, 0, 1, 1, 0, (2, 80), 2], [], 2),
    ("auto vertrekt en later komt bezoek", 2, [1, (1, 125), (2, 400), (2, 401)], [(1, 2)], 2),
]

ok = True
for desc, start, counts, want_events, want_ref in CASES:
    events, ref = run(start, counts)
    good = events == want_events and ref == want_ref
    ok &= good
    print(("OK  " if good else "FOUT"), desc, "->", events, "referentie", ref)
print("\nAlles in orde" if ok else "\nEr zijn fouten")
raise SystemExit(0 if ok else 1)
