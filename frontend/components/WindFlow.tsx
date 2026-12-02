// Feine Linien, die langsam in Windrichtung ziehen: immer um Brände, auf Wunsch auch über ganz Portugal.
'use client';
import { useEffect, useRef } from 'react';
import type { Map as MapLibreMap } from 'maplibre-gl';
import { LAND, type WindInfo, type WindSource } from './mapConfig';

type Particle = { wind: WindInfo; src: WindSource | null; x: number; y: number; life: number; max: number;
  trail: [number, number][] };

const PER_FIRE = 110;
const TRAIL = 7;

function nearestWind(map: MapLibreMap, grid: WindSource[], x: number, y: number): WindInfo {
  const at = map.unproject([x, y]);
  const cos = Math.cos(at.lat * Math.PI / 180);
  let best = grid[0];
  let bestDist = Infinity;
  for (const g of grid) {
    const d = ((g.lon - at.lng) * cos) ** 2 + (g.lat - at.lat) ** 2;
    if (d < bestDist) {
      bestDist = d;
      best = g;
    }
  }
  return best;
}

// Entweder nahe einem Brand (mit dessen Wind) oder irgendwo im Bild (mit dem Wind des nächsten Rasterpunkts)
function spawn(map: MapLibreMap, src: WindSource | null, grid: WindSource[], spread: boolean): Particle {
  let x: number;
  let y: number;
  if (src) {
    const o = map.project([src.lon, src.lat]);
    const radius = 55 * 2 ** Math.max(0, Math.min(map.getZoom(), 12) - 8);
    const angle = Math.random() * Math.PI * 2;
    const dist = Math.sqrt(Math.random()) * radius;
    x = o.x + Math.cos(angle) * dist;
    y = o.y + Math.sin(angle) * dist;
  } else {
    // Nur über Portugal (mit etwas Rand), im Meer und in den Nachbarländern gibt es keine Linien
    const box = map.getContainer();
    const [[west, south], [east, north]] = LAND;
    x = Math.random() * box.clientWidth;
    y = Math.random() * box.clientHeight;
    for (let i = 0; i < 12; i++) {
      const at = map.unproject([x, y]);
      if (at.lng > west - 0.3 && at.lng < east + 0.3 && at.lat > south - 0.3 && at.lat < north + 0.3) break;
      x = Math.random() * box.clientWidth;
      y = Math.random() * box.clientHeight;
    }
  }
  const wind = src ?? nearestWind(map, grid, x, y);
  return { wind, src, x, y, life: spread ? Math.random() * 3 : 0, max: 2 + Math.random() * 1.8, trail: [] };
}

export default function WindFlow({ map, fireSources, area }: {
  map: MapLibreMap | null; fireSources: WindSource[]; area: WindSource[] | null;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const active = fireSources.length > 0 || (area?.length ?? 0) > 0;

  useEffect(() => {
    const canvas = ref.current;
    if (!map || !canvas || !active) return;
    const ctx = canvas.getContext('2d')!;
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const grid = area ?? [];
    let particles: Particle[] = [];
    let raf = 0;
    let last = 0;

    const clear = () => ctx.clearRect(0, 0, canvas.width, canvas.height);
    const seed = () => {
      canvas.width = map.getContainer().clientWidth;
      canvas.height = map.getContainer().clientHeight;
      const fires = fireSources.flatMap((s) => Array.from({ length: PER_FIRE }, () => spawn(map, s, grid, true)));
      const everywhere = grid.length
        ? Array.from({ length: Math.min(350, Math.max(60, Math.round(canvas.width * canvas.height / 4500))) },
          () => spawn(map, null, grid, true))
        : [];
      particles = [...fires, ...everywhere];
    };
    const step = (dt: number) => {
      clear();
      const zoomScale = 0.4 + 0.6 * 2 ** Math.max(0, Math.min(map.getZoom(), 12) - 8);
      particles = particles.map((old) => {
        const p = old.life > old.max ? spawn(map, old.src, grid, false) : old;
        p.life += dt;
        const bearing = ((p.wind.from + 180) % 360) * Math.PI / 180;
        const speed = (10 + p.wind.kmh * 3.2) * zoomScale;
        p.x += Math.sin(bearing) * speed * dt;
        p.y -= Math.cos(bearing) * speed * dt;
        p.trail.push([p.x, p.y]);
        if (p.trail.length > TRAIL) p.trail.shift();
        ctx.beginPath();
        p.trail.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
        ctx.strokeStyle = `rgba(20, 80, 170, ${0.55 * Math.sin(Math.PI * Math.min(p.life / p.max, 1))})`;
        ctx.lineWidth = 1.8;
        ctx.lineCap = 'round';
        ctx.stroke();
        return p;
      });
    };
    const tick = (now: number) => {
      raf = requestAnimationFrame(tick);
      step(Math.min((now - last) / 1000, 0.1));
      last = now;
    };

    seed();
    if (still) {
      for (let i = 0; i < 40; i++) step(0.1);
    } else {
      raf = requestAnimationFrame(tick);
    }
    map.on('movestart', clear);
    map.on('moveend', seed);
    map.on('resize', seed);
    return () => {
      cancelAnimationFrame(raf);
      map.off('movestart', clear);
      map.off('moveend', seed);
      map.off('resize', seed);
      clear();
    };
  }, [map, fireSources, area, active]);

  return (
    <canvas ref={ref} aria-hidden="true"
      style={{ position: 'absolute', inset: 0, zIndex: 2, pointerEvents: 'none', display: active ? 'block' : 'none' }} />
  );
}
