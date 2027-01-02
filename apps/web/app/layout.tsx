import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Clips AI | Local Clip Studio",
  description: "Find, review, and export short clips from local videos.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
