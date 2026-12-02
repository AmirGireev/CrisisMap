# Tests für Straßendateien, Fluchtrouten, Sperren, Orts-Warnungen und Vorberechnung (ohne Internet).
import json
import time
from datetime import timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Point, box

from app import db, services
from app.main import app
from app.routing import graph, places, precompute, prepare_roads
from tests.conftest import make_event

LAT, LON = 39.8, -8.0


# Kleines Straßennetz: West-Ost-Straße durch den Ort V bei (-8.0, 39.8)
def make_prep(west=True, east=True, travel=300):
    nodes = {'V': (-8.00, LAT)}
    if west:
        nodes.update({'W1': (-8.05, LAT), 'W2': (-8.10, LAT), 'W3': (-8.15, LAT)})
    if east:
        nodes.update({'E1': (-7.95, LAT), 'E2': (-7.90, LAT), 'E3': (-7.85, LAT)})
    ids = {n: i for i, n in enumerate(nodes)}
    u, v = [], []
    chains = [['V', 'W1', 'W2', 'W3'] if west else [], ['V', 'E1', 'E2', 'E3'] if east else []]
    for chain in chains:
        for a, b in zip(chain, chain[1:]):
            u += [ids[a], ids[b]]
            v += [ids[b], ids[a]]
    prep = graph.make_prep([x for x, _ in nodes.values()], [y for _, y in nodes.values()],
                           u, v, [travel] * len(u))
    return prep, ids


def zones_east():
    # Feuer im Osten: jetzt bei E1, später bis über V hinaus
    return {0: box(-7.97, 39.78, -7.93, 39.82), 3: box(-7.97, 39.78, -7.88, 39.82),
            6: box(-8.02, 39.78, -7.80, 39.82), 12: box(-8.02, 39.78, -7.70, 39.82)}


@pytest.fixture(autouse=True)
def nur_beispieldaten(monkeypatch, tmp_path_factory):
    # Die echten Straßen- und Sperrdateien auf dem Rechner dürfen die Tests nie beeinflussen
    monkeypatch.setattr(graph, 'CLOSURES_FILE', '/gibt/es/nicht.geojson')
    monkeypatch.setattr(graph, 'ROADS_DIR', str(tmp_path_factory.mktemp('leer')))
    graph._prepare.cache_clear()


def test_route_fuehrt_vom_feuer_weg():
    prep, _ = make_prep()
    r = graph._route(prep, (-8.0, LAT), zones_east())
    assert r['state'] == 'ok'
    xs = [c[0] for c in r['line']['coordinates']]
    assert xs[0] == -8.0 and xs[-1] < -8.0 and len(xs) >= 2
    assert r['minutes'] == 5.0
    assert r['slack_min'] == 360.0  # V wird erst nach 6 Stunden erreicht
    assert all(x < -7.99 for x in xs)


def test_einziger_ausgang_im_feuer_ist_sackgasse():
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


# Abstand zum Feuer: die Route soll nicht dicht am Brand vorbeiführen
def netz_mit_zwei_ausgaengen(west=True, east=True):
    # V in der Mitte. Osten: kurzer Weg dicht am Feuer vorbei. Westen: längerer Weg vom Feuer weg
    nodes = {'V': (-8.00, 39.80), 'A': (-7.945, 39.80), 'A2': (-7.945, 39.83), 'S1': (-7.80, 39.83),
             'B': (-8.05, 39.80), 'S2': (-8.30, 39.80)}
    ids = {k: i for i, k in enumerate(nodes)}
    edges = []
    if east:
        edges += [('V', 'A', 300), ('A', 'A2', 200), ('A2', 'S1', 100)]
    if west:
        edges += [('V', 'B', 700), ('B', 'S2', 800)]
    u = [ids[a] for a, b, t in edges] + [ids[b] for a, b, t in edges]
    v = [ids[b] for a, b, t in edges] + [ids[a] for a, b, t in edges]
    t = [x for _, _, x in edges] * 2
    return graph.make_prep([x for x, _ in nodes.values()], [y for _, y in nodes.values()], u, v, t)


