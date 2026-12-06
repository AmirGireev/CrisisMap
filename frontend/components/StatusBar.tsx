// Kleine Statusleiste oben links mit Live-Punkt, Anzahl der Ereignisse, Abrufzeit und der aufklappbaren Schutzgebiets-Liste.
'use client';
import { useState } from 'react';
import Icon from './Icons';
import styles from './StatusBar.module.css';
import { EVENT_TYPES, clockTime } from './mapConfig';
import type { ProtectedAlert } from '../lib/hazardModel';

// Singular und Plural
const NOUN: Record<string, [string, string]> = {
  fire: ['fire', 'fires'], earthquake: ['quake', 'quakes'], storm: ['storm', 'storms'], flood: ['flood', 'floods'],
  temperature: ['temperature', 'temperature'],
};

type Props = {
  counts: Record<string, number>;
  reachable: boolean | null;
  lastCheck: string | null;
  stale: boolean;
  alerts: ProtectedAlert[];
};

// Status bestimmen
function state(p: Props): { label: string; dot: string } {
  if (p.reachable === null) return { label: 'Loading', dot: styles.dot };
  if (!p.reachable) return { label: 'Offline', dot: `${styles.dot} ${styles.dotBad}` };
  if (p.lastCheck === null) return { label: 'No data', dot: `${styles.dot} ${styles.dotWarn}` };
  if (p.stale) return { label: 'Delayed', dot: `${styles.dot} ${styles.dotWarn}` };
  return { label: 'Live', dot: `${styles.dot} ${styles.dotLive}` };
}

const when = (hours: number) => (hours === 0 ? 'now' : `within ${hours} h`);
function heat(hours: number): string {
  if (hours <= 3) return styles.hot;
  if (hours <= 6) return styles.warm;
  return styles.mild;
}

// Schutzgebiets-Hinweis
function AlertCard({ alerts }: { alerts: ProtectedAlert[] }) {
  const [open, setOpen] = useState(false);
  const first = alerts[0];
  const n = alerts.length;
  return (
    <div role="status" className={styles.alert}>
      <button className={styles.alertHead} onClick={() => setOpen(!open)} aria-expanded={open}
        aria-label="Protected areas that the fire may reach: show or hide the list">
        <span className={styles.alertIcon}><Icon name="shield" size={16} /></span>
        <span className={styles.alertText}>
          <strong>Fire may reach {n} protected area{n === 1 ? '' : 's'}</strong>
          <span>{open ? 'Estimate from the fire forecast' : `${first.area_name} · ${when(first.hours)}`}</span>
        </span>
        <span className={`${styles.alertChevron} ${open ? styles.alertChevronOpen : ''}`}>
          <Icon name="chevron" size={15} />
        </span>
      </button>
      {open && (
        <>
          <ul className={styles.alertList}>
            {alerts.map((a) => (
              <li key={a.area_code} className={styles.alertRow}>
                <span className={styles.alertName}>
                  {a.area_name}
                  <small>{a.area_code}</small>
                </span>
                <span className={`${styles.pill} ${heat(a.hours)}`}>{when(a.hours)}</span>
              </li>
            ))}
          </ul>
          <div className={styles.alertNote}>Estimates. Not an official warning.</div>
        </>
      )}
    </div>
  );
}

// Statusleiste
export default function StatusBar(p: Props) {
  const { label, dot } = state(p);
  return (
    <div className={styles.wrap}>
      <div className={styles.bar}>
        <span className={styles.live}>
          <span className={dot} />
          {label}
        </span>
        {EVENT_TYPES.map((t) => {
          const n = p.counts[t.id] ?? 0;
          return (
            <span key={t.id} className={styles.chip} style={{ opacity: n ? 1 : 0.55 }}>
              <span className={styles.chipDot} style={{ background: t.color }} />
              {n} {NOUN[t.id][n === 1 ? 0 : 1]}
            </span>
          );
        })}
        {p.lastCheck && <span className={styles.time}>checked {clockTime(p.lastCheck)}</span>}
      </div>
      {p.alerts.length > 0 && <AlertCard alerts={p.alerts} />}
    </div>
  );
}
