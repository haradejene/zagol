import type { Metadata, Viewport } from "next";
import { PwaProvider } from "@/components/layout";
// Self-hosted variable fonts (Latin + Ge'ez script); bundled, never fetched from a CDN.
import "@fontsource-variable/noto-sans";
import "@fontsource-variable/noto-sans-ethiopic";
import "./globals.css";

export const metadata: Metadata = {
  title: "Zagol — Digital Safety & Evidence Protection",
  description:
    "Confidential digital safety, anonymous threat check, perceptual photo protection, and encrypted evidence vault.",
  manifest: "/manifest.json",
  icons: {
    icon: [
      { url: "/icons/icon-192.svg", type: "image/svg+xml" },
      { url: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
    ],
    // iPhone "Add to Home Screen" ignores SVG and manifest icons: it needs this PNG.
    apple: { url: "/icons/apple-touch-icon.png", sizes: "180x180" },
  },
  appleWebApp: { title: "Zagol", capable: true, statusBarStyle: "default" },
};

export const viewport: Viewport = {
  themeColor: "#FAF7F4",
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="min-h-full antialiased">
      <body className="min-h-[100dvh] flex flex-col bg-canvas text-ink">
        <PwaProvider>{children}</PwaProvider>
      </body>
    </html>
  );
}
