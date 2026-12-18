import type { Metadata } from "next";
import "@fontsource-variable/manrope";
import "@fontsource-variable/inter";
import "leaflet/dist/leaflet.css";
import "./styles.css";

export const metadata: Metadata = {
  title: "MediMatch | Your care workspace",
  description: "Understand your reports, prepare for a visit, and find care nearby or across India.",
};

export default function RootLayout({ children }: Readonly<{children: React.ReactNode}>) {
  return <html lang="en-IN"><body>{children}</body></html>;
}
