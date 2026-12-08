import type { Metadata, Viewport } from "next";
import { Plus_Jakarta_Sans } from "next/font/google";
import { cookies } from "next/headers";
import { Toaster } from "@/components/client";
import "./globals.css";

// One modern geometric face in a few weights; the big numbers are the light ones.
const sans = Plus_Jakarta_Sans({ subsets: ["latin", "latin-ext"], variable: "--font-face" });

export const metadata: Metadata = { title: { default: "Sample College", template: "%s · Sample College" }, description: "Student portal" };
export const viewport: Viewport = { width: "device-width", initialScale: 1 };

// The theme is a cookie, so the server draws the right one on the first paint. Dark unless the person chose light.
export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const theme = (await cookies()).get("theme")?.value === "light" ? "light" : "dark";
  return (
    <html lang="en" className={sans.variable} data-theme={theme}>
      <body className="font-sans antialiased">
        {children}
        <Toaster />
      </body>
    </html>
  );
}
