import type { Metadata, Viewport } from "next";

// Disguise mode (FR-SAF-2): neutral name, icon and manifest. Nothing here mentions Zagol.
export const metadata: Metadata = {
  title: "Calendar",
  description: "Ethiopian calendar and date converter.",
  manifest: "/calendar.webmanifest",
  icons: {
    icon: [
      { url: "/icons/calendar.svg", type: "image/svg+xml" },
      { url: "/icons/calendar-192.png", sizes: "192x192", type: "image/png" },
    ],
    apple: { url: "/icons/calendar-apple-touch-icon.png", sizes: "180x180" },
  },
  appleWebApp: { title: "Calendar", capable: true, statusBarStyle: "default" },
};

export const viewport: Viewport = {
  themeColor: "#FFFFFF",
};

export default function CalendarLayout({ children }: { children: React.ReactNode }) {
  return <div className="min-h-[100dvh] bg-white text-slate-900">{children}</div>;
}
