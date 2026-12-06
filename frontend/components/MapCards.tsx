// Kleine Karten unten links mit der Fluchtroute und dem Hinweis zum Setzen von Test-Bränden.
import styles from './MapCards.module.css';
import { MAX_TEST_FIRES, describeEscape, minutesText, type RouteInfo } from './mapConfig';

type Props = {
  route: RouteInfo | null;
  onClearRoute: () => void;
  placing: boolean;
  testCount: number;
  onDonePlacing: () => void;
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

function PlacingCard({ count, onDone }: { count: number; onDone: () => void }) {
  return (
    <div className={`${styles.card} ${styles.placing}`} role="status">
      <div className={styles.head}>
        <strong>Place test fires ({count}/{MAX_TEST_FIRES})</strong>
        <button className={styles.link} onClick={onDone}>Done</button>
      </div>
      <div>Click on the map. Only you see them, they vanish on reload.</div>
      <div className={styles.note}>Turn on Forecast to see how they spread (estimate).</div>
    </div>
  );
}

export default function MapCards(p: Props) {
  return (
    <div className={styles.stack}>
      {p.placing && <PlacingCard count={p.testCount} onDone={p.onDonePlacing} />}
      {p.route && <RouteCard route={p.route} onClear={p.onClearRoute} />}
    </div>
  );
}
