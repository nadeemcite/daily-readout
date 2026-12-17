import type { Metadata, Viewport } from "next";
import "./styles/fonts.css";
import "./styles/edition.css";
import "./styles/app.css";

export const metadata: Metadata = {
  title: "Roz ka Akhbaar",
  robots: { index: false, follow: false },
  icons: { icon: "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>📰</text></svg>" },
};
export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#ffd23f", colorScheme: "only light" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
