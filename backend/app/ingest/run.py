# Holt alle Datenquellen und speichert die Ereignisse in der Datenbank.
from dotenv import load_dotenv

from app import db
from app.ingest import firms, storms, usgs

load_dotenv()


def run():
    db.init()
    counts = {}
    for src in (usgs, firms, storms):
        name = src.__name__.rsplit('.', 1)[-1]
        try:
            counts[name] = db.upsert(src.fetch())
        except Exception as e:
            counts[name] = None
            print('Fehler bei', name, '-', type(e).__name__, e)
    print('Gespeichert:', counts)
    return counts


if __name__ == '__main__':
    run()
