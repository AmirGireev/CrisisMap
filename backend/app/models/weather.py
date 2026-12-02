# Holt den Windverlauf der nächsten Stunden von Open-Meteo und merkt ihn sich kurz.
import time

import httpx

URL = 'https://api.open-meteo.com/v1/forecast'
TTL = 1800
_cache = {}
_grid = None
# Grobes Raster über Festland-Portugal für den Wind-Effekt auf der Karte
GRID = [(lat, lon) for lat in (37.0, 38.0, 39.0, 40.0, 41.0, 42.0) for lon in (-9.2, -8.2, -7.2, -6.4)]


def wind_forecast(lat, lon, hours=24):
    # Pro Stunde (km/h, Grad), die Richtung ist die, AUS der der Wind kommt
    lat, lon = round(lat, 1), round(lon, 1)
    key = (lat, lon, hours)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    r = httpx.get(URL, params={
        'latitude': lat, 'longitude': lon,
        'hourly': 'wind_speed_10m,wind_direction_10m',
        'wind_speed_unit': 'kmh', 'forecast_hours': hours}, timeout=30)
    r.raise_for_status()
    h = r.json()['hourly']
    out = [(float(s or 0), float(d or 0) % 360)
           for s, d in zip(h['wind_speed_10m'], h['wind_direction_10m'])]
    if not out:
        raise ValueError('Keine Winddaten')
    _cache[key] = (time.time(), out)
    return out


def wind_grid():
    # Aktueller Wind am Raster mit einer einzigen Abfrage: km/h und Grad, AUS der der Wind kommt
    global _grid
    if _grid and time.time() - _grid[0] < TTL:
        return _grid[1]
    r = httpx.get(URL, params={
        'latitude': ','.join(str(a) for a, _ in GRID), 'longitude': ','.join(str(b) for _, b in GRID),
        'current': 'wind_speed_10m,wind_direction_10m', 'wind_speed_unit': 'kmh'}, timeout=30)
    r.raise_for_status()
    data = r.json()
    out = []
    for d in data if isinstance(data, list) else [data]:
        try:
            cur = d['current']
            out.append({'lat': float(d['latitude']), 'lon': float(d['longitude']),
                        'kmh': float(cur['wind_speed_10m'] or 0),
                        'from': float(cur['wind_direction_10m'] or 0) % 360})
        except (KeyError, TypeError, ValueError):
            continue
    if not out:
        raise ValueError('Keine Winddaten')
    _grid = (time.time(), out)
    return out