def zonen_am_feuer():
    return {0: box(-7.93, 39.79, -7.91, 39.81), 3: box(-7.96, 39.78, -7.90, 39.84),
            6: box(-8.02, 39.78, -7.88, 39.84), 12: box(-8.02, 39.78, -7.85, 39.84)}


def test_route_meidet_die_naehe_des_feuers():
    r = graph._route(netz_mit_zwei_ausgaengen(), (-8.0, 39.8), zonen_am_feuer())
    assert r['state'] == 'ok'
    assert r['line']['coordinates'][-1][0] < -8.0  # nach Westen, obwohl Osten kürzer wäre
    assert r['minutes'] == pytest.approx(700 / 60, abs=0.1)  # echte Fahrzeit, nicht die Strafzeit
    assert r['fire_km'] > 5


def test_nur_der_weg_am_feuer_wird_trotzdem_gefunden_mit_abstand_angabe():
    r = graph._route(netz_mit_zwei_ausgaengen(west=False), (-8.0, 39.8), zonen_am_feuer())
    assert r['state'] == 'ok' and r['line']['coordinates'][-1][0] > -8.0
    assert r['fire_km'] == pytest.approx(1.3, abs=0.2)
    assert r['minutes'] == pytest.approx(10.0, abs=0.1)


def test_zu_langer_umweg_bleibt_begrenzt(monkeypatch):
    # Der Weg nach Westen dauert 11,7 Minuten, erlaubt sind nur 10: dann bleibt der Weg am Feuer vorbei
    monkeypatch.setattr(graph, 'CUTOFF', 10 * 60)
    r = graph._route(netz_mit_zwei_ausgaengen(), (-8.0, 39.8), zonen_am_feuer())
    assert r['state'] == 'ok' and r['line']['coordinates'][-1][0] > -8.0


def test_start_auch_an_benachbarter_kreuzung_statt_einbahn_rampe():
    # Die nächste Kreuzung T ist eine Einbahn-Rampe zum Feuer hin, 67 m weiter nördlich liegt U mit freiem Weg nach Westen
    nodes = {'T': (-8.0, 39.8), 'F1': (-7.97, 39.8), 'F2': (-7.90, 39.8), 'U': (-8.0, 39.8006), 'W1': (-8.05, 39.8006)}
    ids = {k: i for i, k in enumerate(nodes)}
    edges = [('T', 'F1', 120, True), ('F1', 'F2', 200, False), ('U', 'W1', 600, False)]
    u, v, t = [], [], []
    for a, b, sec, one_way in edges:
        u.append(ids[a]), v.append(ids[b]), t.append(sec)
        if not one_way:
            u.append(ids[b]), v.append(ids[a]), t.append(sec)
    prep = graph.make_prep([x for x, _ in nodes.values()], [y for _, y in nodes.values()], u, v, t)
    zones = {0: box(-7.965, 39.795, -7.945, 39.805), 3: box(-7.99, 39.79, -7.94, 39.81),
             6: box(-8.02, 39.78, -7.93, 39.82), 12: box(-8.02, 39.78, -7.93, 39.82)}
    r = graph._route(prep, (-8.0, 39.8), zones)
    assert r['state'] == 'ok'
    assert r['line']['coordinates'][0][1] == pytest.approx(39.8006, abs=1e-4)  # Start an U
    assert r['line']['coordinates'][-1][0] < -8.0 and r['fire_km'] > 2


def test_start_weit_von_jeder_kreuzung_nimmt_nur_die_naechste():
    prep, _ = make_prep()
    starts, meters = graph._starts(prep, -8.0, LAT)
    assert starts.tolist() == [0] and meters[0] == pytest.approx(0, abs=1)


