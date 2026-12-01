# Tests für die Tier-Ebene (stark gefährdete Säugetiere und Reptilien in Schutzgebieten) und das Nachladen.
import time

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.wildlife import gbif, habitat

CELL_IN_A = (-80, 398)
CELL_EDGE_A = (-81, 398)  # ragt nur zur Hälfte in Gebiet A


def warte(bedingung, sek=5):
    ende = time.time() + sek
    while time.time() < ende:
        if bedingung():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture(autouse=True)
def sauber(tmp_db, natura, monkeypatch):
    monkeypatch.setattr(habitat, '_worker', None)
    monkeypatch.setattr(habitat, 'RETRY_WAIT', 0)
    yield
    warte(lambda: habitat._worker is None)


def zelle(name='Galemys pyrenaicus', n=12, cat='EN'):
    sp = [{'name': name, 'sightings': n, 'category': cat}] if n else []
    return {'total_sightings': 20, 'by_category': {cat: n}, 'threatened_species': sp}


def test_zellen_gespeichert_und_gelesen():
    gbif._store(CELL_IN_A, zelle())
    gbif._store((1, 1), zelle())
    assert list(gbif.cached_many([CELL_IN_A, (-79, 398)])) == [CELL_IN_A]


def test_schnappschuss_nur_gefaehrdete_mit_mindestens_fuenf_sichtungen(monkeypatch):
    monkeypatch.setattr(habitat, 'ensure_filling', lambda: False)
    gbif._store(CELL_IN_A, zelle(n=12))
    gbif._store((-79, 398), zelle(n=4))  # zu wenige Sichtungen
    s = habitat.snapshot()
    assert s['available'] is True and s['done'] == 2 and s['filling'] is True
    feats = s['geojson']['features']
    assert len(feats) == 1
    p = feats[0]['properties']
    assert p['en'] == 12 and p['names'] == ['Galemys pyrenaicus'] and p['areas'] == ['Serra A']
    assert s['species'] == [{'name': 'Galemys pyrenaicus', 'category': 'EN', 'sightings': 12}]


def test_nur_der_teil_im_schutzgebiet(monkeypatch):
    from shapely.geometry import shape
    monkeypatch.setattr(habitat, 'ensure_filling', lambda: False)
    gbif._store(CELL_EDGE_A, zelle())
    geom = shape(habitat.snapshot()['geojson']['features'][0]['geometry'])
    assert geom.bounds[0] == pytest.approx(-8.05, abs=1e-6)  # links abgeschnitten am Gebiet
    assert geom.area < gbif.cell_box(*CELL_EDGE_A).area


def test_ohne_natura_datei_nicht_verfuegbar(tmp_path, monkeypatch):
    from app.wildlife import refuge
    from tests.conftest import clear_caches
    monkeypatch.setattr(refuge, 'FILE', str(tmp_path / 'fehlt.geojson'))
    clear_caches()
    s = habitat.snapshot()
    assert s['available'] is False and s['geojson']['features'] == [] and s['filling'] is False
    assert habitat.ensure_filling() is False


def test_nachladen_im_hintergrund(monkeypatch):
    calls = []

    def fake(ix, iy):
        calls.append((ix, iy))
        return zelle() if (ix, iy) == CELL_IN_A else zelle(n=0)
    monkeypatch.setattr(gbif, 'summarize', fake)
    s = habitat.snapshot()
    assert s['filling'] is True and s['done'] == 0
    assert warte(lambda: habitat._worker is None)
    s = habitat.snapshot()
    assert s['done'] == s['total'] and s['filling'] is False
    assert len(s['geojson']['features']) == 1
    assert sorted(calls) == sorted(habitat.target_cells())


def test_nur_ein_nachlader(monkeypatch):
    monkeypatch.setattr(gbif, 'summarize', lambda ix, iy: time.sleep(0.05) or zelle(n=0))
    assert habitat.ensure_filling() is True
    assert habitat.ensure_filling() is False
    assert warte(lambda: habitat._worker is None)


def test_gbif_ausfall_gibt_auf(monkeypatch):
    n = []

    def kaputt(ix, iy):
        n.append(1)
        raise RuntimeError('GBIF weg')
    monkeypatch.setattr(gbif, 'summarize', kaputt)
    habitat.ensure_filling()
    assert warte(lambda: habitat._worker is None)
    total = len(habitat.target_cells())
    assert len(n) == total * habitat.MAX_FAILS or len(n) >= total
    assert habitat.snapshot()['done'] == 0


def test_endpunkt(monkeypatch):
    monkeypatch.setattr(habitat, 'ensure_filling', lambda: False)
    gbif._store(CELL_IN_A, zelle())
    j = TestClient(app).get('/habitat').json()
    assert set(j) == {'available', 'geojson', 'species', 'done', 'total', 'filling'}
    assert j['done'] == 1 and j['filling'] is True
    assert j['geojson']['features'][0]['properties']['en'] == 12
