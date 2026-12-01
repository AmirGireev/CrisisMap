// Kleine Statusleiste oben links mit Live-Punkt, Anzahl der Ereignisse und dem Schutzgebiets-Hinweis.
import styles from './StatusBar.module.css';
import { EVENT_TYPES } from './mapConfig';

const NOUN: Record<string, [string, string]> = {
  fire: ['fire', 'fires'], earthquake: ['quake', 'quakes'], storm: ['storm', 'storms'],
};

export default function StatusBar({ counts, status, alert }: {
  counts: Record<string, number>; status: string; alert: string;
}) {
  const live = status.startsWith('Updated');
  const bad = status.includes('not reachable');
  return (
    <div className={styles.wrap}>
      <div className={styles.bar}>
        <span className={styles.live}>
          <span className={`${styles.dot} ${live ? styles.dotLive : bad ? styles.dotBad : ''}`} />
          {live ? 'Live' : bad ? 'Offline' : 'Loading'}
        </span>
        {EVENT_TYPES.map((t) => {
          const n = counts[t.id] ?? 0;
          return (
            <span key={t.id} className={styles.chip} style={{ opacity: n ? 1 : 0.55 }}>
              <span className={styles.chipDot} style={{ background: t.color }} />
              {n} {NOUN[t.id][n === 1 ? 0 : 1]}
            </span>
          );
        })}
        {live && <span className={styles.time}>{status.replace('Updated ', '')}</span>}
      </div>
      {alert && <div role="status" className={styles.alert}>{alert}</div>}
    </div>
  );
}