def test_gesperrte_strasse_wird_umgangen(monkeypatch):
    prep, _ = make_prep()
    monkeypatch.setattr(graph, 'closures', lambda: box(-8.07, 39.78, -8.03, 39.82))
    assert graph._route(prep, (-8.0, LAT), zones_east())['state'] == 'dead_end'


def test_sperre_abseits_aendert_nichts(monkeypatch):
    prep, _ = make_prep()
    monkeypatch.setattr(graph, 'closures', lambda: box(-7.0, 39.0, -6.9, 39.1))
    assert graph._route(prep, (-8.0, LAT), zones_east())['state'] == 'ok'


def test_sperrdatei_wird_gelesen(tmp_path, monkeypatch):
    f = tmp_path / 'closures.geojson'
    f.write_text(json.dumps({'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'properties': {}, 'geometry': {'type': 'Polygon', 'coordinates': [
            [[-8.07, 39.78], [-8.03, 39.78], [-8.03, 39.82], [-8.07, 39.82], [-8.07, 39.78]]]}},
        {'type': 'Feature', 'properties': {}, 'geometry': {'type': 'Point', 'coordinates': [0, 0]}},
        {'type': 'Feature', 'properties': {}}]}))
    monkeypatch.setattr(graph, 'CLOSURES_FILE', str(f))
    c = graph.closures()
    assert c.contains(Point(-8.05, 39.8)) and not c.contains(Point(-7.0, 39.8))


def test_ohne_sperrdatei_keine_sperren():
    assert graph.closures() is None


def test_kacheln_um_eine_zone():
    t = graph.tiles_for((-8.2, 39.68, -7.99, 39.9))
    assert (-32, 159) in t and all(x in graph.land_tiles() for x in t)
    assert len(t) > 9  # ca. 50 km Rand


def test_kacheln_nur_festland():
    assert graph.tiles_for((-3.0, 40.0, -2.9, 40.1)) == []
    assert all(-39 <= ix <= -25 for ix, _ in graph.tiles_for((-12.0, 36.0, -5.0, 43.0)))


def way(nodes, **tags):
    # nodes = [(OSM-ID, lon, lat), ...]
    return [n for n, _, _ in nodes], [(lo, la) for _, lo, la in nodes], {'highway': 'tertiary', **tags}


def kachel(ways):
    edges = prepare_roads.Edges()
    for ids, pts, tags in ways:
        prepare_roads.add_way(ids, pts, tags, lambda p: edges)
    return edges.arrays()


def test_tempo_aus_tags():
    assert prepare_roads.speed_kmh({'highway': 'motorway'}) == 100
    assert prepare_roads.speed_kmh({'highway': 'tertiary', 'maxspeed': '30'}) == 30
    assert prepare_roads.speed_kmh({'highway': 'tertiary', 'maxspeed': '30 mph'}) == pytest.approx(48.3, abs=0.1)
    assert prepare_roads.speed_kmh({'highway': 'primary', 'maxspeed': 'signals'}) == 70
    assert prepare_roads.speed_kmh({'highway': 'residential', 'maxspeed': '999'}) == 30


def test_einbahn_und_richtung():
    d = prepare_roads.direction
    assert d({'oneway': 'yes'}) == 1 and d({'oneway': '-1'}) == -1 and d({}) == 0
    assert d({'highway': 'motorway'}) == 1 and d({'highway': 'motorway', 'oneway': 'no'}) == 0
    assert d({'junction': 'roundabout'}) == 1


def test_kanten_mit_fahrzeit():
    a = kachel([
        way([(10, -8.0, 39.8), (11, -7.99, 39.8)], maxspeed='50'),
        way([(11, -7.99, 39.8), (12, -7.98, 39.8)], oneway='yes')])
    assert a['nid'].tolist() == [10, 11, 12]
    assert len(a['u']) == 3  # zwei Richtungen + eine Einbahn
    meter = prepare_roads.meters((-8.0, 39.8), (-7.99, 39.8))
    assert a['t'][0] == pytest.approx(meter / (50 / 3.6), rel=1e-3)


