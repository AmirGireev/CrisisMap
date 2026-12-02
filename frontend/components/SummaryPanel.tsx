// Bereich unten in der Karte mit kurzen KI-Zusammenfassungen zu einem Thema oder einem Ort auf der Karte, mit An/Aus-Schalter.
'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import Icon from './Icons';
import styles from './SummaryPanel.module.css';
import { API } from './mapConfig';
import type { Answer } from '../lib/hazardModel';

type Result = { title: string; text: string; spot: boolean; ok: boolean };
type Props = {
  spot: { lng: number; lat: number } | null;
  picking: boolean;
  onPick: () => void;
  onClearSpot: () => void;
};

const STORAGE_KEY = 'crismap-ai';
const TOPICS = [
  { id: 'overview', label: 'Overview' },
  { id: 'fires', label: 'Wildfires' },
  { id: 'protected', label: 'Protected areas' },
  { id: 'villages', label: 'Village warnings' },
  { id: 'wind', label: 'Wind' },
  { id: 'forecast', label: 'Fire forecast' },
  { id: 'routes', label: 'Escape routes' },
  { id: 'quakes', label: 'Earthquakes' },
  { id: 'storms', label: 'Storms' },
  { id: 'data', label: 'Data and sources' },
];
const SPOT_TOPIC = { id: 'spot', label: 'This spot' };

function readSwitch(): boolean {
  try {
    return window.localStorage.getItem(STORAGE_KEY) !== 'off';
  } catch {
    return true;
  }
}

export default function SummaryPanel({ spot, picking, onPick, onClearSpot }: Props) {
  const [open, setOpen] = useState(false);
  const [aiOn, setAiOn] = useState(readSwitch);
  const [result, setResult] = useState<Result | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const pending = useRef<AbortController | null>(null);

  const load = useCallback(async (topic: { id: string; label: string }, at: { lng: number; lat: number } | null) => {
    pending.current?.abort();
    const ctrl = new AbortController();
    pending.current = ctrl;
    setBusy(topic.label);
    const show = (text: string, ok: boolean) => setResult({ title: topic.label, text, spot: at !== null, ok });
    try {
      const res = await fetch(`${API}/summary`, { method: 'POST', signal: ctrl.signal,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ topic: topic.id, ...(at ? { lat: at.lat, lon: at.lng } : {}) }) });
      if (res.status === 429) {
        show('Too many requests. Please wait a moment.', false);
      } else if (!res.ok) {
        throw new Error(String(res.status));
      } else {
        const a: Answer = await res.json();
        show(a.text, a.source === 'ai');
      }
    } catch (e) {
      if ((e as Error).name !== 'AbortError') show('The AI summary is not reachable right now.', false);
    } finally {
      if (pending.current === ctrl) setBusy(null);
    }
  }, []);

  const [seenSpot, setSeenSpot] = useState(spot);
  if (spot !== seenSpot) {
    setSeenSpot(spot);
    if (spot) setOpen(true);
  }

  useEffect(() => {
    if (!spot || !aiOn) return;
    const timer = setTimeout(() => load(SPOT_TOPIC, spot), 100);
    return () => clearTimeout(timer);
  }, [spot, aiOn, load]);

  const switchAi = (value: boolean) => {
    setAiOn(value);
    try {
      window.localStorage.setItem(STORAGE_KEY, value ? 'on' : 'off');
    } catch {
      // ohne Speicher gilt der Schalter nur bis zum Neuladen
    }
    if (!value) {
      pending.current?.abort();
      setBusy(null);
    }
  };

  const clearSpot = () => {
    onClearSpot();
    setResult((r) => (r && r.spot ? null : r));
  };

  if (!open) {
    return (
      <div className={styles.dock}>
        <button className={styles.bar} onClick={() => setOpen(true)} aria-expanded={false}>
          <Icon name="spark" size={16} />
          <span className={styles.barText}>AI summary</span>
          <span className={`${styles.state} ${aiOn ? styles.stateOn : ''}`}>{aiOn ? 'On' : 'Off'}</span>
        </button>
      </div>
    );
  }

  return (
    <div className={styles.dock}>
      <div className={styles.box}>
        <div className={styles.head}>
          <span className={styles.logo}><Icon name="spark" size={15} /></span>
          <strong className={styles.title}>AI summary</strong>
          <label className={styles.toggle}>
            <span>{aiOn ? 'On' : 'Off'}</span>
            <input className={styles.switch} type="checkbox" checked={aiOn} aria-label="Switch the AI summary on or off"
              onChange={(e) => switchAi(e.target.checked)} />
          </label>
          <button className={styles.link} onClick={() => setOpen(false)} aria-expanded>Close</button>
        </div>

        <div className={styles.chips}>
          {(spot ? [SPOT_TOPIC, ...TOPICS] : TOPICS).map((t) => (
            <button key={t.id} className={`${styles.chip} ${busy === t.label ? styles.chipBusy : ''}`}
              onClick={() => load(t, spot)} disabled={!aiOn}>{t.label}</button>
          ))}
        </div>

        <div className={styles.spotRow}>
          <button className={`${styles.spotButton} ${picking ? styles.spotActive : ''}`} onClick={onPick}
            disabled={!aiOn}>
            {picking ? 'Click on the map...' : 'Choose a spot on the map'}
          </button>
          {spot && (
            <span className={styles.spotInfo}>
              Spot {spot.lat.toFixed(3)}, {spot.lng.toFixed(3)}. The topics now refer to this spot.
              <button className={styles.link} onClick={clearSpot}>Remove</button>
            </span>
          )}
        </div>

        <div className={styles.result} aria-live="polite">
          {!aiOn && <div className={styles.note}>The AI summary is switched off. Nothing is sent.</div>}
          {aiOn && busy && <div className={styles.note}>Writing summary: {busy}...</div>}
          {aiOn && !busy && !result && (
            <div className={styles.note}>
              Pick a topic for a short summary. To get a summary for one place, choose a spot on the map.
            </div>
          )}
          {aiOn && !busy && result && (
            <>
              <div className={styles.resultTitle}>{result.title}{result.spot ? ' (chosen spot)' : ''}</div>
              <div className={result.ok ? styles.text : styles.error}>{result.text}</div>
            </>
          )}
        </div>

        <div className={styles.foot}>
          AI-generated from estimated values. Not an official warning: follow the fire service and civil protection
          (emergency number 112).
        </div>
      </div>
    </div>
  );
}
