# Lädt die Straßen-Kacheln für ganz Portugal vorab herunter (einmalig, dauert lange).
import math
import time

from shapely.geometry import box

from app import region
from app.routing import graph


def land_tiles():
    land = region.land_geometry()
    w, s, e, n = region.BBOX_LAND
    return [(ix, iy)
            for ix in range(math.floor(w / graph.TILE), math.floor(e / graph.TILE) + 1)
            for iy in range(math.floor(s / graph.TILE), math.floor(n / graph.TILE) + 1)
            if box(ix * graph.TILE, iy * graph.TILE, (ix + 1) * graph.TILE,
                   (iy + 1) * graph.TILE).intersects(land)]


def run():
    tiles = land_tiles()
    todo = [t for t in tiles if not graph.tile_ready(t)]
    print(f'Kacheln mit Land: {len(tiles)}, noch zu laden: {len(todo)}')
    for i, t in enumerate(todo, 1):
        start = time.time()
        try:
            graph._build_tile(t)
            print(f'[{i}/{len(todo)}] Kachel {t} fertig in {time.time() - start:.0f} s', flush=True)
        except Exception as e:
            print(f'[{i}/{len(todo)}] Kachel {t} Fehler: {type(e).__name__}', flush=True)
    return len(todo)


if __name__ == '__main__':
    run()