@pytest.fixture
def roads(tmp_path, monkeypatch):
    monkeypatch.setattr(graph, 'ROADS_DIR', str(tmp_path / 'roads'))
    graph._prepare.cache_clear()
    yield tmp_path / 'roads'
    graph._prepare.cache_clear()


def test_dateien_werden_gelesen_und_verbunden(roads):
    # Eine Straße über zwei Kacheln, der Knoten 12 liegt in beiden
    prepare_roads.save_tile((-32, 159), kachel([
        way([(10, -8.02, 39.8), (11, -8.01, 39.8), (12, -8.0, 39.8)])]))
    prepare_roads.save_tile((-32, 160), kachel([
        way([(12, -8.0, 39.8), (13, -7.99, 39.8), (14, -7.98, 39.8)])]))
    prep = graph._prepare(((-32, 159), (-32, 160)))
    assert prep['n'] == 5 and prep['csr'].nnz == 8
    zones = {0: box(-7.995, 39.79, -7.985, 39.81), 12: box(-7.995, 39.79, -7.97, 39.81)}
    r = graph._route(prep, (-7.99, 39.8), zones)
    assert r['state'] == 'ok' and r['line']['coordinates'][-1][0] < -7.995


def test_doppelte_kanten_aus_ueberlappung_zaehlen_einmal(roads):
    # Dieselbe Straße steht in zwei Kacheln, die Fahrzeit darf nicht doppelt zählen
    arr = kachel([way([(10, -8.02, 39.8), (11, -8.0, 39.8)])])
    prepare_roads.save_tile((-32, 159), arr)
    prepare_roads.save_tile((-32, 160), arr)
    prep = graph._prepare(((-32, 159), (-32, 160)))
    assert prep['n'] == 2 and prep['csr'].nnz == 2
    assert prep['csr'].data.max() == pytest.approx(float(arr['t'][0]), rel=1e-5)


def schreibe_pbf(path, nodes, ways):
    import osmium
    from osmium.osm import mutable
    with osmium.SimpleWriter(str(path)) as w:
        for i, (lon, lat, tags) in sorted(nodes.items()):
            w.add_node(mutable.Node(id=i, location=(lon, lat), tags=tags))
        for i, (refs, tags) in sorted(ways.items()):
            w.add_way(mutable.Way(id=i, nodes=refs, tags=tags))


def test_osm_datei_wird_zu_kacheln_und_orten(roads, tmp_path, monkeypatch):
    nodes = {1: (-8.00, 39.80, {}), 2: (-7.99, 39.80, {}), 3: (-7.98, 39.80, {}), 4: (-7.97, 39.80, {}),
             5: (-7.995, 39.805, {}), 6: (-7.99, 39.805, {}),
             7: (-7.80, 39.90, {}), 8: (-7.79, 39.90, {}),
             9: (-7.97, 39.78, {}), 11: (-7.96, 39.78, {}),
             12: (-3.70, 40.40, {}), 13: (-3.69, 40.40, {}),
             20: (-7.995, 39.80, {'place': 'village', 'name': 'Serta'}),
             21: (-3.70, 40.41, {'place': 'town', 'name': 'Madrid'})}
    ways = {1: ([1, 2, 3, 4], {'highway': 'tertiary'}),
            2: ([5, 6], {'highway': 'residential'}),  # nahe am Ort
            3: ([7, 8], {'highway': 'residential'}),  # weit weg vom Ort
            4: ([9, 11], {'highway': 'tertiary', 'access': 'private'}),
            5: ([12, 13], {'highway': 'tertiary'}),  # Spanien
            6: ([1, 2], {'highway': 'footway'})}
    pbf = tmp_path / 'klein.osm.pbf'
    schreibe_pbf(pbf, nodes, ways)
    monkeypatch.setattr(places, 'PLACES_FILE', str(tmp_path / 'orte.json'))
    places._read.cache_clear()
    assert prepare_roads.run(str(pbf)) == 8  # 3 + 1 Stücke, je in beide Richtungen
    assert [p['name'] for p in places.get_places()] == ['Serta']
    assert not graph.missing_tiles(sorted(graph.land_tiles()))
    prep = graph._prepare(((-32, 159),))
    assert prep['n'] == 6 and prep['csr'].nnz == 8
    zones = {0: box(-8.002, 39.798, -7.985, 39.802), 12: box(-8.002, 39.79, -7.985, 39.81)}
    assert graph._route(prep, (-8.0, 39.8), zones)['state'] == 'dead_end'  # Nachbarkreuzung brennt schon
    zones = {0: box(-8.002, 39.798, -7.998, 39.802), 12: box(-8.002, 39.79, -7.999, 39.81)}
    assert graph._route(prep, (-8.0, 39.8), zones)['state'] == 'ok'
    places._read.cache_clear()


