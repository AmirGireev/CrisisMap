// Bereich unten in der Karte mit dem KI-Assistenten: Ort oder Ereignis wählen, Thema antippen, dann kommt eine kurze Zusammenfassung; mit An/Aus-Schalter.
'use client';
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type PointerEvent as ReactPointerEvent } from 'react';
import Icon from './Icons';
import styles from './SummaryPanel.module.css';
import { AI_STORAGE_KEY, API, EVENT_TOPIC, accuracyFocus, accuracyText, aiEnabled, type AiEvent, type TestFire } from './mapConfig';
import type { Answer, BenchmarkSummary, Focus, ValidationCase } from '../lib/hazardModel';

type Topic = { id: string; label: string; desc: string; icon: string; tint: [string, string, string?]; fixed?: string };
type Result = { title: string; text: string; scoped: boolean; ok: boolean; tests: boolean; hint: boolean; fixed?: boolean };
type Size = { w: number | null; h: number | null };
type Edge = 'n' | 'w' | 'e' | 'nw' | 'ne';
type Props = {
  validation: ValidationCase[] | null;
  summary: BenchmarkSummary | null;
  onAccuracy: () => void;
  spot: { lng: number; lat: number } | null;
  event: AiEvent | null;
  openToken: number;
  picking: boolean;
  onPick: () => void;
  onClearSpot: () => void;
  onClearEvent: () => void;
  onFocus: (points: Focus[]) => void;
  testFires: TestFire[];
};

// Fester Text
const DATA_TEXT = 'Live data comes from NASA FIRMS (wildfires), IPMA (earthquakes and warnings for storms, heavy rain, heat and '
  + 'cold), GDACS (tropical storms) and Open-Meteo (wind). Protected areas are from Natura 2000, roads and places from '
  + 'OpenStreetMap. Burned areas of past fires are from ICNF. The data updates about every 15 minutes and covers mainland Portugal and the sea in front of it. '
  + 'Forecasts, protected area alerts and AI texts are estimates, not official warnings.';
// Themen mit Details
const DETAIL = new Set(['fires', 'storms', 'floods', 'temperature', 'quakes']);
// Mindestgröße
const MIN_W = 340;
const MIN_H = 180;
const EDGES: Edge[] = ['n', 'w', 'e', 'nw', 'ne'];
// Gruppen und Themen
const GROUPS: { title: string; color: string; rgb: string; topics: Topic[] }[] = [
  { title: 'Hazards', color: '#e64980', rgb: '230, 73, 128', topics: [
    { id: 'fires', label: 'Wildfires', desc: 'Fires, villages, protected areas', icon: 'fire', tint: ['#e8590c', '232, 89, 12'] },
    { id: 'storms', label: 'Storms', desc: 'Active storm alerts', icon: 'storm', tint: ['#9775fa', '151, 117, 250'] },
    { id: 'floods', label: 'Floods', desc: 'Heavy rain and flood alerts', icon: 'flood', tint: ['#0ca5b0', '12, 165, 176'] },
    { id: 'temperature', label: 'Temperature', desc: 'Heat and cold warnings', icon: 'temperature', tint: ['#f59f00', '245, 159, 0'] },
    { id: 'quakes', label: 'Earthquakes', desc: 'Recent earthquakes', icon: 'quake', tint: ['#8d5524', '141, 85, 36'] },
  ] },
  { title: 'General', color: '#c4a07a', rgb: '196, 160, 122', topics: [
    { id: 'overview', label: 'Overview', desc: 'Everything at a glance', icon: 'group', tint: ['#339af0', '51, 154, 240', '173, 181, 189'] },
    { id: 'wind', label: 'Wind', desc: 'Direction and strength', icon: 'wind', tint: ['#8ce99a', '140, 233, 154', '173, 181, 189'] },
    { id: 'data', label: 'Data and sources', desc: 'Where the data comes from', icon: 'doc', fixed: DATA_TEXT, tint: ['#f8f9fa', '248, 249, 250', '173, 181, 189'] },
    { id: 'accuracy', label: 'Accuracy check', desc: 'Past fires vs. our estimate', icon: 'history', fixed: 'accuracy', tint: ['#b197fc', '177, 151, 252', '173, 181, 189'] },
  ] },
];

