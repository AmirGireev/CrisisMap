# Tests für die blaue Abdeck-Fläche, die alles außer Portugal verdeckt.
import json
from pathlib import Path

import pytest
from shapely.geometry import Point, shape

from app import make_mask, region

pytestmark = pytest.mark.skipif(not region.has_border_file(), reason='Grenzdatei fehlt')

FILE = Path(make_mask.OUT)


def masked(lat, lon):
    return shape(make_mask.build()['geometry']).contains(Point(lon, lat))


@pytest.mark.parametrize('name,lat,lon', [
    ('Lissabon', 38.72, -9.14), ('Porto', 41.15, -8.61), ('Faro', 37.02, -7.93),
    ('Évora', 38.57, -7.91), ('Bragança', 41.81, -6.76), ('Guarda', 40.54, -7.27),
])
def test_portugal_sichtbar(name, lat, lon):
    assert not masked(lat, lon), name


@pytest.mark.parametrize('name,lat,lon', [
    ('Madrid', 40.42, -3.70), ('Badajoz', 38.88, -6.97), ('Salamanca', 40.97, -5.66),
    ('Santiago', 42.88, -8.54), ('Sevilla', 37.39, -5.99), ('Huelva', 37.26, -6.95),
    ('Paris', 48.85, 2.35), ('Marokko', 33.0, -7.0), ('Azoren', 38.7, -27.2),
    ('Atlantik', 39.0, -12.0),
])
def test_rest_verdeckt(name, lat, lon):
    assert masked(lat, lon), name


def test_datei_im_frontend_aktuell():
    # Wurde nach einer Gebietsänderung vergessen, make_mask neu auszuführen?
    assert FILE.is_file(), 'Datei fehlt: py -m app.make_mask ausführen'
    assert json.loads(FILE.read_text(encoding='utf-8')) == make_mask.build()


def test_datei_klein():
    assert FILE.stat().st_size < 500_000


def test_area_nur_portugal():
    area = shape(make_mask.build_area()['geometry'])
    for lat, lon in [(38.72, -9.14), (41.15, -8.61), (41.69, -8.83), (37.02, -7.93)]:
        assert area.contains(Point(lon, lat))
    for lat, lon in [(40.42, -3.70), (42.34, -7.86), (38.88, -6.97), (42.24, -8.72)]:
        assert not area.contains(Point(lon, lat))


def test_area_datei_aktuell():
    f = Path(make_mask.OUT_AREA)
    assert f.is_file(), 'Datei fehlt: py -m app.make_mask ausführen'
    assert json.loads(f.read_text(encoding='utf-8')) == make_mask.build_area()
