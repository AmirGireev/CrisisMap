# Holt den Windverlauf der nächsten Stunden und die Trockenheit (Fire Weather Index) von Open-Meteo und merkt sie sich kurz.
import time
from datetime import datetime, timezone

import httpx

from app.models import fwi

URL = 'https://api.open-meteo.com/v1/forecast'
TTL = 1800
FWI_TTL = 6 * 3600
FWI_DAYS = 92
_cache = {}
_grid = None
# Messpunkte
GRID = [(lat, lon) for lat in (37.0, 38.0, 39.0, 40.0, 41.0, 42.0) for lon in (-9.2, -8.2, -7.2, -6.4)]


def wind_forecast(lat, lon, hours=24):
    lat, lon = round(lat, 1), round(lon, 1)
    # Zwischenspeicher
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


# Mittagswerte pro Tag
def noon_days(hourly, until=None):
    times = hourly['time']
    out = []
    for i, t in enumerate(times):
        dt = datetime.fromisoformat(t).replace(tzinfo=timezone.utc)
        if dt.hour != 12 or i < 23 or (until and dt > until):
            continue
        temp, rh, wind = (hourly[k][i] for k in ('temperature_2m', 'relative_humidity_2m', 'wind_speed_10m'))
        if temp is None or rh is None or wind is None:
            continue
        rain = sum(x or 0 for x in hourly['precipitation'][i - 23:i + 1])
        out.append({'month': dt.month, 'temp': float(temp), 'rh': float(rh), 'wind': float(wind), 'rain': float(rain)})
    return out


# Trockenheit am Ort
def fire_weather(lat, lon):
    lat, lon = round(lat, 1), round(lon, 1)
    key = ('fwi', lat, lon)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < FWI_TTL:
        return hit[1]
    r = httpx.get(URL, params={
        'latitude': lat, 'longitude': lon, 'timezone': 'GMT', 'past_days': FWI_DAYS, 'forecast_days': 1,
        'hourly': 'temperature_2m,relative_humidity_2m,wind_speed_10m,precipitation',
        'wind_speed_unit': 'kmh'}, timeout=30)
    r.raise_for_status()
    codes = fwi.run(noon_days(r.json()['hourly'], datetime.now(timezone.utc)))
    if not codes:
        raise ValueError('Keine Wetterdaten')
    _cache[key] = (time.time(), codes)
    return codes


def wind_grid():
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
