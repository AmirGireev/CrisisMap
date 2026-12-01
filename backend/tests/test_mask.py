# Tests für die graue Maske, die alles außer Portugal und Küstenmeer abdeckt.
import json

import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Point, shape

from app import region
from app.main import app

pytestmark = pytest.mark.skipif(not region.has_border_file(), reason='Grenzdatei fehlt')


def masked(lat, lon):
    return shape(region.mask_geojson()['geometry']).contains(Point(lon, lat))


@pytest.mark.parametrize('name,lat,lon', [
    ('Lissabon', 38.72, -9.14), ('Porto', 41.15, -8.61), ('Faro', 37.02, -7.93),
    ('Évora', 38.57, -7.91), ('Bragança', 41.81, -6.76),
    ('Atlantik West', 39.0, -11.5), ('Atlantik Süd', 36.5, -9.0),
    ('Atlantik Nord-West', 41.5, -10.5), ('Gloria-Verwerfung', 36.0, -10.0),
    ('Südwest-Ecke', 35.5, -12.5), ('Beben bei Sagres', 36.69, -9.78),
])
def test_sichtbar(name, lat, lon):
    assert not masked(lat, lon), name


@pytest.mark.parametrize('name,lat,lon', [
    ('Madrid', 40.42, -3.70), ('Badajoz', 38.88, -6.97), ('Salamanca', 40.97, -5.66),
    ('Santiago', 42.88, -8.54), ('Sevilla', 37.39, -5.99), ('Huelva', 37.26, -6.95),
    ('Azoren', 38.7, -27.2), ('Afrika', 33.0, -7.0),
])
def test_grau(name, lat, lon):
    assert masked(lat, lon), name


def test_region_endpoint():
    r = TestClient(app).get('/region')
    assert r.status_code == 200
    f = r.json()
    assert f['type'] == 'Feature'
    assert f['geometry']['type'] in ('Polygon', 'MultiPolygon')
    assert len(json.dumps(f)) < 400_000
