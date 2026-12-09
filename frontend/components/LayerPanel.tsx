// Seitenleiste rechts mit allen Ebenen als Schalter, Legende und Hinweisen.
'use client';
import { useState, type ReactNode } from 'react';
import Icon from './Icons';
import styles from './LayerPanel.module.css';
import {
  EVENT_TYPES, HOURS, HOUR_LABELS, PLACE_COLOR, PLACE_LABEL, REPLAY_HOURS, SIM_SPEED, SIM_TURN,
  MAX_TEST_FIRES, clockTime, isOneOff, speedText, timeAgo, turnText, uniqueAlerts, windText,
  VALIDATION_MODEL, VALIDATION_REAL, ZONE_LEGEND,
  type EventGroup, type EventLayerType, type ProtectedInfo, type TestFire, type Toggles, type WindInfo,
} from './mapConfig';
import type { BenchmarkSummary, ValidationCase } from '../lib/hazardModel';

// Listen-Grenze
const MAX_LISTED = 6;

type Sim = { speed: number; turn: number };

type Props = {
  validation: ValidationCase[] | null;
  summary: BenchmarkSummary | null;
  on: Toggles;
  set: (key: keyof Toggles, value: boolean) => void;
  counts: Record<string, number>;
  hourIdx: number;
  setHourIdx: (i: number) => void;
  sim: Sim;
  setSim: (speed: number, turn: number) => void;
  forecastNote: string;
  wind: WindInfo | null;
  playing: boolean;
  setPlaying: (p: boolean) => void;
  replayStep: number;
  setReplayStep: (s: number) => void;
  replayPlaying: boolean;
  setReplayPlaying: (p: boolean) => void;
  replayText: string;
  groups: EventGroup[];
  endedGroups: EventGroup[];
  onPickEvent: (g: EventGroup) => void;
  testFires: TestFire[];
  placing: boolean;
  setPlacing: (p: boolean) => void;
  onFlyTo: (lon: number, lat: number) => void;
  onRemoveTest: (id: string) => void;
  onClearTests: () => void;
  protectedInfo: ProtectedInfo | null;
  warnNote: string;
  lastCheck: string | null;
  now: number;
  open: boolean;
  setOpen: (o: boolean) => void;
};

// Eine Zeile
function Row({ label, checked, onChange, icon, color, badge, alert }: {
  label: string; checked: boolean; onChange: (v: boolean) => void; icon: ReactNode;
  color?: string; badge?: ReactNode; alert?: boolean;
}) {
  return (
    <label className={styles.row}>
      <span className={styles.icon} style={color ? { color } : undefined}>{icon}</span>
      <span className={styles.rowLabel}>{label}</span>
      {badge !== undefined && <span className={`${styles.badge} ${alert ? styles.badgeAlert : ''}`}>{badge}</span>}
      <input className={styles.switch} type="checkbox" checked={checked}
        onChange={(e) => onChange(e.target.checked)} />
    </label>
  );
}

// Ereignis-Zeile
function EventRow({ type, checked, onChange, badge, open, onToggle, placing, onPlace }: {
  type: EventLayerType; checked: boolean; onChange: (v: boolean) => void; badge: number; open: boolean;
  onToggle: () => void; placing?: boolean; onPlace?: () => void;
}) {
  return (
    <div className={styles.row}>
      <button className={`${styles.rowButton} ${styles.rowButtonStart}`} onClick={onToggle} aria-expanded={open}
        aria-label={`${type.label}: show or hide the list`}>
        <span className={styles.icon} style={{ color: type.color }}><Icon name={type.key} /></span>
        <span className={styles.rowLabel}>{type.label}</span>
      </button>
      {onPlace && (
        <button className={`${styles.plus} ${placing ? styles.plusOn : ''}`} onClick={onPlace} aria-pressed={placing}
          aria-label="Place test fires on the map" title="Place test fires (only visible to you)">
          <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.8"
            strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d={placing ? 'M2 6.5l2.8 2.8L10 3' : 'M6 1.5v9M1.5 6h9'} />
          </svg>
        </button>
      )}
      <button className={`${styles.rowButton} ${styles.rowButtonEnd}`} onClick={onToggle} tabIndex={-1} aria-hidden="true">
        <span className={styles.badge}>{badge}</span>
        <span className={`${styles.chevron} ${open ? styles.chevronOpen : ''}`}><Icon name="chevron" size={14} /></span>
      </button>
      <input className={styles.switch} type="checkbox" checked={checked} aria-label={`Show ${type.label} on the map`}
        onChange={(e) => onChange(e.target.checked)} />
    </div>
  );
}

