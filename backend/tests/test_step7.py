# Tests für Straßen-Kacheln, Fluchtrouten, Orts-Warnungen und Rückzugsgebiete (ohne Internet).
import json
import time

import networkx as nx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Point, box, mapping

from app import db, services
from tests.conftest import make_event
from app.main import app
from app.routing import graph, places
from app.wildlife import prepare_natura, refuge

LAT, LON = 39.8, -8.0


# Kleines Straßennetz zum Testen: West-Ost-Straße durch den Ort V bei (-8.0, 39.8)
def make_prep(west=True, east=True, travel=300):
    G = nx.MultiDiGraph()
    G.graph['crs'] = 'epsg:4326'
    nodes = {'V': (-8.00, LAT)}
    if west:
        nodes.update({'W1': (-8.05, LAT), 'W2': (-8.10, LAT), 'W3': (-8.15, LAT)})
    if east:
        nodes.update({'E1': (-7.95, LAT), 'E2': (-7.90, LAT), 'E3': (-7.85, LAT)})
    ids = {n: i + 1 for i, n in enumerate(nodes)}
    for n, (x, y) in nodes.items():
        G.add_node(ids[n], x=x, y=y)
    chains = [['V', 'W1', 'W2', 'W3'] if west else [], ['V', 'E1', 'E2', 'E3'] if east else []]
    for chain in chains:
        for a, b in zip(chain, chain[1:]):
            G.add_edge(ids[a], ids[b], travel_time=travel)
            G.add_edge(ids[b], ids[a], travel_time=travel)
    arr = np.array(list(G.nodes))
    prep = {'G': G, 'ids': arr, 'xs': np.array([G.nodes[n]['x'] for n in arr]),
            'ys': np.array([G.nodes[n]['y'] for n in arr])}
    return prep, ids


def zones_east():
    # Feuer im Osten: jetzt bei E1, später bis über V hinaus
    return {0: box(-7.97, 39.78, -7.93, 39.82), 3: box(-7.97, 39.78, -7.88, 39.82),
            6: box(-8.02, 39.78, -7.80, 39.82), 12: box(-8.02, 39.78, -7.70, 39.82)}


# Route
def test_route_fuehrt_vom_feuer_weg():
    prep, ids = make_prep()
    r = graph._route(prep, (-8.0, LAT), zones_east())
    assert r['state'] == 'ok'
    xs = [c[0] for c in r['line']['coordinates']]
    assert xs[0] == -8.0 and xs[-1] < -8.0 and len(xs) >= 2
    assert r['minutes'] == 5.0
    assert r['slack_min'] == 360.0  # V wird erst nach 6 Stunden erreicht


def test_route_umgeht_gesperrte_knoten():
    prep, ids = make_prep()
    r = graph._route(prep, (-8.0, LAT), zones_east())
    assert all(x < -7.99 for x, _ in r['line']['coordinates'])


def test_sackgasse():
    prep, _ = make_prep(west=False)
    assert graph._route(prep, (-8.0, LAT), zones_east())['state'] == 'dead_end'


def test_zu_spaet_ist_sackgasse():
    # Straße nach Westen führt durch ein Gebiet, das nach 3 Stunden brennt, Fahrt dauert 4 Stunden
    prep, _ = make_prep(east=False, travel=4 * 3600)
    zones = {0: box(-8.01, 39.78, -7.99, 39.82), 3: box(-8.06, 39.78, -7.98, 39.82),
             6: box(-8.12, 39.78, -7.98, 39.82), 12: box(-8.12, 39.78, -7.98, 39.82)}
    assert graph._route(prep, (-8.0, LAT), zones)['state'] == 'dead_end'


def test_knapp_bei_wenig_puffer(monkeypatch):
    monkeypatch.setattr(graph, 'CUTOFF', 10 ** 6)
    prep, _ = make_prep(east=False, travel=3 * 3600 - 600)
    zones = {0: box(-7.5, 39.78, -7.4, 39.82), 3: box(-8.06, 39.78, -7.98, 39.82),
             6: box(-8.07, 39.78, -7.98, 39.82), 12: box(-8.07, 39.78, -7.98, 39.82)}
    r = graph._route(prep, (-8.0, LAT), zones)
    assert r['state'] == 'ok' and r['slack_min'] == 10.0
    assert places.status(r) == 'tight'


def test_ausserhalb_aller_zonen_ist_sicher():
    prep, _ = make_prep()
    assert graph._route(prep, (-8.14, LAT), zones_east())['state'] == 'safe'


