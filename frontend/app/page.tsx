// Startseite, die nur die Live-Karte zeigt.
'use client';
import dynamic from 'next/dynamic';

const HazardMap = dynamic(() => import('../components/HazardMap'), { ssr: false });

export default function Page() {
  return <HazardMap />;
}