export default function SummaryPanel({ validation, summary, onAccuracy, spot, event, openToken, picking, onPick, onClearSpot, onClearEvent, onFocus, testFires }: Props) {
  const [open, setOpen] = useState(false);
  const [size, setSize] = useState<Size>({ w: null, h: null });
  const boxRef = useRef<HTMLDivElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const [aiOn, setAiOn] = useState(aiEnabled);
  const [result, setResult] = useState<Result | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const pending = useRef<AbortController | null>(null);
  const testRef = useRef(testFires);
  useEffect(() => { testRef.current = testFires; });

  // Antwort holen
  const load = useCallback(async (topic: { id: string; label: string }, at: { lng: number; lat: number } | null,
    ev: AiEvent | null) => {
    pending.current?.abort();
    const ctrl = new AbortController();
    pending.current = ctrl;
    setBusy(topic.label);
    setActive(topic.id);
    setOpen(false);
    onFocus([]);
    const tests = testRef.current.map(({ lat, lon }) => ({ lat, lon }));
    const testIndex = ev?.test ? testRef.current.findIndex((t) => t.id === ev.id) : -1;
    const show = (text: string, ok: boolean) => setResult({ title: topic.label, text, scoped: at !== null || ev !== null,
      ok, tests: tests.length > 0, hint: DETAIL.has(topic.id) && ev === null });
    if (ev?.test && testIndex < 0) {
      show('That event is no longer on the map.', false);
      setBusy(null);
      return;
    }
    try {
      const res = await fetch(`${API}/summary`, { method: 'POST', signal: ctrl.signal,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ topic: topic.id,
          ...(ev?.test ? { test_index: testIndex } : ev ? { event_id: ev.id } : at ? { lat: at.lat, lon: at.lng } : {}),
          ...(tests.length ? { points: tests } : {}) }) });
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

  // Direkt antworten
  useEffect(() => {
    if (!event || !aiOn) return;
    const topic = GROUPS.flatMap((g) => g.topics).find((t) => t.id === EVENT_TOPIC[event.type]);
    if (!topic) return;
    const timer = setTimeout(() => load(topic, null, event), 0);
    return () => clearTimeout(timer);
  }, [event, aiOn, load]);

  // Von außen öffnen
  const [seenToken, setSeenToken] = useState(openToken);
  if (openToken !== seenToken) {
    setSeenToken(openToken);
    setOpen(true);
  }

  // Auswahl treffen
  const [seenPicking, setSeenPicking] = useState(picking);
  const [guard, setGuard] = useState(false);
  if (picking !== seenPicking) {
    setSeenPicking(picking);
    setOpen(!picking);
    if (!picking) setGuard(true);
  }

  useEffect(() => {
    if (!guard) return;
    const timer = setTimeout(() => setGuard(false), 600);
    return () => clearTimeout(timer);
  }, [guard]);

  // Ohne KI
  const showFixed = (topic: Topic) => {
    pending.current?.abort();
    setBusy(null);
    setActive(topic.id);
    setOpen(false);
    // Prüfung zeigen
    const accuracy = topic.id === 'accuracy';
    if (accuracy) onAccuracy();
    onFocus(accuracy ? accuracyFocus(validation) : []);
    setResult({ title: topic.label, text: accuracy ? accuracyText(validation, summary) : topic.fixed ?? '', scoped: false, ok: true,
      tests: false, hint: false, fixed: true });
  };

  const clearResult = useCallback(() => {
    pending.current?.abort();
    setBusy(null);
    setActive(null);
    setResult(null);
    onFocus([]);
  }, [onFocus]);

  // An und Aus
  const switchAi = (value: boolean) => {
    setAiOn(value);
    try {
      window.localStorage.setItem(AI_STORAGE_KEY, value ? 'on' : 'off');
    } catch {
      // Ohne Speicher
    }
    if (!value) clearResult();
  };

  // Platz anpassen
  const fit = useCallback(() => {
    const box = boxRef.current;
    const body = bodyRef.current;
    if (!box || !body) return;
    for (let level = 0; level <= 6; level += 1) {
      box.dataset.lvl = String(level);
      if (body.scrollHeight <= body.clientHeight + 1) break;
    }
  }, []);

  useLayoutEffect(fit, [fit, open, picking, result, busy, spot, event, aiOn, size]);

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

  // Größe ziehen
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

  // Auswahl löschen
  const clearSelection = () => {
    onClearSpot();
    onClearEvent();
    if (result?.scoped) clearResult();
  };

  if (picking) {
    return (
      <div className={styles.dock}>
        <div className={styles.pickBar} role="status">
          <span className={styles.spotIcon}><Icon name="pin" size={16} /></span>
          <span className={styles.pickText}>Click on the map to choose a spot or an event</span>
          <button className={styles.spotButton} onClick={onPick}>Cancel</button>
        </div>
      </div>
    );
  }

  if (!open && (busy || result)) {
    const reopen = () => {
      clearResult();
      setOpen(true);
    };
    return (
      <div className={styles.dock} data-ai-dock>
        <div className={styles.joined}>
          <button className={styles.joinedBar} onClick={reopen} aria-expanded={false}>
            <Icon name="spark" size={16} />
            <span className={styles.barText}>AI Assistant</span>
            <span className={`${styles.state} ${aiOn ? styles.stateOn : ''}`}>{aiOn ? 'On' : 'Off'}</span>
          </button>
          <button className={styles.textCard} aria-live="polite" title="Click to open the AI Assistant"
            onClick={reopen}>
            {busy
              ? <span className={styles.working}>Writing summary...</span>
              : <span className={result?.ok ? styles.text : styles.error}>{result?.text}</span>}
            <span className={styles.cardNote}>
              {result?.fixed ? 'Click to open the AI Assistant.' : <>
                AI-generated from estimated values{result?.tests ? ' (includes your test fires)' : ''}.
                {result?.hint ? ' Choose an event on the map for details.' : ''} Click to open the AI Assistant.</>}
            </span>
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

          <div className={`${styles.spotCard} ${spot || event ? styles.spotCardOn : ''}`}>
            <span className={styles.spotIcon}><Icon name="pin" size={20} /></span>
            <div className={styles.spotText}>
              <strong>{event ? 'Event chosen' : spot ? 'Spot chosen' : 'Ask about a place or event'}</strong>
              <span>
                {event ? event.label : spot ? `${spot.lat.toFixed(3)}, ${spot.lng.toFixed(3)}`
                  : 'Click a place or event for details.'}
              </span>
            </div>
            {(spot || event) && <button className={styles.link} onClick={clearSelection}>Remove</button>}
            <button className={styles.spotButton} onClick={onPick} disabled={!aiOn}>
              {spot || event ? 'Choose another' : 'Choose a spot or event'}
            </button>
          </div>

          <div className={styles.groups}>
            {GROUPS.map((g) => (
              <section key={g.title} className={styles.group} style={{ '--c': g.color, '--rgb': g.rgb } as CSSProperties}>
                <h3 className={styles.groupTitle}>{g.title}</h3>
                {g.topics.map((t) => (
                  <button key={t.id} className={`${styles.topic} ${(event && active !== 'data' && active !== 'accuracy' ? EVENT_TOPIC[event.type] : active) === t.id ? styles.topicActive : ''}`}
                    onClick={() => (t.fixed ? showFixed(t) : load(t, spot, event))}
                    style={{ '--c': t.tint[0], '--rgb': t.tint[1],
                      ...(t.tint[2] ? { '--ibg': t.tint[2] } : {}) } as CSSProperties}
                    disabled={(!aiOn && !t.fixed) || (event !== null && g.title === 'Hazards' && EVENT_TOPIC[event.type] !== t.id)}>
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
