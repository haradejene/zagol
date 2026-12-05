import type { Viewport } from "next";
import { HomeLanding } from "@/components/home/HomeLanding";

// The home page keeps its pink browser bar; app screens use the calm canvas colour.
export const viewport: Viewport = { themeColor: "#EC5677" };

export default function HomePage() {
  return <HomeLanding />;
}