// Test-Brände
function TestList({ tests, onFlyTo, onRemove, onClear }: {
  tests: TestFire[]; onFlyTo: (lon: number, lat: number) => void; onRemove: (id: string) => void; onClear: () => void;
}) {
  if (tests.length === 0) return null;
  return (
    <>
      <div className={styles.endedTitle}>
        Test fires {tests.length}/{MAX_TEST_FIRES} (only you see them, gone on reload)
      </div>
      {tests.map((t, i) => (
        <div key={t.id} className={styles.testItem}>
          <button className={styles.event} onClick={() => onFlyTo(t.lon, t.lat)}>
            <span className={styles.eventDot} style={{ background: '#e8590c' }} />
            <span className={styles.eventText}>
              <span className={styles.eventTitle}>Test fire {i + 1}</span>
              <span className={styles.eventMeta}>{t.lat.toFixed(2)}, {t.lon.toFixed(2)}</span>
            </span>
          </button>
          <button className={styles.eventRemove} onClick={() => onRemove(t.id)} aria-label={`Remove test fire ${i + 1}`}>×</button>
        </div>
      ))}
      <button className={styles.reset} onClick={onClear}>Remove all test fires</button>
    </>
  );
}

// Ereignis-Liste
function EventList({ groups, ended, type, now, onPick, tests }: {
  groups: EventGroup[]; ended: EventGroup[]; type: EventLayerType; now: number; onPick: (g: EventGroup) => void;
  tests?: ReactNode;
}) {
  const shown = groups.filter((g) => g.type === type.id);
  const past = ended.filter((g) => g.type === type.id);
  const row = (g: EventGroup, isEnded: boolean) => (
    <button key={g.key} className={`${styles.event} ${isEnded ? styles.eventEnded : ''}`} onClick={() => onPick(g)}>
      <span className={`${styles.eventDot} ${isEnded ? styles.eventDotEnded : ''}`}
        style={isEnded ? { borderColor: type.color } : { background: type.color }} />
      <span className={styles.eventText}>
        <span className={styles.eventTitle}>{g.title}</span>
        <span className={styles.eventMeta}>
          {g.count > 1 ? `${g.count} hotspots · ` : ''}
          {isEnded && g.ended && !isOneOff(g.type) ? `ended ${timeAgo(g.ended, now)}` : timeAgo(g.newest, now)} · {g.detail ?? `strength ${g.severity.toFixed(1)}`}
        </span>
      </span>
    </button>
  );
  return (
    <div className={styles.events}>
      {shown.length === 0 && <div className={styles.note}>Nothing active right now.</div>}
      {shown.slice(0, MAX_LISTED).map((g) => row(g, false))}
      {shown.length > MAX_LISTED && <div className={styles.note}>and {shown.length - MAX_LISTED} more</div>}
      {tests}
      {past.length > 0 && (
        <div className={styles.endedTitle}>
          {isOneOff(type.id) ? 'In the last 7 days' : 'Ended in the last 7 days'} (hollow rings on the map)
        </div>
      )}
      {past.slice(0, MAX_LISTED).map((g) => row(g, true))}
      {past.length > MAX_LISTED && <div className={styles.note}>and {past.length - MAX_LISTED} more</div>}
    </div>
  );
}

// Wind-Regler
function SimPanel({ sim, setSim }: { sim: Sim; setSim: (speed: number, turn: number) => void }) {
  return (
    <div className={styles.sub}>
      <label className={styles.field}>
        <span>Wind strength: <b>{speedText(sim.speed)}</b></span>
        <input className={styles.slider} type="range" min={SIM_SPEED.min} max={SIM_SPEED.max} step={SIM_SPEED.step}
          value={sim.speed} aria-label="Wind strength factor"
          onChange={(e) => setSim(Number(e.target.value), sim.turn)} />
      </label>
      <label className={styles.field}>
        <span>Wind direction turned: <b>{turnText(sim.turn)}</b></span>
        <input className={styles.slider} type="range" min={SIM_TURN.min} max={SIM_TURN.max} step={SIM_TURN.step}
          value={sim.turn} aria-label="Wind direction change in degrees"
          onChange={(e) => setSim(sim.speed, Number(e.target.value))} />
      </label>
      <button className={styles.reset} onClick={() => setSim(SIM_SPEED.start, SIM_TURN.start)}>Reset</button>
      <div className={styles.chips}>
        <span className={styles.chip}>
          <span className={`${styles.swatch} ${styles.swatchSquare}`} style={{ background: ZONE_LEGEND.sim }} />
          New zone
        </span>
        <span className={styles.chip}>
          <span className={`${styles.swatch} ${styles.swatchSquare}`}
            style={{ background: 'transparent', border: '2px dashed #ced4da' }} />
          Current forecast
        </span>
      </div>
    </div>
  );
}

