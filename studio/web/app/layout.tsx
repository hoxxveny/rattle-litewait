import type { Metadata } from "next";
import "./globals.css";
import { AuthProvider } from "@/lib/auth";
import { ThemeProvider, themeScript } from "@/lib/theme";

export const metadata: Metadata = {
  title: "Rattle Studio",
  description:
    "Write, compile and formally verify Rattle programs in your browser. The genuine Rattle toolchain runs on remote Linux workers, so you don't need a 16–32 GiB machine.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="font-sans antialiased">
        <ThemeProvider>
          <AuthProvider>{children}</AuthProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
