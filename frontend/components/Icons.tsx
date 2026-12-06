// Kleine Linien-Symbole für die Seitenleiste.
const PATHS: Record<string, string> = {
  fire: 'M12 3c.6 3 4 5 4 9.5a4 4 0 0 1-8 0c0-1.7.7-3 1.8-4C10 11 11.5 8 12 3z',
  quake: 'M2 12h4l3-8 4 16 3-8h6',
  storm: 'M7 17a4 4 0 0 1-.5-8A6 6 0 0 1 18 9.5 4 4 0 0 1 17.5 17zM11 13l-2 4h4l-2 4',
  group: 'M6 6h.01M12 6h.01M18 6h.01M6 12h.01M12 12h.01M18 12h.01M6 18h.01M12 18h.01M18 18h.01',
  clock: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2',
  route: 'M5 19c0-6 4-4 7-7s2-6 7-6m-3-3 3 3-3 3',
  house: 'M4 11l8-7 8 7M6 10v10h12V10',
  play: 'M8 5v14l11-7z',
  wind: 'M3 8h11a3 3 0 1 0-3-3M3 12h16a3 3 0 1 1-3 3M3 16h7',
  history: 'M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M12 7v5l3 2',
  pause: 'M9 5v14M15 5v14',
  shield: 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z',
  sliders: 'M4 7h10M18 7h2M4 17h2M10 17h10M14 4v6M6 14v6',
  doc: 'M6 3h9l4 4v14H6zM14 3v5h5M9 13h7M9 17h7',
  pin: 'M12 21s-7-6.2-7-11a7 7 0 0 1 14 0c0 4.8-7 11-7 11zM12 12.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z',
  flood: 'M12 3c3 4 6 7 6 10.5a6 6 0 0 1-12 0C6 10 9 7 12 3zM3 20c2-1.5 4-1.5 6 0s4 1.5 6 0 4-1.5 6 0',
  temperature: 'M14 14.8V5a2 2 0 0 0-4 0v9.8a4 4 0 1 0 4 0zM12 9v7',
  chevron: 'M6 9l6 6 6-6',
  spark: 'M12 3l2.2 6.3L21 12l-6.8 2.7L12 21l-2.2-6.3L3 12l6.8-2.7z',
};

export default function Icon({ name, size = 17 }: { name: keyof typeof PATHS; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth={name === 'group' ? 3 : 1.8} strokeLinecap="round" strokeLinejoin="round"
      aria-hidden="true" style={{ flex: 'none' }}>
      <path d={PATHS[name]} />
    </svg>
  );
}