def test_ohne_strassendateien_klare_meldung(roads):
    assert not graph.roads_available()
    r = graph.escape_route((LON, LAT), zones_east())
    assert r == {'state': 'unavailable'}


def test_kaputte_strassendatei_gibt_meldung_statt_fehler(roads):
    roads.mkdir()
    for t in graph.tiles_for(zones_east()[12].bounds):
        (roads / f'tile_{t[0]}_{t[1]}.npz').write_bytes(b'kein npz')
    assert graph.escape_route((LON, LAT), zones_east()) == {'state': 'unavailable'}


def test_leere_kacheln_geben_keine_strasse(roads):
    for t in graph.tiles_for(zones_east()[12].bounds):
        prepare_roads.save_tile(t, kachel([]))
    assert graph.escape_route((LON, LAT), zones_east())['state'] == 'no_roads'


def test_escape_ohne_feuer():
    assert graph.escape_route((LON, LAT), {}) == {'state': 'no_fire'}


# Geschwindigkeit: ein Ausschnitt mit ca. 40.000 Kreuzungen, eine Route in unter 2 Sekunden
def gitter_kacheln(step=0.005):
    xs = np.arange(-8.6, -7.4, step)
    ys = np.arange(39.4, 40.2, step)
    nx_, ny_ = len(xs), len(ys)
    for t in graph.tiles_for((-8.1, 39.7, -7.9, 39.9)):
        w, s, e, n = graph.tile_bbox(t, 0.01)
        ix = np.where((xs >= w) & (xs <= e))[0]
        iy = np.where((ys >= s) & (ys <= n))[0]
        if len(ix) < 2 or len(iy) < 2:
            prepare_roads.save_tile(t, kachel([]))
            continue
        ways = [way([(int(j * nx_ + i), float(xs[i]), float(ys[j])) for i in ix]) for j in iy]
        ways += [way([(int(j * nx_ + i), float(xs[i]), float(ys[j])) for j in iy]) for i in ix]
        prepare_roads.save_tile(t, kachel(ways))
    return nx_ * ny_


def test_route_in_unter_zwei_sekunden(roads):
    n = gitter_kacheln()
    assert n > 30000
    zones = {0: box(-8.002, 39.798, -7.998, 39.802), 3: box(-8.03, 39.77, -7.97, 39.83),
             6: box(-8.06, 39.74, -7.94, 39.86), 12: box(-8.1, 39.7, -7.9, 39.9)}
    graph._prepare.cache_clear()
    start = time.perf_counter()
    r = graph.escape_route((-8.0, 39.8), zones)  # kalt: Dateien lesen, Graph bauen, rechnen
    kalt = time.perf_counter() - start
    assert r['state'] == 'ok', r
    start = time.perf_counter()
    graph.escape_route((-8.0, 39.8), zones)
    warm = time.perf_counter() - start
    print(f'Route kalt {kalt:.2f} s, warm {warm:.2f} s')
    assert kalt < 2 and warm < 1