def test_weit_weg_von_jeder_strasse():
    prep, _ = make_prep()
    assert graph._route(prep, (-8.0, 40.5), zones_east())['state'] == 'no_roads'


# Kacheln
def test_kacheln_um_eine_zone():
    t = graph.tiles_for((-8.2, 39.68, -7.99, 39.9))
    assert set(t) == {(ix, iy) for ix in (-34, -33, -32) for iy in (158, 159, 160)}


def test_kacheln_nur_festland():
    assert graph.tiles_for((-3.0, 40.0, -2.9, 40.1)) == []
    assert all(-39 <= ix <= -25 for ix, _ in graph.tiles_for((-12.0, 36.0, -5.0, 43.0)))


@pytest.fixture
def kacheln(tmp_path, monkeypatch):
    monkeypatch.setattr(graph, 'CACHE_DIR', str(tmp_path))
    monkeypatch.setattr(graph, '_queue', [])
    monkeypatch.setattr(graph, '_worker', None)
    monkeypatch.setattr(graph, '_errors', {})
    return tmp_path


def warte(bedingung, sek=5):
    ende = time.time() + sek
    while time.time() < ende:
        if bedingung():
            return True
        time.sleep(0.02)
    return False


def test_kacheln_werden_im_hintergrund_geladen(kacheln, monkeypatch):
    gebaut = []

    def fake(t):
        gebaut.append(t)
        open(graph.tile_path(t), 'w').close()
    monkeypatch.setattr(graph, '_build_tile', fake)
    assert graph.request_tiles([(1, 1), (2, 2)]) == [(1, 1), (2, 2)]
    assert warte(lambda: graph.tile_ready((2, 2)))
    assert gebaut == [(1, 1), (2, 2)]
    assert graph.request_tiles([(1, 1), (2, 2)]) == []
    assert warte(lambda: graph._worker is None)


def test_fehler_beim_laden_blockiert_nicht(kacheln, monkeypatch):
    def fake(t):
        raise RuntimeError('Server weg')
    monkeypatch.setattr(graph, '_build_tile', fake)
    assert graph.request_tiles([(1, 1)]) == [(1, 1)]
    assert warte(lambda: graph._worker is None and not graph._queue)
    assert graph._errors == {(1, 1): 'RuntimeError'}
    assert graph.request_tiles([(1, 1)]) == [(1, 1)]


def test_leere_kachel_gilt_als_fertig(kacheln):
    open(graph._empty_path((3, 3)), 'w').close()
    assert graph.tile_ready((3, 3))


# escape_route
def test_escape_ohne_feuer():
    assert graph.escape_route((LON, LAT), {}) == {'state': 'no_fire'}


def test_escape_waehrend_kacheln_fehlen(monkeypatch):
    monkeypatch.setattr(graph, 'request_tiles', lambda tiles: tiles[:2])
    r = graph.escape_route((LON, LAT), zones_east())
    assert r['state'] == 'preparing' and r['total'] >= 2 and r['ready'] == r['total'] - 2


def test_escape_mit_fertigen_kacheln(monkeypatch):
    prep, _ = make_prep()
    monkeypatch.setattr(graph, 'request_tiles', lambda tiles: [])
    monkeypatch.setattr(graph, '_prepare', lambda tiles: prep)
    assert graph.escape_route((-8.0, LAT), zones_east())['state'] == 'ok'
    monkeypatch.setattr(graph, '_prepare', lambda tiles: None)
    assert graph.escape_route((-8.0, LAT), zones_east())['state'] == 'no_roads'


# Orte
def test_orte_holen(monkeypatch):
    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return {'elements': [
                {'lat': 38.7, 'lon': -9.1, 'tags': {'name': 'Lisboa'}},
                {'lat': 40.4, 'lon': -3.7, 'tags': {'name': 'Madrid'}},
                {'lat': 39.0, 'lon': -8.0},
                {'lon': -8.0}]}
    monkeypatch.setattr(places.httpx, 'post', lambda *a, **k: R())
    out = places.fetch_places()
    assert [p['name'] for p in out] == ['Lisboa', '?']


def test_orte_werden_in_datei_gemerkt(tmp_path, monkeypatch):
    monkeypatch.setattr(places, 'PLACES_FILE', str(tmp_path / 'p.json'))
    places.get_places.cache_clear()
    calls = []
    monkeypatch.setattr(places, 'fetch_places', lambda: calls.append(1) or [{'name': 'A', 'lon': -8.0, 'lat': 39.8}])
    assert places.get_places()[0]['name'] == 'A'
    places.get_places.cache_clear()
    assert places.get_places()[0]['name'] == 'A' and len(calls) == 1
    places.get_places.cache_clear()


