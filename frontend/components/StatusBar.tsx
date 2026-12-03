// Kleine Statusleiste oben links mit Live-Punkt, Anzahl der Ereignisse, Abrufzeit und dem Schutzgebiets-Hinweis.
import styles from './StatusBar.module.css';
import { EVENT_TYPES, clockTime } from './mapConfig';

const NOUN: Record<string, [string, string]> = {
  fire: ['fire', 'fires'], earthquake: ['quake', 'quakes'], storm: ['storm', 'storms'], flood: ['flood', 'floods'],
};

type Props = {
  counts: Record<string, number>;
  reachable: boolean | null;
  lastCheck: string | null;
  stale: boolean;
  alert: string;
};

function state(p: Props): { label: string; dot: string } {
  if (p.reachable === null) return { label: 'Loading', dot: styles.dot };
  if (!p.reachable) return { label: 'Offline', dot: `${styles.dot} ${styles.dotBad}` };
  if (p.lastCheck === null) return { label: 'No data', dot: `${styles.dot} ${styles.dotWarn}` };
  if (p.stale) return { label: 'Delayed', dot: `${styles.dot} ${styles.dotWarn}` };
  return { label: 'Live', dot: `${styles.dot} ${styles.dotLive}` };
}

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
      {p.alert && <div role="status" className={styles.alert}>{p.alert}</div>}
    </div>
  );
}
