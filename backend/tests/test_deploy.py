# Prüft die Server-Vorbereitung: erlaubte Webseiten, geschützter /ingest-Link, Abruf beim Start und schlanke Pakete.
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db
from app.ingest import run as ingest_run, trigger
from app.main import allowed_origins, app
from app.models.clusters import fire_clusters

BACKEND = Path(__file__).resolve().parents[1]


def pt(lat, lon):
    return {'lat': lat, 'lon': lon, 'severity': 1.0}


@pytest.fixture
def calls(monkeypatch):
    done = threading.Event()
    box = {'n': 0}

    def fake_run():
        box['n'] += 1
        done.set()
        return {}

    monkeypatch.setattr(ingest_run, 'run', fake_run)
    box['done'] = done
    return box


def test_origins_default_and_env(monkeypatch):
    monkeypatch.delenv('ALLOWED_ORIGINS', raising=False)
    assert allowed_origins() == ['http://localhost:3000']
    monkeypatch.setenv('ALLOWED_ORIGINS', 'https://a.vercel.app/, http://localhost:3000 ,')
    assert allowed_origins() == ['https://a.vercel.app', 'http://localhost:3000']


def test_ingest_disabled_without_token(monkeypatch, calls):
    monkeypatch.delenv('INGEST_TOKEN', raising=False)
    r = TestClient(app).post('/ingest', headers={'X-Ingest-Token': ''})
    assert r.status_code == 503
    assert calls['n'] == 0


def test_ingest_wrong_or_missing_token(monkeypatch, calls):
    monkeypatch.setenv('INGEST_TOKEN', 'geheim')
    client = TestClient(app)
    assert client.post('/ingest').status_code == 401
    assert client.post('/ingest', headers={'X-Ingest-Token': 'falsch'}).status_code == 401
    assert client.get('/ingest', headers={'X-Ingest-Token': 'geheim'}).status_code == 405
    assert calls['n'] == 0


def test_ingest_right_token_starts_in_background(monkeypatch, calls):
    monkeypatch.setenv('INGEST_TOKEN', 'geheim')
    r = TestClient(app).post('/ingest', headers={'X-Ingest-Token': 'geheim'})
    assert r.status_code == 202
    assert r.json() == {'started': True}
    assert calls['done'].wait(5)
    assert calls['n'] == 1


def test_ingest_only_one_at_a_time(monkeypatch):
    gate = threading.Event()
    started = threading.Event()
    box = {'n': 0}

    def slow_run():
        box['n'] += 1
        started.set()
        gate.wait(5)
        return {}

    monkeypatch.setattr(ingest_run, 'run', slow_run)
    monkeypatch.setenv('INGEST_TOKEN', 'geheim')
    client = TestClient(app)
    head = {'X-Ingest-Token': 'geheim'}
    try:
        assert client.post('/ingest', headers=head).json() == {'started': True}
        assert started.wait(5)
        assert client.post('/ingest', headers=head).json() == {'started': False}
    finally:
        gate.set()
    for _ in range(100):
        if trigger._lock.acquire(blocking=False):
            trigger._lock.release()
            break
        threading.Event().wait(0.05)
    assert box['n'] == 1


def test_ingest_error_does_not_block_next(monkeypatch):
    def broken():
        raise RuntimeError('kaputt')

    monkeypatch.setattr(ingest_run, 'run', broken)
    assert trigger.start() is True
    for _ in range(100):
        if trigger._lock.acquire(blocking=False):
            trigger._lock.release()
            break
        threading.Event().wait(0.05)
    else:
        pytest.fail('Sperre wurde nicht freigegeben')


def test_start_ingest_when_db_empty(tmp_db, monkeypatch):
    monkeypatch.setenv('AUTO_INGEST_ON_START', '1')
    seen = []
    monkeypatch.setattr(trigger, 'start', lambda: seen.append(1) or True)
    with TestClient(app):
        pass
    assert seen == [1]


def test_no_start_ingest_when_data_fresh(tmp_db, monkeypatch):
    monkeypatch.setenv('AUTO_INGEST_ON_START', '1')
    db.save_result('ingest', {'quakes': 1})
    seen = []
    monkeypatch.setattr(trigger, 'start', lambda: seen.append(1) or True)
    with TestClient(app):
        pass
    assert seen == []


def test_start_ingest_when_data_old(tmp_db, monkeypatch):
    from datetime import datetime, timedelta, timezone
    monkeypatch.setenv('AUTO_INGEST_ON_START', '1')
    db.save_result('ingest', {'quakes': 1})
    later = datetime.now(timezone.utc) + timedelta(minutes=30)
    monkeypatch.setattr(db, 'now', lambda: later)
    seen = []
    monkeypatch.setattr(trigger, 'start', lambda: seen.append(1) or True)
    with TestClient(app):
        pass
    assert seen == [1]


def test_no_start_ingest_without_switch(tmp_db, monkeypatch):
    monkeypatch.delenv('AUTO_INGEST_ON_START', raising=False)
    seen = []
    monkeypatch.setattr(trigger, 'start', lambda: seen.append(1) or True)
    with TestClient(app):
        pass
    assert seen == []


def test_server_imports_stay_light():
    code = ('import sys; import app.main; '
            'bad = [m for m in ("sklearn", "geopandas", "osmium", "pandas") if m in sys.modules]; '
            'print(bad); sys.exit(1 if bad else 0)')
    r = subprocess.run([sys.executable, '-c', code], cwd=BACKEND, capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


def test_clusters_distance_edge():
    lat = 40.0
    km_to_deg = 1 / 111.195
    near = fire_clusters([pt(lat, -8.0), pt(lat + 1.9 * km_to_deg, -8.0)])
    far = fire_clusters([pt(lat, -8.0), pt(lat + 2.1 * km_to_deg, -8.0)])
    assert len(near) == 1 and near[0]['hotspots'] == 2
    assert len(far) == 2


def test_clusters_chain_and_order():
    km_to_deg = 1 / 111.195
    chain = [pt(40.0 + i * 1.5 * km_to_deg, -8.0) for i in range(5)]
    out = fire_clusters(chain + [pt(41.0, -7.0)])
    assert [c['hotspots'] for c in out] == [5, 1]


def test_roads_and_places_ship_with_repo():
    data = BACKEND / 'data'
    assert (data / 'places.json').is_file()
    assert len(list((data / 'roads').glob('tile_*.npz'))) > 100
    ignore = (BACKEND.parent / '.gitignore').read_text(encoding='utf-8').splitlines()
    assert 'backend/data/roads/' not in ignore
    assert 'backend/data/places.json' not in ignore
    assert 'backend/data/raw/' in ignore


def test_gemini_env_values_are_trimmed(monkeypatch):
    from app.report import gemini
    seen = []
    monkeypatch.setattr(gemini, '_ask', lambda client, model, *a: seen.append(model) or 'ok')
    monkeypatch.setenv('GEMINI_API_KEY', ' key123 ')
    monkeypatch.setenv('GEMINI_MODEL', ' gemini-test-flash ')
    monkeypatch.setenv('GEMINI_FALLBACK_MODEL', ' ')
    assert gemini.call_gemini('s', 'c') == 'ok'
    assert seen == ['gemini-test-flash']