def test_status_regeln():
    assert places.status({'state': 'dead_end'}) == 'dead_end'
    assert places.status({'state': 'ok', 'slack_min': 10}) == 'tight'
    assert places.status({'state': 'ok', 'slack_min': 90}) == 'ok'
    assert places.status({'state': 'ok', 'slack_min': None}) == 'ok'
    assert places.status({'state': 'safe'}) == 'ok'
    assert places.status({'state': 'no_roads'}) == 'unknown'


def fake_orte(monkeypatch, antworten):
    orte = [{'name': n, 'lon': x, 'lat': LAT} for n, x in
            [('Nah', -7.95), ('Mitte', -8.02), ('Weit', -9.3), ('Fern', -8.1)]]
    monkeypatch.setattr(places, 'get_places', lambda: orte)
    monkeypatch.setattr(places.graph, 'request_tiles', lambda tiles: [])
    monkeypatch.setattr(places.graph, 'escape_route', antworten)


def test_orte_bewertung(monkeypatch):
    def antwort(start, zones, tiles=None, cutoff=None):
        # Nah: immer Sackgasse. Mitte: ok bis Stunde 3, bei Stunde 6 knapp, bei Stunde 12 Sackgasse
        if start[0] == -7.95:
            return {'state': 'dead_end'}
        n = len(zones)
        return {'state': 'ok', 'slack_min': 100} if n >= 3 else (
            {'state': 'ok', 'slack_min': 5} if n == 2 else {'state': 'dead_end'})
    fake_orte(monkeypatch, antwort)
    out = places.check_places(zones_east())
    assert out['state'] == 'ok'
    by = {p['name']: p for p in out['places']}
    assert 'Weit' not in by
    assert by['Nah']['status_now'] == 'dead_end' and by['Nah']['latest_departure_h'] is None
    assert by['Mitte']['by_hour'] == {0: 'ok', 3: 'ok', 6: 'tight', 12: 'dead_end'}
    assert by['Mitte']['latest_departure_h'] == 3
    assert [p['name'] for p in out['places']][0] == 'Nah'


def test_orte_begrenzung(monkeypatch):
    monkeypatch.setattr(places, 'MAX_PLACES', 1)
    fake_orte(monkeypatch, lambda s, z, t=None, c=None: {'state': 'dead_end'})
    assert len(places.check_places(zones_east())['places']) == 1


def test_orte_waehrend_kacheln_fehlen(monkeypatch):
    fake_orte(monkeypatch, lambda s, z, t=None, c=None: {'state': 'ok', 'slack_min': 99})
    monkeypatch.setattr(places.graph, 'request_tiles', lambda tiles: tiles[:1])
    out = places.check_places(zones_east())
    assert out['state'] == 'preparing' and out['places'] == []
    assert places.check_places({}) == {'state': 'no_fire', 'places': []}


# Rückzugsgebiete
def area(code, x0, y0, x1, y1):
    return {'code': code, 'name': 'Gebiet ' + code, 'geom': box(x0, y0, x1, y1)}


def test_rueckzug_waehlt_naechstes_sicheres_gebiet():
    origin = (-8.0, 39.8)
    danger = box(-7.95, 39.7, -7.5, 39.9)  # Zone im Osten
    areas = [area('ost', -7.6, 39.7, -7.4, 39.9),  # im Feuer
             area('nordost', -7.9, 40.5, -7.8, 40.6),  # in Zugrichtung (Bogen < 90 Grad)
             area('west_weit', -9.4, 39.7, -9.2, 39.9),
             area('west_nah', -8.6, 39.7, -8.5, 39.9)]
    r = refuge.nearest_refuge(origin, 90, danger, areas)
    assert r['code'] == 'west_nah' and r['estimate'] is True
    assert 200 < r['bearing_deg'] < 280 and 40 < r['distance_km'] < 70
    assert r['line']['coordinates'][0] == [-8.0, 39.8]


def test_rueckzug_nichts_gefunden():
    assert refuge.nearest_refuge((-8.0, 39.8), 90, box(-9, 39, -7, 41), []) is None
    assert refuge.nearest_refuge((-8.0, 39.8), 90, box(-9, 39, -7, 41),
                                 [area('drin', -8.5, 39.5, -8.4, 39.6)]) is None


