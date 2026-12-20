import "./globals.css";
import type { Metadata } from "next";
import Shell from "@/components/Shell";

export const metadata: Metadata = { title: "AI Football Betting Analyst", description: "Osobný AI analytik futbalových zápasov" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="sk">
      <body>
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
