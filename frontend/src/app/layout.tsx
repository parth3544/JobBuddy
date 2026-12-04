import type { Metadata, Viewport } from "next";
import { Bricolage_Grotesque, Public_Sans } from "next/font/google";
import "./globals.css";
import { AuthGuard } from "@/components/AuthGuard";
import { NavBar } from "@/components/NavBar";
import { AppMain } from "@/components/AppMain";

// Public Sans: a plain, very legible face made for government forms — this app
// lives inside application forms. Bricolage Grotesque gives headings a voice.
const publicSans = Public_Sans({
  subsets: ["latin"],
  variable: "--font-sans",
  display: "swap",
});

const bricolage = Bricolage_Grotesque({
  subsets: ["latin"],
  variable: "--font-display",
  display: "swap",
});

export const metadata: Metadata = {
  title: "JobBuddy — your job hunt, mostly done for you",
  description:
    "JobBuddy finds matching jobs, applies where it is safe, and asks you only when it needs you.",
  icons: {
    icon: [{ url: "/logo-v2.svg?v=3", type: "image/svg+xml" }],
    shortcut: "/logo-v2.svg?v=3",
    apple: "/logo-v2.svg?v=3",
  },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#F2F4F0",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${publicSans.variable} ${bricolage.variable}`}>
      <body className="min-h-screen antialiased">
        <AuthGuard>
          <NavBar />
          <AppMain>{children}</AppMain>
        </AuthGuard>
      </body>
    </html>
  );
}
