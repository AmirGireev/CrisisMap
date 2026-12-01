# Gemeinsame Hilfen für alle Datenquellen: Ereignisse prüfen und Texte begrenzen.
import re

from pydantic import ValidationError

from app.schema import Event

_CONTROL = re.compile(r'[\x00-\x1f\x7f]')


def clean(value, limit=120):
    # Externe Texte: Steuerzeichen raus, Länge begrenzen
    return _CONTROL.sub(' ', str(value))[:limit].strip()


def build(**kw):
    # Gibt ein geprüftes Ereignis zurück oder None, wenn die Daten ungültig sind
    try:
        return Event(**kw)
    except ValidationError:
        return None
