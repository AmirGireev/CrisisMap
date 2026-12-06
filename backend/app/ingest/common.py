# Gemeinsame Hilfen für alle Datenquellen: Ereignisse prüfen und Texte begrenzen.
import re

from pydantic import ValidationError

from app.schema import Event

_CONTROL = re.compile(r'[\x00-\x1f\x7f]')


def clean(value, limit=120):
    # Texte bereinigen
    return _CONTROL.sub(' ', str(value))[:limit].strip()


# Ungültige verwerfen
def build(**kw):
    try:
        return Event(**kw)
    except ValidationError:
        return None
