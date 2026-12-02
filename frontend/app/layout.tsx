// Grundgerüst jeder Seite mit Titel, Beschreibung und globalem Aussehen.
import type { Metadata } from "next";
import { IBM_Plex_Sans } from "next/font/google";
import "./globals.css";

const plex = IBM_Plex_Sans({ subsets: ["latin"], weight: ["400", "500", "600", "700"], display: "swap" });

export const metadata: Metadata = {
  title: "CrisisMap",
  description: "Live disaster map for Portugal with fire forecast",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={plex.className}>
      <body>{children}</body>
    </html>
  );
}