def test_winkel_und_peilung():
    assert refuge.angle_diff(350, 10) == 20
    assert refuge.bearing((-8, 40), (-8, 41)) == pytest.approx(0, abs=0.5)
    assert refuge.bearing((-8, 40), (-7, 40)) == pytest.approx(90, abs=1)
    assert refuge.km_between((-8, 40), (-8, 41)) == pytest.approx(111.2, abs=0.5)


def test_natura_datei_umwandeln(tmp_path):
    import geopandas as gpd
    g = gpd.GeoDataFrame({
        'SITECODE': ['PTCON0001', 'ES0000001', 'PTZPE0001', 'PTCON0002'],
        'SITENAME': ['Serra', 'Madrid', 'Meer', 'Azoren'],
        'MARINE_PCT': [0.0, 0.0, 100.0, 0.0]},
        geometry=[box(-8.2, 39.7, -8.0, 39.9), box(-4, 40, -3.9, 40.1),
                  box(-10, 37, -9.9, 37.1), box(-28, 38, -27.9, 38.1)], crs=4326)
    src = tmp_path / 'eea.gpkg'
    g.to_file(src, driver='GPKG')
    dst = tmp_path / 'pt.geojson'
    assert prepare_natura.convert(str(src), str(dst)) == 1
    feats = json.loads(dst.read_text(encoding='utf-8'))['features']
    assert feats[0]['properties'] == {'SITECODE': 'PTCON0001', 'SITENAME': 'Serra'}


def test_natura_datei_laden(tmp_path, monkeypatch):
    f = tmp_path / 'n.geojson'
    f.write_text(json.dumps({'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'geometry': mapping(box(-8.2, 39.7, -8.0, 39.9)),
         'properties': {'SITECODE': 'PT1', 'SITENAME': 'Serra'}},
        {'type': 'Feature', 'geometry': mapping(box(0, 0, 1, 1)), 'properties': {}}]}))
    monkeypatch.setattr(refuge, 'FILE', str(f))
    refuge.load_areas.cache_clear()
    out = refuge.load_areas()
    refuge.load_areas.cache_clear()
    assert [a['code'] for a in out] == ['PT1']


# Endpunkte
@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB', str(tmp_path / 't.db'))
    db.init()
    return db


def test_escape_endpunkt(tmp_db, monkeypatch):
    c = TestClient(app)
    assert c.get('/escape', params={'lat': 40.4, 'lon': -3.7}).json() == {'state': 'outside'}
    assert c.get('/escape', params={'lat': 99, 'lon': -8}).status_code == 422
    assert c.get('/escape').status_code == 422
    assert c.get('/escape', params={'lat': LAT, 'lon': LON}).json() == {'state': 'no_fire'}
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: [(20, 270)] * 24)
    tmp_db.upsert([make_event('f', 'fire', LAT, LON, 5)])
    seen = {}
    monkeypatch.setattr('app.main.routing.escape_route',
                        lambda start, zones: seen.update(start=start, zones=zones) or {'state': 'ok'})
    assert c.get('/escape', params={'lat': LAT, 'lon': LON}).json() == {'state': 'ok'}
    assert seen['start'] == (LON, LAT) and sorted(seen['zones']) == [0, 3, 6, 12]


def test_warnings_endpunkt(tmp_db):
    assert TestClient(app).get('/warnings').json() == {'state': 'no_fire', 'places': []}


def test_refuge_endpunkt(tmp_db, tmp_path, monkeypatch):
    c = TestClient(app)
    monkeypatch.setattr(refuge, 'FILE', str(tmp_path / 'fehlt.geojson'))
    j = c.get('/refuge').json()
    assert j['available'] is False and j['refuges'] == []
    f = tmp_path / 'n.geojson'
    f.write_text(json.dumps({'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'geometry': mapping(box(-8.9, 39.7, -8.8, 39.9)),
         'properties': {'SITECODE': 'PTW', 'SITENAME': 'West'}},
        {'type': 'Feature', 'geometry': mapping(box(-7.4, 39.7, -7.3, 39.9)),
         'properties': {'SITECODE': 'PTE', 'SITENAME': 'Ost'}}]}))
    monkeypatch.setattr(refuge, 'FILE', str(f))
    refuge.load_areas.cache_clear()
    assert c.get('/refuge').json() == {'available': True, 'refuges': []}
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: [(20, 270)] * 24)
    tmp_db.upsert([make_event('f', 'fire', LAT, LON, 5)])
    j = c.get('/refuge').json()
    refuge.load_areas.cache_clear()
    assert [r['code'] for r in j['refuges']] == ['PTW'] and j['refuges'][0]['estimate'] is True


