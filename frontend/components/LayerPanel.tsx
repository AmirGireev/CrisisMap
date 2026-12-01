// Seitenleiste rechts mit allen Ebenen als Schalter, Legende und Hinweisen.
'use client';
import type { ReactNode } from 'react';
import styles from './LayerPanel.module.css';
import {
  EVENT_TYPES, HOURS, HOUR_LABELS, PLACE_COLOR, PLACE_LABEL, PROTECTED_COLOR,
  type ProtectedInfo, type Toggles,
} from './mapConfig';

type Props = {
  on: Toggles;
  set: (key: keyof Toggles, value: boolean) => void;
  counts: Record<string, number>;
  hourIdx: number;
  setHourIdx: (i: number) => void;
  forecastNote: string;
  protectedInfo: ProtectedInfo | null;
  escapeNote: string;
  warnNote: string;
  status: string;
  open: boolean;
  setOpen: (o: boolean) => void;
};

function Row({ label, checked, onChange, color, square, badge }: {
  label: string; checked: boolean; onChange: (v: boolean) => void; color?: string;
  square?: boolean; badge?: ReactNode;
}) {
  return (
    <label className={styles.row}>
      {color && <span className={`${styles.swatch} ${square ? styles.swatchSquare : ''}`}
        style={{ background: color }} />}
      <span className={styles.rowLabel}>{label}</span>
      {badge !== undefined && <span className={styles.badge}>{badge}</span>}
      <input className={styles.switch} type="checkbox" checked={checked}
        onChange={(e) => onChange(e.target.checked)} />
    </label>
  );
}

// Pro Brand: ab wann die mögliche Zone ein Schutzgebiet erreichen kann
function firstHits(info: ProtectedInfo | null) {
  const best = new Map<string, { hours: number; areas: string[] }>();
  for (const z of info?.zones ?? []) {
    if (z.areas.length === 0) continue;
    const cur = best.get(z.cluster);
    if (!cur || z.hours < cur.hours) best.set(z.cluster, { hours: z.hours, areas: z.areas });
  }
  return [...best.values()];
}

export default function LayerPanel(p: Props) {
  const { on, set } = p;
  const hits = firstHits(p.protectedInfo);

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
            <Row key={t.id} label={t.label} color={t.color} checked={on[t.key]}
              onChange={(v) => set(t.key, v)} badge={p.counts[t.id] ?? 0} />
          ))}
          <Row label="Group nearby points" checked={on.group} onChange={(v) => set('group', v)} />
          {on.group && <div className={`${styles.note} ${styles.sub}`}>
            Numbers show grouped points. Zoom in or click a group to split it.
          </div>}
        </div>

        <div className={styles.section}>
          <div className={styles.sectionTitle}>Fire danger (estimates)</div>
          <Row label="Fire spread zones" checked={on.forecast} onChange={(v) => set('forecast', v)} />
          {on.forecast && (
            <div className={styles.sub}>
              <input className={styles.slider} type="range" min={0} max={HOURS.length - 1} step={1}
                value={p.hourIdx} onChange={(e) => p.setHourIdx(Number(e.target.value))}
                aria-label="Forecast time" />
              <div className={styles.scale}>{HOUR_LABELS.map((l) => <span key={l}>{l}</span>)}</div>
              <div className={styles.chips}>
                <span className={styles.chip}>
                  <span className={`${styles.swatch} ${styles.swatchSquare}`} style={{ background: 'rgba(224,49,49,0.55)' }} />
                  Likely zone
                </span>
                <span className={styles.chip}>
                  <span className={`${styles.swatch} ${styles.swatchSquare}`} style={{ background: 'rgba(250,82,82,0.3)' }} />
                  Possible zone
                </span>
                <span className={styles.chip}>
                  <span className={`${styles.swatch} ${styles.swatchSquare}`} style={{ background: '#f76707' }} />
                  Touches a protected area
                </span>
              </div>
              <div className={styles.note}>{p.forecastNote} · Wind data: Open-Meteo</div>
            </div>
          )}

          <Row label="Escape route (click on the map)" checked={on.escape} onChange={(v) => set('escape', v)} />
          {on.escape && (
            <div className={styles.sub}>
              <span className={styles.chip}>
                <span className={styles.swatch} style={{ background: '#2b8a3e', width: 18, height: 4, borderRadius: 2 }} />
                Route that stays ahead of the fire
              </span>
              <div className={styles.note}>
                {p.escapeNote || 'Click anywhere in Portugal to find a way out of the fire zones.'}
              </div>
            </div>
          )}

          <Row label="Village warnings" checked={on.warn} onChange={(v) => set('warn', v)} />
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
          <div className={styles.sectionTitle}>Protected areas</div>
          <Row label="Protected areas (Natura 2000)" color={PROTECTED_COLOR} square
            checked={on.protectedAreas} onChange={(v) => set('protectedAreas', v)} />
          {p.protectedInfo?.available && (
            <div className={`${styles.note} ${styles.sub}`}>
              {hits.length === 0
                ? 'No fire is expected to reach a protected area. Warnings appear here automatically.'
                : hits.map((h, i) => (
                  <div key={i}>
                    Fire may reach {h.areas.slice(0, 2).join(', ')} {h.hours === 0 ? 'now' : `within ${h.hours} h`} (estimate)
                  </div>
                ))}
            </div>
          )}
        </div>
      </div>

      <div className={styles.footer}>
        <div>{p.status}</div>
        <div>
          Estimates only. Not an official warning: follow the fire service and civil protection.
        </div>
        <div>Data: NASA FIRMS, USGS, GDACS, Open-Meteo, OpenStreetMap, EEA Natura 2000.</div>
      </div>
    </div>
  );
}
