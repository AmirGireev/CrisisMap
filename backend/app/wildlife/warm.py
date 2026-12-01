# Füllt den Tier-Zwischenspeicher vorab für alle Quadrate, die ein Schutzgebiet berühren.
from app import db
from app.wildlife import gbif, habitat

CHUNK = 60


def run():
    db.init()
    cells = habitat.target_cells()
    if not cells:
        print('Keine Natura-2000-Datei gefunden, siehe app.wildlife.prepare_natura.')
        return 0
    print('Quadrate an Schutzgebieten:', len(cells))
    while True:
        known = gbif.cached_many(cells)
        missing = [c for c in cells if c not in known]
        print(f'Fertig: {len(known)} von {len(cells)}')
        if not missing:
            break
        got = gbif.fetch_cells(missing[:CHUNK], max_fetch=CHUNK)
        if not any(got.values()):
            print('Abbruch: GBIF antwortet nicht, später noch einmal starten.')
            break
    return len(cells)


if __name__ == '__main__':
    run()