def test_vorladen_kacheln_fuer_portugal(monkeypatch):
    from app.routing import warm
    tiles = warm.land_tiles()
    assert 180 < len(tiles) < 300
    assert (-37, 154) in tiles  # Lissabon
    gebaut = []
    monkeypatch.setattr(warm, 'land_tiles', lambda: [(1, 1), (2, 2)])
    monkeypatch.setattr(warm.graph, 'tile_ready', lambda t: t == (1, 1))
    monkeypatch.setattr(warm.graph, '_build_tile', lambda t: gebaut.append(t))
    assert warm.run() == 1 and gebaut == [(2, 2)]


def test_orte_zweiter_server_springt_ein(monkeypatch):
    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return {'elements': [{'lat': 38.7, 'lon': -9.1, 'tags': {'name': 'Lisboa'}}]}
    benutzt = []

    def post(url, **k):
        benutzt.append(url)
        if 'overpass-api.de' in url:
            raise places.httpx.ConnectError('weg')
        return R()
    monkeypatch.setattr(places.graph, 'OVERPASS', 'https://overpass-api.de/api')
    monkeypatch.setattr(places.httpx, 'post', post)
    assert [p['name'] for p in places.fetch_places()] == ['Lisboa']
    assert len(benutzt) == 2
    monkeypatch.setattr(places.httpx, 'post', lambda *a, **k: (_ for _ in ()).throw(places.httpx.ConnectError('x')))
    with pytest.raises(RuntimeError):
        places.fetch_places()


def test_orte_ergebnis_wird_gemerkt(monkeypatch):
    places._cache.clear()
    n = []
    fake_orte(monkeypatch, lambda s, z, t=None, c=None: n.append(1) or {'state': 'dead_end'})
    first = places.check_places(zones_east())
    count = len(n)
    assert places.check_places(zones_east()) == first and len(n) == count
    monkeypatch.setattr(places, 'TTL', -1)
    places.check_places(zones_east())
    assert len(n) == 2 * count
    places._cache.clear()


@pytest.fixture(autouse=True)
def leerer_orte_cache():
    places._cache.clear()
    yield
    places._cache.clear()


def zwei_brandbereiche():
    # Zwei weit auseinander liegende Brände: Sertã und Mogadouro
    def z(x, y):
        return box(x - 0.1, y - 0.05, x + 0.1, y + 0.05)
    a, b = z(-8.0, 39.8), z(-6.5, 41.3)
    return {0: a.union(b), 12: a.union(b)}, a, b


def test_start_ausserhalb_braucht_keine_kacheln(monkeypatch):
    def nie(tiles):
        raise AssertionError('Kacheln nicht nötig')
    monkeypatch.setattr(graph, 'request_tiles', nie)
    assert graph.escape_route((-9.0, LAT), zones_east()) == {'state': 'safe'}


def test_nur_kacheln_des_betroffenen_brandbereichs(monkeypatch):
    zones, a, b = zwei_brandbereiche()
    seen = []
    monkeypatch.setattr(graph, 'request_tiles', lambda tiles: seen.append(list(tiles)) or tiles[:1])
    graph.escape_route((-8.0, 39.8), zones)
    assert set(seen[0]) == set(graph.tiles_for(a.bounds))
    assert not set(seen[0]) & set(graph.tiles_for(b.bounds))


def test_orte_pruefen_jeden_brandbereich(monkeypatch):
    zones, a, b = zwei_brandbereiche()
    seen = []
    monkeypatch.setattr(places.graph, 'request_tiles', lambda tiles: seen.append(list(tiles)) or tiles[:1])
    monkeypatch.setattr(places, 'get_places', lambda: [])
    out = places.check_places(zones)
    assert out['state'] == 'preparing'
    assert set(seen[0]) == set(graph.tiles_for(a.bounds)) | set(graph.tiles_for(b.bounds))
    # Mit sehr wenig Platz bleibt nur der größere Bereich
    seen.clear()
    monkeypatch.setattr(places, 'MAX_TILES', 5)
    places._cache.clear()
    places.check_places(zones)
    assert len(seen[0]) <= len(graph.tiles_for(a.bounds))
