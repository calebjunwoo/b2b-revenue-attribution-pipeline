import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = { title: "Revenue Intelligence", robots: { index: false, follow: false } };

const NAV = [["/", "Overview"], ["/funnel", "Source/Campaign Funnel"], ["/coverage", "Match Coverage"],
  ["/pipeline", "Pipeline Quality"], ["/health", "Data Health"]] as const;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ko">
      <body>
        <header className="top">
          <span className="brand">Revenue Intelligence</span>
          <nav>{NAV.map(([href, label]) => <Link key={href} href={href} prefetch={false}>{label}</Link>)}</nav>
        </header>
        <main>{children}</main>
      </body>
    </html>
  );
}
