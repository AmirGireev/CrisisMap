# Holt alle Datenquellen, speichert die Ereignisse und räumt abgelaufene auf.
import json
from datetime import datetime, timedelta

from dotenv import load_dotenv

from app import db
from app.ingest import firms, gdacs, ipma, usgs
from app.routing import precompute

load_dotenv()
HISTORY_HOURS = 48


def remember_ended_storms(active_ids, source=None):
    # Stürme, die ihre Quelle nicht mehr führt, bleiben 48 Stunden als Rückblick gespeichert
    cutoff = db.now() - timedelta(hours=HISTORY_HOURS)
    stored = db.load_result('storm_history')
    kept = [h for h in (stored[1] if stored else [])
            if h['id'] not in active_ids and datetime.fromisoformat(h['ended_ts'].replace('Z', '+00:00')) >= cutoff]
    known = {h['id'] for h in kept}
    for r in db.list_events('storm'):
        if r['id'] in active_ids or r['id'] in known or (source and r['source'] != source):
            continue
        props = json.loads(r['props'] or '{}')
        kept.append({'id': r['id'], 'kind': props.get('kind', 'Tropical storm'), 'place': props.get('place', ''),
                     'wind_kmh': props.get('wind_kmh'), 'alert': props.get('alert', ''), 'lat': r['lat'], 'lon': r['lon'],
                     'ended_ts': db.iso(db.now())})
    db.save_result('storm_history', kept)


def run():
    db.init()
    counts = {}
    for src in (usgs, firms, gdacs, ipma):
        name = src.__name__.rsplit('.', 1)[-1]
        try:
            events = src.fetch()
            counts[name] = db.upsert(events)
            if src in (gdacs, ipma):
                remember_ended_storms({e.id for e in events}, src.SOURCE)
            if hasattr(src, 'SOURCE'):
                # Quelle führt Meldungen als aktiv: was dort fehlt, verschwindet hier sofort
                db.sync_source(src.SOURCE, [e.id for e in events])
        except Exception as e:
            counts[name] = None
            print('Fehler bei', name, '-', type(e).__name__, e)
    counts['abgelaufen_entfernt'] = db.purge_expired()
    print('Gespeichert:', counts)
    db.save_result('ingest', counts)
    try:
        counts['warnungen'] = precompute.run()['state']
    except Exception as e:
        counts['warnungen'] = None
        print('Vorberechnung fehlgeschlagen -', type(e).__name__, e)
    return counts


if __name__ == '__main__':
    run()