def test_orte_lesen_und_pruefen(tmp_path, monkeypatch):
    f = tmp_path / 'p.json'
    monkeypatch.setattr(places, 'PLACES_FILE', str(f))
    assert places.get_places() == []
    f.write_text(json.dumps([{'name': 'A', 'lon': -8.0, 'lat': 39.8}, {'name': 'B'}, 'kaputt']))
    assert [p['name'] for p in places.get_places()] == ['A']


def test_status_regeln():
    assert places.status({'state': 'dead_end'}) == 'dead_end'
    assert places.status({'state': 'ok', 'slack_min': 10}) == 'tight'
    assert places.status({'state': 'ok', 'slack_min': 90}) == 'ok'
    assert places.status({'state': 'ok', 'slack_min': None}) == 'ok'
    assert places.status({'state': 'safe'}) == 'ok'
    assert places.status({'state': 'no_roads'}) == 'unknown'
    assert places.status({'state': 'unavailable'}) == 'unknown'


def test_farben_regeln():
    assert places.level('dead_end', None) == 'red'
    assert places.level('ok', None) == 'red'
    assert places.level('ok', 0) == 'red'
    assert places.level('tight', 3) == 'orange'
    assert places.level('ok', 3) == 'orange'
    assert places.level('ok', 6) == 'green'
    assert places.level('unknown', None) == 'unknown'


def fake_orte(monkeypatch, antworten, fehlend=()):
    orte = [{'name': n, 'lon': x, 'lat': LAT} for n, x in
            [('Nah', -7.95), ('Mitte', -8.02), ('Weit', -9.3), ('Fern', -8.1)]]
    monkeypatch.setattr(places, 'get_places', lambda: orte)
    monkeypatch.setattr(places.graph, 'missing_tiles', lambda tiles: list(fehlend))
    monkeypatch.setattr(places.graph, 'escape_route', antworten)


def test_orte_bewertung(monkeypatch):
    def antwort(start, zones, tiles=None, cutoff=None):
        # Nah: immer Sackgasse. Mitte: ok bis Stunde 3, bei Stunde 6 knapp
        if start[0] == -7.95:
            return {'state': 'dead_end'}
        n = len(zones)
        return {'state': 'ok', 'slack_min': 100} if n >= 3 else (
            {'state': 'ok', 'slack_min': 5} if n == 2 else {'state': 'dead_end'})
    fake_orte(monkeypatch, antwort)
    jetzt = db.now()
    out = places.check_places(zones_east(), jetzt)
    assert out['state'] == 'ok'
    by = {p['name']: p for p in out['places']}
    assert 'Weit' not in by
    assert by['Nah']['status_now'] == 'dead_end' and by['Nah']['latest_departure_h'] is None
    assert by['Nah']['level'] == 'red' and by['Nah']['leave_by'] is None
    assert by['Mitte']['by_hour'] == {0: 'ok', 3: 'ok', 6: 'tight'}
    assert by['Mitte']['latest_departure_h'] == 3 and by['Mitte']['level'] == 'orange'
    assert by['Mitte']['leave_by'] == db.iso(jetzt.replace(microsecond=0) + timedelta(hours=3))
    assert [p['name'] for p in out['places']][0] == 'Nah'


def test_orte_begrenzung(monkeypatch):
    monkeypatch.setattr(places, 'MAX_PLACES', 1)
    fake_orte(monkeypatch, lambda s, z, t=None, c=None: {'state': 'dead_end'})
    assert len(places.check_places(zones_east())['places']) == 1


def test_orte_ohne_strassendaten(monkeypatch):
    fake_orte(monkeypatch, lambda s, z, t=None, c=None: {'state': 'ok', 'slack_min': 99}, fehlend=[(1, 1)])
    assert places.check_places(zones_east()) == {'state': 'unavailable', 'places': []}
    assert places.check_places({}) == {'state': 'no_fire', 'places': []}


def test_orte_ohne_ortsliste(monkeypatch):
    fake_orte(monkeypatch, lambda s, z, t=None, c=None: {'state': 'ok', 'slack_min': 99})
    monkeypatch.setattr(places, 'get_places', lambda: [])
    assert places.check_places(zones_east())['state'] == 'unavailable'


