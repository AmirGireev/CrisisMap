// Seitenleiste rechts mit allen Ebenen als Schalter, Legende und Hinweisen.
'use client';
import type { ReactNode } from 'react';
import styles from './LayerPanel.module.css';
import {
  CATEGORY_LABEL, COMPASS, EVENT_TYPES, HAB_COLOR, HOURS, HOUR_LABELS, LEVELS, PLACE_COLOR,
  PLACE_LABEL, PROTECTED_COLOR, type HabitatInfo, type Refuge, type Toggles, type Wildlife,
  type WildlifeZone,
} from './mapConfig';

type Props = {
  on: Toggles;
  set: (key: keyof Toggles, value: boolean) => void;
  counts: Record<string, number>;
  hourIdx: number;
  setHourIdx: (i: number) => void;
  forecastNote: string;
  wildlife: Wildlife | null;
  refugeShown: Refuge[];
  refugeNote: string;
  escapeNote: string;
  warnNote: string;
  habitat: HabitatInfo | null;
  species: string;
  setSpecies: (s: string) => void;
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

const when = (h: number) => (h === 0 ? 'now' : `from +${h} h`);

// Pro Brand: ab wann hohe Gefahr oder ein getroffenes Schutzgebiet droht
function summarize(zones: WildlifeZone[]) {
  const byCluster = new Map<string, WildlifeZone[]>();
  for (const z of zones) byCluster.set(z.cluster, [...(byCluster.get(z.cluster) ?? []), z]);
  return [...byCluster.entries()].map(([cluster, list]) => {
    list.sort((a, b) => a.hours - b.hours);
    const high = list.find((z) => z.level === 'highly_critical');
    const hit = list.find((z) => z.level === 'critical');
    const unknown = list.every((z) => z.level === 'unknown');
    return { cluster, high, hit, unknown, last: list[list.length - 1],
      incomplete: list.some((z) => z.incomplete) };
  });
}

export default function LayerPanel(p: Props) {
  const { on, set } = p;
  const alerts = p.wildlife ? summarize(p.wildlife.zones) : [];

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
          <div className={styles.subtitle}>Live hazards and wildlife protection</div>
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
                  Zone touches a protected area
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
          <div className={styles.sectionTitle}>Wildlife protection</div>
          <Row label="Wildlife alerts (automatic)" checked={on.alerts} onChange={(v) => set('alerts', v)} />
          {on.alerts && (
            <div className={styles.sub}>
              <div className={styles.chips}>
                {LEVELS.map((l) => (
                  <span key={l.id} className={styles.chip}>
                    <span className={`${styles.swatch} ${styles.swatchSquare}`} style={{ background: l.color }} />
                    {l.label}
                  </span>
                ))}
              </div>
              {!p.wildlife && <div className={styles.note}>Checking active fires...</div>}
              {p.wildlife && !p.wildlife.available && (
                <div className={styles.warn}>Needs the Natura 2000 file, see the to-do in the README.</div>
              )}
              {p.wildlife?.available && alerts.length === 0 && (
                <div className={styles.note}>No active fire, so nothing threatens protected areas.</div>
              )}
              {p.wildlife?.available && alerts.map((a, i) => (
                <div key={a.cluster} className={styles.zone}>
                  <strong>Fire {i + 1}: {a.high
                    ? `High danger ${when(a.high.hours)}`
                    : a.hit ? `Protected area hit ${when(a.hit.hours)}`
                      : 'No protected area in reach (next 12 h)'}</strong>
                  {a.incomplete && <span className={styles.warn}> (data incomplete, still loading)</span>}
                  {(a.high ?? a.hit) && <div>Area: {(a.high ?? a.hit)!.areas.join(', ')}</div>}
                  {a.high && a.high.species.map((x) => (
                    <div key={x.name}>
                      <em>{x.name}</em> · {x.sightings} sightings · {CATEGORY_LABEL[x.category] ?? x.category}
                    </div>
                  ))}
                  {p.refugeShown.filter((r) => r.cluster === a.cluster).map((r) => (
                    <div key={r.code ?? r.name} className={styles.refuge}>
                      Possible refuge (estimate): {r.name}, about {r.distance_km} km {COMPASS[Math.round(r.bearing_deg / 45) % 8]}.
                      Straight line, not a route.
                    </div>
                  ))}
                </div>
              ))}
              {p.refugeNote && <div className={styles.note}>{p.refugeNote}</div>}
              <div className={styles.note}>
                Estimate: a fire zone that reaches the home of endangered mammals or reptiles raises the alarm automatically.
              </div>
            </div>
          )}

          <Row label="Protected areas (Natura 2000)" color={PROTECTED_COLOR} square checked={on.protectedAreas}
            onChange={(v) => set('protectedAreas', v)} />

          <Row label="Endangered mammals and reptiles" color={HAB_COLOR} square checked={on.habitat}
            onChange={(v) => set('habitat', v)} />
          {on.habitat && (
            <div className={styles.sub}>
              <select className={styles.select} value={p.species} aria-label="Species filter"
                onChange={(e) => p.setSpecies(e.target.value)}>
                <option value="">All species</option>
                {(p.habitat?.species ?? []).map((s) => (
                  <option key={s.name} value={s.name}>
                    {s.name} ({s.category}, {s.sightings})
                  </option>
                ))}
              </select>
              <div className={styles.note}>
                {!p.habitat ? 'Loading...' : !p.habitat.available
                  ? 'Needs the Natura 2000 file, see the to-do in the README.'
                  : p.habitat.filling
                    ? `Collecting sightings: ${p.habitat.done} of ${p.habitat.total} areas (first time only, the map fills in as data arrives).`
                    : 'Squares inside protected areas with at least 5 sightings since 2015. Click a square for details.'}
              </div>
              <div className={styles.note}>
                Only critically endangered and endangered mammals and reptiles. Estimate from sightings (GBIF), not live positions. Rare species are often hidden or blurred on purpose.
              </div>
            </div>
          )}
        </div>
      </div>

      <div className={styles.footer}>
        <div>{p.status}</div>
        <div>
          Estimates only. Not an official warning: follow the fire service and civil protection.
        </div>
        <div>Data: NASA FIRMS, USGS, GDACS, Open-Meteo, GBIF, OpenStreetMap, EEA Natura 2000.</div>
      </div>
    </div>
  );
}
