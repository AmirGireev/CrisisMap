# Holt alle Datenquellen, speichert die Ereignisse und räumt abgelaufene auf.
from dotenv import load_dotenv

from app import db
from app.ingest import firms, gdacs, usgs
from app.routing import precompute

load_dotenv()


def run():
    db.init()
    counts = {}
    for src in (usgs, firms, gdacs):
        name = src.__name__.rsplit('.', 1)[-1]
        try:
            events = src.fetch()
            counts[name] = db.upsert(events)
            if hasattr(src, 'SOURCE'):
                # Quelle führt Meldungen als aktiv: was dort fehlt, verschwindet hier sofort
                db.sync_source(src.SOURCE, [e.id for e in events])
        except Exception as e:
            counts[name] = None
            print('Fehler bei', name, '-', type(e).__name__, e)
    counts['abgelaufen_entfernt'] = db.purge_expired()
    print('Gespeichert:', counts)
    db.save_result('ingest', counts)
    try:
        counts['warnungen'] = precompute.run()['state']
    except Exception as e:
        counts['warnungen'] = None
        print('Vorberechnung fehlgeschlagen -', type(e).__name__, e)
    return counts


if __name__ == '__main__':
    run()
