// Bereich unten in der Karte mit dem KI-Assistenten: Ort wählen oder Thema antippen, dann kommt eine kurze Zusammenfassung; mit An/Aus-Schalter.
'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import Icon from './Icons';
import styles from './SummaryPanel.module.css';
import { API } from './mapConfig';
import type { Answer } from '../lib/hazardModel';

type Topic = { id: string; label: string; desc: string; icon: string };
type Result = { title: string; text: string; spot: boolean; ok: boolean };
type Props = {
  spot: { lng: number; lat: number } | null;
  picking: boolean;
  onPick: () => void;
  onClearSpot: () => void;
};

const STORAGE_KEY = 'crismap-ai';
const GROUPS: { title: string; topics: Topic[] }[] = [
  { title: 'Fires', topics: [
    { id: 'fires', label: 'Wildfires', desc: 'Where it burns now', icon: 'fire' },
    { id: 'forecast', label: 'Fire forecast', desc: 'Where it may spread', icon: 'clock' },
    { id: 'protected', label: 'Protected areas', desc: 'Nature areas at risk', icon: 'shield' },
  ] },
  { title: 'People', topics: [
    { id: 'villages', label: 'Village warnings', desc: 'Villages that may be cut off', icon: 'house' },
    { id: 'routes', label: 'Escape routes', desc: 'How the routes work', icon: 'route' },
  ] },
  { title: 'Weather and nature', topics: [
    { id: 'wind', label: 'Wind', desc: 'Direction and strength', icon: 'wind' },
    { id: 'quakes', label: 'Earthquakes', desc: 'Recent earthquakes', icon: 'quake' },
    { id: 'storms', label: 'Storms', desc: 'Active storm alerts', icon: 'storm' },
  ] },
  { title: 'General', topics: [
    { id: 'overview', label: 'Overview', desc: 'Everything at a glance', icon: 'group' },
    { id: 'data', label: 'Data and sources', desc: 'Where the data comes from', icon: 'doc' },
  ] },
];
const SPOT_TOPIC = { id: 'spot', label: 'Spot summary' };

function readSwitch(): boolean {
  try {
    return window.localStorage.getItem(STORAGE_KEY) !== 'off';
  } catch {
    return true;
  }
}

export default function SummaryPanel({ spot, picking, onPick, onClearSpot }: Props) {
  const [open, setOpen] = useState(false);
  const [compact, setCompact] = useState(false);
  const [aiOn, setAiOn] = useState(readSwitch);
  const [result, setResult] = useState<Result | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const pending = useRef<AbortController | null>(null);

  const load = useCallback(async (topic: { id: string; label: string }, at: { lng: number; lat: number } | null) => {
    pending.current?.abort();
    const ctrl = new AbortController();
    pending.current = ctrl;
    setBusy(topic.label);
    setActive(topic.id);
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
      if ((e as Error).name !== 'AbortError') show('The AI assistant is not reachable right now.', false);
    } finally {
      if (pending.current === ctrl) setBusy(null);
    }
  }, []);

  const [seenSpot, setSeenSpot] = useState(spot);
  if (spot !== seenSpot) {
    setSeenSpot(spot);
    if (spot) setOpen(true);
  }

  // Beim Ort-Wählen geht das Fenster zu und danach (Ort gewählt oder abgebrochen) wieder auf
  const [seenPicking, setSeenPicking] = useState(picking);
  if (picking !== seenPicking) {
    setSeenPicking(picking);
    setOpen(!picking);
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

  const clearResult = () => {
    pending.current?.abort();
    setBusy(null);
    setActive(null);
    setResult(null);
  };

  const clearSpot = () => {
    onClearSpot();
    if (result?.spot) clearResult();
  };

  if (picking) {
    return (
      <div className={styles.dock}>
        <div className={styles.pickBar} role="status">
          <span className={styles.spotIcon}><Icon name="pin" size={16} /></span>
          <span className={styles.pickText}>Click on the map to choose a spot</span>
          <button className={styles.spotButton} onClick={onPick}>Cancel</button>
        </div>
      </div>
    );
  }

  if (!open) {
    return (
      <div className={styles.dock}>
        <button className={styles.bar} onClick={() => setOpen(true)} aria-expanded={false}>
          <Icon name="spark" size={16} />
          <span className={styles.barText}>AI assistant</span>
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
          <div className={styles.headText}>
            <strong className={styles.title}>AI assistant</strong>
            <span className={styles.subtitle}>Short summaries of the live map data</span>
          </div>
          <label className={styles.toggle}>
            <span>{aiOn ? 'On' : 'Off'}</span>
            <input className={styles.switch} type="checkbox" checked={aiOn} aria-label="Switch the AI assistant on or off"
              onChange={(e) => switchAi(e.target.checked)} />
          </label>
          <button className={styles.link} onClick={() => setCompact(!compact)}>{compact ? 'Larger' : 'Smaller'}</button>
          <button className={styles.link} onClick={() => setOpen(false)} aria-expanded>Close</button>
        </div>

        <div className={styles.body}>
          {!aiOn && <div className={styles.off}>The AI assistant is switched off. Nothing is sent.</div>}

          {aiOn && (busy || result) && (
            <div className={styles.result} aria-live="polite">
              <div className={styles.resultHead}>
                <span className={styles.resultTitle}>
                  {busy ?? result?.title}{(busy ? spot : result?.spot) && (busy ?? result?.title) !== SPOT_TOPIC.label ? ' (chosen spot)' : ''}
                </span>
                <button className={styles.link} onClick={clearResult}>Dismiss</button>
              </div>
              {busy
                ? <div className={styles.working}>Writing summary...</div>
                : <div className={result?.ok ? styles.text : styles.error}>{result?.text}</div>}
            </div>
          )}

          <div className={styles.spotCard}>
            <span className={styles.spotIcon}><Icon name="pin" size={20} /></span>
            <div className={styles.spotText}>
              <strong>{spot ? 'Spot chosen' : 'Ask about a place'}</strong>
              <span>
                {!spot && 'Click a place on the map to get a summary for it.'}
                {spot && `${spot.lat.toFixed(3)}, ${spot.lng.toFixed(3)}. The topics below now refer to this spot.`}
              </span>
            </div>
            {spot && <button className={styles.link} onClick={clearSpot}>Remove</button>}
            <button className={styles.spotButton} onClick={onPick} disabled={!aiOn}>
              {spot ? 'Choose another spot' : 'Choose a spot on the map'}
            </button>
          </div>

          {!compact && <div className={styles.groups}>
            {GROUPS.map((g) => (
              <section key={g.title} className={styles.group}>
                <h3 className={styles.groupTitle}>{g.title}</h3>
                {g.topics.map((t) => (
                  <button key={t.id} className={`${styles.topic} ${active === t.id ? styles.topicActive : ''}`}
                    onClick={() => load(t, spot)} disabled={!aiOn}>
                    <span className={styles.topicIcon}><Icon name={t.icon} size={16} /></span>
                    <span className={styles.topicText}>
                      <span className={styles.topicLabel}>{t.label}</span>
                      <span className={styles.topicDesc}>{t.desc}</span>
                    </span>
                  </button>
                ))}
              </section>
            ))}
          </div>}
        </div>

        <div className={styles.foot}>
          AI-generated from estimated values. Not an official warning: follow the fire service and civil protection
          (emergency number 112).
        </div>
      </div>
    </div>
  );
}