// Prüfung alter Brände
function ValidationPanel({ cases, summary, onFlyTo }: { cases: ValidationCase[] | null; summary: BenchmarkSummary | null; onFlyTo: (lon: number, lat: number) => void }) {
  if (!cases || cases.length === 0) return <div className={styles.sub}><div className={styles.note}>Not available right now.</div></div>;
  return (
    <div className={styles.sub}>
      <div className={styles.chips}>
        <span className={styles.chip}>
          <span className={`${styles.swatch} ${styles.swatchSquare}`} style={{ background: VALIDATION_REAL, opacity: 0.6 }} />
          Real burned area
        </span>
        <span className={styles.chip}>
          <span className={`${styles.swatch} ${styles.swatchSquare}`} style={{ background: ZONE_LEGEND.likely }} />
          Likely zone (estimate)
        </span>
        <span className={styles.chip}>
          <span className={`${styles.swatch} ${styles.swatchSquare}`} style={{ background: ZONE_LEGEND.possible }} />
          Possible zone (estimate)
        </span>
      </div>
      {cases.map((c) => (
        <button key={c.id} className={styles.event} onClick={() => onFlyTo(c.lon, c.lat)}>
          <span className={styles.eventDot} style={{ background: VALIDATION_MODEL }} />
          <span className={styles.eventText}>
            <span className={styles.eventTitle}>{c.name}</span>
            <span className={styles.eventMeta}>
              {c.covered_pct}% of the real area covered by the possible zone · {c.unburnt_pct}% of it did not burn
            </span>
          </span>
        </button>
      ))}
      {summary && (
        <div className={styles.note}>
          Median of {summary.n} other past fires (estimate): {Math.round(summary.covered_pct)}% of the real area covered · {Math.round(summary.unburnt_pct)}% of the zone did not burn.
        </div>
      )}
      <div className={styles.note}>
        Estimate: possible zone for as many hours as each fire lasted, with the real wind of that day. Real area: ICNF (final burn).
      </div>
    </div>
  );
}

