# Füllt den Tier-Zwischenspeicher vorab für alle Rasterzellen, die Portugal berühren.

from app import db, region
from app.wildlife import gbif

CHUNK = 60


def land_cells():
    return gbif.zone_cells(region.land_geometry())


def run():
    db.init()
    cells = land_cells()
    print('Zellen mit Land:', len(cells))
    while True:
        known = gbif._cached(cells)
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