def test_orte_pruefen_jeden_brandbereich(monkeypatch):
    # Zwei weit auseinander liegende Brände: Sertã und Mogadouro
    def z(x, y):
        return box(x - 0.1, y - 0.05, x + 0.1, y + 0.05)
    a, b = z(-8.0, 39.8), z(-6.5, 41.3)
    zones = {0: a.union(b), 12: a.union(b)}
    orte = [{'name': 'Serta', 'lon': -8.0, 'lat': 39.8}, {'name': 'Mogadouro', 'lon': -6.5, 'lat': 41.3}]
    monkeypatch.setattr(places, 'get_places', lambda: orte)
    monkeypatch.setattr(places.graph, 'missing_tiles', lambda tiles: [])
    monkeypatch.setattr(places.graph, 'escape_route', lambda *a, **k: {'state': 'dead_end'})
    out = places.check_places(zones)
    assert sorted(p['name'] for p in out['places']) == ['Mogadouro', 'Serta']


def test_ergebnisse_speichern_und_lesen(tmp_db):
    assert tmp_db.load_result('x') is None
    tmp_db.save_result('x', {'a': 1})
    ts, data = tmp_db.load_result('x')
    assert data == {'a': 1} and (db.now() - ts).total_seconds() < 5


def test_vorberechnung_ohne_brand(tmp_db):
    assert precompute.run() == {'state': 'no_fire', 'places': []}
    assert precompute.current_zones() == {}


def test_vorberechnung_speichert_zonen_und_warnungen(tmp_db, monkeypatch):
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: [(20, 270)] * 24)
    monkeypatch.setattr(places, 'check_places', lambda zones, now=None: {'state': 'ok', 'places': [{'name': 'A'}]})
    tmp_db.upsert([make_event('f', 'fire', LAT, LON, 5)])
    assert precompute.run()['places'] == [{'name': 'A'}]
    zones = precompute.current_zones()
    assert sorted(zones) == [0, 3, 6, 12] and zones[12].area > zones[0].area
    assert precompute.warnings()['places'] == [{'name': 'A'}]


def test_vorberechnung_ohne_wind_meldet_ausfall(tmp_db, monkeypatch):
    def kaputt(*a):
        raise RuntimeError('weg')
    monkeypatch.setattr(services, 'wind_forecast', kaputt)
    tmp_db.upsert([make_event('f', 'fire', LAT, LON, 5)])
    assert precompute.run()['state'] == 'unavailable'


def test_veraltete_zonen_werden_nicht_benutzt(tmp_db, monkeypatch):
    precompute.run()
    assert precompute.current_zones() == {}
    spaeter = db.now() + timedelta(minutes=precompute.MAX_AGE_MIN + 1)
    monkeypatch.setattr(db, 'now', lambda: spaeter)
    assert precompute.current_zones() is None


def test_warnungen_ohne_ergebnis_rechnen_im_hintergrund(tmp_db, monkeypatch):
    gerufen = []
    monkeypatch.setattr(precompute, 'run', lambda: gerufen.append(1))
    assert precompute.warnings() == {'state': 'computing', 'places': []}
    ende = time.time() + 3
    while time.time() < ende and (not gerufen or precompute._lock.locked()):
        time.sleep(0.02)
    assert gerufen == [1] and not precompute._lock.locked()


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


def test_escape_fehler_gibt_meldung(tmp_db, monkeypatch):
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: [(20, 270)] * 24)
    tmp_db.upsert([make_event('f', 'fire', LAT, LON, 5)])

    def kaputt(*a, **k):
        raise MemoryError('zu groß')
    monkeypatch.setattr('app.main.routing.escape_route', kaputt)
    r = TestClient(app).get('/escape', params={'lat': LAT, 'lon': LON})
    assert r.status_code == 200 and r.json() == {'state': 'unavailable'}


