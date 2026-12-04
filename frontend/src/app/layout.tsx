import type { Metadata } from "next";
import { Plus_Jakarta_Sans, Outfit, JetBrains_Mono } from "next/font/google";
import "./globals.css";
import { AuthGuard } from "@/components/AuthGuard";
import { NavBar } from "@/components/NavBar";

const jakarta = Plus_Jakarta_Sans({
  subsets: ["latin"],
  variable: "--font-sans",
  display: "swap",
});

const outfit = Outfit({
  subsets: ["latin"],
  variable: "--font-display",
  display: "swap",
});

const jetbrains = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "JobBuddy · AI Job Copilot",
  description: "AI-powered job application copilot — you stay in control.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="en"
      className={`${jakarta.variable} ${outfit.variable} ${jetbrains.variable}`}
    >
      <body className="min-h-screen antialiased">
        <AuthGuard>
          <NavBar />
          <main className="max-w-5xl mx-auto px-5 sm:px-6 py-8">{children}</main>
        </AuthGuard>
      </body>
    </html>
  );
}
