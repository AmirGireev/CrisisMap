// Kleine Karten unten links: Hinweis bei keinem Brand und die Zusammenfassung der Fluchtroute.
import styles from './MapCards.module.css';
import { clockTime, describeEscape, minutesText, type RouteInfo } from './mapConfig';

type Props = {
  noFires: boolean;
  lastCheck: string | null;
  stale: boolean;
  onDismissEmpty: () => void;
  route: RouteInfo | null;
  onClearRoute: () => void;
};

function RouteCard({ route, onClear }: { route: RouteInfo; onClear: () => void }) {
  const found = route.state === 'ok';
  const close = found && route.fire_km != null && route.fire_km < 1;
  return (
    <div className={styles.card} role="status">
      <div className={styles.head}>
        <strong>{found ? 'Escape route found' : 'Escape route'}</strong>
        <button className={styles.link} onClick={onClear}>Clear route</button>
      </div>
      {found ? (
        <>
          <div className={styles.big}>{route.minutes} min <span>by car</span></div>
          {route.fire_km != null && (
            <div className={close ? styles.warn : undefined}>
              Closest to the fire: {route.fire_km} km{close ? '. This route passes very close to the fire.' : ''}
            </div>
          )}
          <div>
            {route.slack_min == null
              ? 'The fire does not reach the route within 12 h.'
              : `The fire may reach the route in ${minutesText(route.slack_min)}.`}
          </div>
          <div className={styles.note}>Estimate. Not an official evacuation order.</div>
        </>
      ) : (
        <div>{describeEscape(route)}</div>
      )}
    </div>
  );
}

export default function MapCards(p: Props) {
  return (
    <div className={styles.stack}>
      {p.route && <RouteCard route={p.route} onClear={p.onClearRoute} />}
      {p.noFires && (
        <div className={styles.card} role="status">
          <div className={styles.head}>
            <strong>No active wildfires in Portugal right now</strong>
            <button className={styles.link} onClick={p.onDismissEmpty} aria-label="Dismiss">Close</button>
          </div>
          <div>
            {p.lastCheck ? `Satellite data checked at ${clockTime(p.lastCheck)}, updated about every 15 min.`
              : 'Waiting for the first data update.'}
          </div>
          {p.stale && <div className={styles.warn}>This data is older than 30 min and may be outdated.</div>}
        </div>
      )}
    </div>
  );
}