// Seitenleiste
export default function LayerPanel(p: Props) {
  const { on, set } = p;
  const hits = uniqueAlerts(p.protectedInfo?.alerts ?? []);
  const [info, setInfo] = useState(false);
  const [listed, setListed] = useState<string | null>(null);

  if (!p.open) {
    return (
      <div className={`${styles.panel} ${styles.panelClosed}`}>
        <div className={styles.header}>
          <span className={styles.title}>CrisisMap</span>
          <button className={styles.collapse} onClick={() => p.setOpen(true)}>Layers</button>
        </div>
      </div>
    );
  }

  return (
    <div className={styles.panel}>
      <div className={styles.header}>
        <span className={styles.logo}><Icon name="fire" size={19} /></span>
        <div>
          <div className={styles.title}>CrisisMap Portugal</div>
          <div className={styles.subtitle}>Live hazards and fire forecast</div>
        </div>
        <button className={styles.collapse} onClick={() => p.setOpen(false)}>Hide</button>
      </div>

      <div className={styles.body}>
        <div className={styles.section}>
          <div className={styles.sectionTitle}>Live events</div>
          {EVENT_TYPES.map((t) => (
            <div key={t.id}>
              <EventRow type={t} checked={on[t.key]} onChange={(v) => set(t.key, v)} badge={p.counts[t.id] ?? 0}
                open={listed === t.id} onToggle={() => setListed(listed === t.id ? null : t.id)}
                placing={p.placing} onPlace={t.id === 'fire' ? () => p.setPlacing(!p.placing) : undefined} />
              {listed === t.id && (
                <EventList groups={p.groups} ended={p.endedGroups} type={t} now={p.now} onPick={p.onPickEvent}
                  tests={t.id === 'fire' ? (
                    <TestList tests={p.testFires} onFlyTo={p.onFlyTo} onRemove={p.onRemoveTest} onClear={p.onClearTests} />
                  ) : undefined} />
              )}
            </div>
          ))}
        </div>

        <div className={styles.section}>
          <div className={styles.sectionTitle}>Fire danger</div>
          <Row label="Forecast" icon={<Icon name="clock" />} checked={on.forecast} onChange={(v) => set('forecast', v)} />
          {on.forecast && (
            <div className={styles.sub}>
              <div className={styles.timeline}>
                <button className={styles.play} onClick={() => p.setPlaying(!p.playing)}
                  aria-label={p.playing ? 'Pause forecast animation' : 'Play forecast animation'}>
                  <Icon name={p.playing ? 'pause' : 'play'} size={14} />
                </button>
                <input className={styles.slider} type="range" min={0} max={HOURS.length - 1} step={1}
                  value={p.hourIdx} onChange={(e) => { p.setPlaying(false); p.setHourIdx(Number(e.target.value)); }}
                  aria-label="Forecast time" />
              </div>
              <div className={`${styles.scale} ${styles.scaleTimes}`}>
                {HOUR_LABELS.map((l, i) => (
                  <span key={l} className={i === p.hourIdx ? styles.scaleOn : undefined}>
                    {l}<small>{clockTime(p.now + HOURS[i] * 3_600_000)}</small>
                  </span>
                ))}
              </div>
              {p.wind && (
                <div className={styles.wind}>
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4"
                    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"
                    style={{ transform: `rotate(${p.wind.from + 180}deg)` }}>
                    <path d="M12 20V4M5 11l7-7 7 7" />
                  </svg>
                  Wind {windText(p.wind.kmh, p.wind.from)}
                </div>
              )}
              <div className={styles.chips}>
                <span className={styles.chip}>
                  <span className={`${styles.swatch} ${styles.swatchSquare}`} style={{ background: ZONE_LEGEND.likely }} />
                  Likely zone (estimate)
                </span>
                <span className={styles.chip}>
                  <span className={`${styles.swatch} ${styles.swatchSquare}`} style={{ background: ZONE_LEGEND.possible }} />
                  Possible zone (estimate)
                </span>
              </div>
              <div className={styles.note}>{p.forecastNote} · Wind data: Open-Meteo</div>
            </div>
          )}

          <Row label="Wind change" icon={<Icon name="sliders" />} checked={on.sim}
            onChange={(v) => set('sim', v)} />
          {on.sim && <SimPanel sim={p.sim} setSim={p.setSim} />}

          <Row label="Escape route (click on the map)" icon={<Icon name="route" />} checked={on.escape}
            onChange={(v) => set('escape', v)} />

          <Row label="Village warnings" icon={<Icon name="house" />} checked={on.warn} onChange={(v) => set('warn', v)} />
          {on.warn && (
            <div className={styles.sub}>
              <div className={styles.chips}>
                {Object.keys(PLACE_COLOR).map((k) => (
                  <span key={k} className={styles.chip}>
                    <span className={styles.swatch} style={{ background: PLACE_COLOR[k] }} />
                    {PLACE_LABEL[k]}
                  </span>
                ))}
              </div>
              <div className={styles.note}>{p.warnNote || 'Loading...'}</div>
            </div>
          )}
        </div>

        <div className={styles.section}>
          <div className={styles.sectionTitle}>More options</div>
          <Row label="Group nearby points" icon={<Icon name="group" />} checked={on.group} onChange={(v) => set('group', v)} />
          <Row label="Show minor events" icon={<Icon name="spark" />} checked={on.minor} onChange={(v) => set('minor', v)} />
          <Row label="Replay" icon={<Icon name="history" />} checked={on.replay}
            onChange={(v) => set('replay', v)} />
          {on.replay && (
            <div className={styles.sub}>
              <div className={styles.timeline}>
                <button className={styles.play} onClick={() => {
                  if (p.replayStep >= REPLAY_HOURS) p.setReplayStep(0);
                  p.setReplayPlaying(!p.replayPlaying);
                }} aria-label={p.replayPlaying ? 'Pause replay' : 'Play replay'}>
                  <Icon name={p.replayPlaying ? 'pause' : 'play'} size={14} />
                </button>
                <input className={styles.slider} type="range" min={0} max={REPLAY_HOURS} step={1}
                  value={p.replayStep} aria-label="Replay time"
                  onChange={(e) => { p.setReplayPlaying(false); p.setReplayStep(Number(e.target.value)); }} />
              </div>
              <div className={styles.note}>{p.replayText}</div>
            </div>
          )}
          <Row label="Wind flow in all areas" icon={<Icon name="wind" />} checked={on.wind}
            onChange={(v) => set('wind', v)} />
          <Row label="Protected areas (Natura 2000)" icon={<Icon name="shield" />}
            checked={on.protectedAreas} onChange={(v) => set('protectedAreas', v)}
            badge={hits.length > 0 ? hits.length : undefined} alert />
          <Row label="Accuracy check" icon={<Icon name="history" />} checked={on.validation}
            onChange={(v) => set('validation', v)} />
          {on.validation && <ValidationPanel cases={p.validation} summary={p.summary} onFlyTo={p.onFlyTo} />}
        </div>
      </div>

      <div className={styles.footer}>
        {info && (
          <div className={styles.info}>
            <div>{p.lastCheck ? `Data checked ${clockTime(p.lastCheck)} (Portugal time)` : 'Waiting for data'}</div>
            <div>Estimates only. Not an official warning: follow the fire service and civil protection.</div>
            <div>Data: NASA FIRMS, GDACS, IPMA, Open-Meteo, OpenStreetMap, Natura 2000, ICNF. AI text: Google Gemini.</div>
          </div>
        )}
        <button className={styles.infoButton} onClick={() => setInfo(!info)} aria-expanded={info}>
          {info ? 'Hide info' : 'Info'}
        </button>
      </div>
    </div>
  );
}