def test_escape_benutzt_vorberechnete_zonen(tmp_db, monkeypatch):
    monkeypatch.setattr(services, 'wind_forecast', lambda a, b, h: [(20, 270)] * 24)
    monkeypatch.setattr(places, 'check_places', lambda zones, now=None: {'state': 'ok', 'places': []})
    tmp_db.upsert([make_event('f', 'fire', LAT, LON, 5)])
    precompute.run()
    monkeypatch.setattr(services, 'build_forecast', lambda *a, **k: pytest.fail('neu gerechnet'))
    seen = {}
    monkeypatch.setattr('app.main.routing.escape_route',
                        lambda start, zones: seen.update(zones=zones) or {'state': 'ok'})
    TestClient(app).get('/escape', params={'lat': LAT, 'lon': LON})
    assert sorted(seen['zones']) == [0, 3, 6, 12]


def test_warnings_endpunkt_liest_ergebnis(tmp_db):
    tmp_db.save_result('warnings', {'state': 'ok', 'places': []})
    assert TestClient(app).get('/warnings').json() == {'state': 'ok', 'places': []}


def test_zonen_zwischenspeicher_aendert_nichts_und_spart_rechnung(monkeypatch):
    prep, _ = make_prep()
    zones = zones_east()
    starts = [(-8.0, LAT), (-7.95, LAT), (-7.9, LAT), (-8.14, LAT), (-8.0, 40.5)]
    ohne = [graph._route(prep, s, zones) for s in starts]
    gerechnet = []
    echt = graph._fire_penalty
    monkeypatch.setattr(graph, '_fire_penalty', lambda *a: gerechnet.append(1) or echt(*a))
    with graph.zone_cache():
        mit = [graph._route(prep, s, zones) for s in starts]
        mit_nochmal = [graph._route(prep, s, zones) for s in starts]
    assert mit == ohne and mit_nochmal == ohne
    assert len(gerechnet) == 1  # alle zehn Routen teilen sich eine Rechnung
    assert graph._zone_cache == {'on': False, 'entry': None}
    graph._route(prep, starts[0], zones)
    assert len(gerechnet) == 2 and graph._zone_cache['entry'] is None


def test_zwischenspeicher_unterscheidet_zonen_und_ausschnitte():
    prep, _ = make_prep()
    prep2, _ = make_prep(west=False)
    with graph.zone_cache():
        a = graph._route(prep, (-8.0, LAT), zones_east())
        b = graph._route(prep2, (-8.0, LAT), zones_east())
        c = graph._route(prep, (-8.0, LAT), {0: box(-7.97, 39.78, -7.93, 39.82), 12: box(-8.02, 39.78, -7.70, 39.82)})
    assert a['state'] == 'ok' and b['state'] == 'dead_end' and c['state'] == 'ok'


def test_nur_die_naechsten_ziele_werden_geprueft(monkeypatch):
    prep, _ = make_prep()
    normal = graph._route(prep, (-8.0, LAT), zones_east())
    monkeypatch.setattr(graph, 'MAX_TARGETS', 2)
    assert graph._route(prep, (-8.0, LAT), zones_east()) == normal


def test_ortsliste_wird_auf_die_naechsten_begrenzt(monkeypatch):
    orte = [{'name': f'O{i}', 'lon': -8.0 + i * 0.01, 'lat': 39.8} for i in range(8)]
    monkeypatch.setattr(places, 'get_places', lambda: orte)
    monkeypatch.setattr(places.graph, 'missing_tiles', lambda tiles: [])
    monkeypatch.setattr(places.graph, 'escape_route', lambda *a, **k: {'state': 'dead_end'})
    zones = {0: box(-8.0, 39.79, -7.99, 39.81), 12: box(-8.1, 39.7, -7.8, 39.9)}
    out = places.check_places(zones, max_places=3)
    assert [p['name'] for p in out['places']] == ['O0', 'O1', 'O2']
