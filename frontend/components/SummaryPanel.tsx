// Bereich unten in der Karte mit dem KI-Assistenten: Ort wählen oder Thema antippen, dann kommt eine kurze Zusammenfassung; mit An/Aus-Schalter.
'use client';
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type PointerEvent as ReactPointerEvent } from 'react';
import Icon from './Icons';
import styles from './SummaryPanel.module.css';
import { API } from './mapConfig';
import type { Answer, Focus } from '../lib/hazardModel';

type Topic = { id: string; label: string; desc: string; icon: string };
type Result = { title: string; text: string; spot: boolean; ok: boolean };
type Size = { w: number | null; h: number | null };
type Edge = 'n' | 'w' | 'e' | 'nw' | 'ne';
type Props = {
  spot: { lng: number; lat: number } | null;
  picking: boolean;
  onPick: () => void;
  onClearSpot: () => void;
  onFocus: (points: Focus[]) => void;
};

const STORAGE_KEY = 'crismap-ai';
const MIN_W = 340;
const MIN_H = 180;
const EDGES: Edge[] = ['n', 'w', 'e', 'nw', 'ne'];
const GROUPS: { title: string; color: string; rgb: string; topics: Topic[] }[] = [
  { title: 'Fires', color: '#ff6b6b', rgb: '255, 107, 107', topics: [
    { id: 'fires', label: 'Wildfires', desc: 'Where it burns now', icon: 'fire' },
    { id: 'forecast', label: 'Fire forecast', desc: 'Where it may spread', icon: 'clock' },
    { id: 'protected', label: 'Protected areas', desc: 'Nature areas at risk', icon: 'shield' },
  ] },
  { title: 'People', color: '#ffa94d', rgb: '255, 169, 77', topics: [
    { id: 'villages', label: 'Village warnings', desc: 'Villages that may be cut off', icon: 'house' },
    { id: 'escape', label: 'Escape spots', desc: 'Nearest safe places', icon: 'route' },
  ] },
  { title: 'Weather and nature', color: '#69db7c', rgb: '105, 219, 124', topics: [
    { id: 'wind', label: 'Wind', desc: 'Direction and strength', icon: 'wind' },
    { id: 'quakes', label: 'Earthquakes', desc: 'Recent earthquakes', icon: 'quake' },
    { id: 'storms', label: 'Storms', desc: 'Active storm alerts', icon: 'storm' },
  ] },
  { title: 'General', color: '#74c0fc', rgb: '116, 192, 252', topics: [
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

export default function SummaryPanel({ spot, picking, onPick, onClearSpot, onFocus }: Props) {
  const [open, setOpen] = useState(false);
  const [size, setSize] = useState<Size>({ w: null, h: null });
  const boxRef = useRef<HTMLDivElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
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
    setOpen(false);
    onFocus([]);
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
        onFocus(a.focus);
      }
    } catch (e) {
      if ((e as Error).name !== 'AbortError') show('The AI Assistant is not reachable right now.', false);
    } finally {
      if (pending.current === ctrl) setBusy(null);
    }
  }, [onFocus]);

  // Beim Ort-Wählen geht das Fenster zu; nach dem Klick kommt gleich der Text (ohne kurz aufzuklappen), nach Abbrechen klappt es auf
  const [seenSpot, setSeenSpot] = useState(spot);
  const [seenPicking, setSeenPicking] = useState(picking);
  const [guard, setGuard] = useState(false);
  if (spot !== seenSpot || picking !== seenPicking) {
    setSeenSpot(spot);
    setSeenPicking(picking);
    if (picking) {
      setOpen(false);
    } else if (spot && spot !== seenSpot && aiOn) {
      setOpen(false);
    } else if (picking !== seenPicking) {
      setOpen(true);
      setGuard(true);
    }
  }

  useEffect(() => {
    if (!guard) return;
    const timer = setTimeout(() => setGuard(false), 600);
    return () => clearTimeout(timer);
  }, [guard]);

  useEffect(() => {
    if (!spot || !aiOn) return;
    const timer = setTimeout(() => load(SPOT_TOPIC, spot), 100);
    return () => clearTimeout(timer);
  }, [spot, aiOn, load]);

  const clearResult = useCallback(() => {
    pending.current?.abort();
    setBusy(null);
    setActive(null);
    setResult(null);
    onFocus([]);
  }, [onFocus]);

  const switchAi = (value: boolean) => {
    setAiOn(value);
    try {
      window.localStorage.setItem(STORAGE_KEY, value ? 'on' : 'off');
    } catch {
      // ohne Speicher gilt der Schalter nur bis zum Neuladen
    }
    if (!value) clearResult();
  };


  // Ist zu wenig Platz, werden erst Nebensachen ausgeblendet (Stufen 1 bis 6), der Text bleibt bis zuletzt
  const fit = useCallback(() => {
    const box = boxRef.current;
    const body = bodyRef.current;
    if (!box || !body) return;
    for (let level = 0; level <= 6; level += 1) {
      box.dataset.lvl = String(level);
      if (body.scrollHeight <= body.clientHeight + 1) break;
    }
  }, []);

  useLayoutEffect(fit, [fit, open, picking, result, busy, spot, aiOn, size]);

  useEffect(() => {
    const box = boxRef.current;
    if (!box) return;
    const observer = new ResizeObserver(fit);
    observer.observe(box);
    window.addEventListener('resize', fit);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', fit);
    };
  }, [fit, open, picking]);

  // Fenster am Rand größer oder kleiner ziehen, es bleibt unten in der Mitte verankert
  const startResize = (edge: Edge) => (e: ReactPointerEvent<HTMLDivElement>) => {
    const box = boxRef.current;
    if (!box) return;
    e.preventDefault();
    const target = e.currentTarget;
    target.setPointerCapture(e.pointerId);
    const r = box.getBoundingClientRect();
    const start = { x: e.clientX, y: e.clientY, w: r.width, h: r.height };
    const clamp = (v: number, min: number, max: number) => Math.max(min, Math.min(max, v));
    const move = (ev: PointerEvent) => {
      const h = edge.includes('n') ? clamp(start.h + start.y - ev.clientY, MIN_H, window.innerHeight - 24) : null;
      const w = edge.includes('w') ? clamp(start.w + 2 * (start.x - ev.clientX), MIN_W, window.innerWidth - 24)
        : edge.includes('e') ? clamp(start.w + 2 * (ev.clientX - start.x), MIN_W, window.innerWidth - 24) : null;
      setSize((old) => ({ w: w ?? old.w, h: h ?? old.h }));
    };
    const stop = () => {
      target.removeEventListener('pointermove', move);
      target.removeEventListener('pointerup', stop);
      target.removeEventListener('pointercancel', stop);
    };
    target.addEventListener('pointermove', move);
    target.addEventListener('pointerup', stop);
    target.addEventListener('pointercancel', stop);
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

  if (!open && aiOn && (busy || result)) {
    return (
      <div className={styles.dock} data-ai-dock>
        <div className={styles.joined}>
          <button className={styles.joinedBar} onClick={() => { clearResult(); setOpen(true); }} aria-expanded={false}>
            <Icon name="spark" size={16} />
            <span className={styles.barText}>AI Assistant</span>
            <span className={`${styles.state} ${styles.stateOn}`}>On</span>
          </button>
          <button className={styles.textCard} aria-live="polite" title="Click to open the AI Assistant"
            onClick={() => { clearResult(); setOpen(true); }}>
            {busy
              ? <span className={styles.working}>Writing summary...</span>
              : <span className={result?.ok ? styles.text : styles.error}>{result?.text}</span>}
            <span className={styles.cardNote}>AI-generated from estimated values. Click to open the AI Assistant.</span>
          </button>
        </div>
      </div>
    );
  }

  if (!open) {
    return (
      <div className={styles.dock}>
        <button className={styles.bar} onClick={() => setOpen(true)} aria-expanded={false}>
          <Icon name="spark" size={16} />
          <span className={styles.barText}>AI Assistant</span>
          <span className={`${styles.state} ${aiOn ? styles.stateOn : ''}`}>{aiOn ? 'On' : 'Off'}</span>
        </button>
      </div>
    );
  }

  const vars = { ...(size.w ? { '--w': `${size.w}px` } : {}), ...(size.h ? { '--h': `${size.h}px` } : {}) } as CSSProperties;

  return (
    <div className={styles.dock} style={vars} data-ai-dock>
      <div className={styles.box} ref={boxRef}>
        {guard && <div className={styles.guard} />}
        {EDGES.map((edge) => (
          <div key={edge} className={`${styles.edge} ${styles[`edge_${edge}`]}`} onPointerDown={startResize(edge)}
            aria-hidden="true" />
        ))}
        <div className={styles.head}>
          <span className={styles.logo}><Icon name="spark" size={15} /></span>
          <div className={styles.headText}>
            <strong className={styles.title}>AI Assistant</strong>
            <span className={styles.subtitle}>Short summaries of the live map data</span>
          </div>
          <label className={styles.toggle}>
            <span>{aiOn ? 'On' : 'Off'}</span>
            <input className={styles.switch} type="checkbox" checked={aiOn} aria-label="Switch the AI Assistant on or off"
              onChange={(e) => switchAi(e.target.checked)} />
          </label>
          <button className={styles.link} onClick={() => setOpen(false)} aria-expanded>Close</button>
        </div>

        <div className={styles.body} ref={bodyRef}>
          {!aiOn && <div className={styles.off}>The AI Assistant is switched off. Nothing is sent.</div>}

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

          <div className={styles.groups}>
            {GROUPS.map((g) => (
              <section key={g.title} className={styles.group} style={{ '--c': g.color, '--rgb': g.rgb } as CSSProperties}>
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
          </div>
        </div>

        <div className={styles.foot}>
          AI-generated from estimated values. Not an official warning: follow the fire service and civil protection
          (emergency number 112).
        </div>
      </div>
    </div>
  );
}
