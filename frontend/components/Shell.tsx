"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { ReactNode, useEffect, useState } from "react";
import { TOKEN_KEY } from "@/lib/api";

const NAV = [
  ["/", "Dashboard"],
  ["/matches", "Today's Matches"],
  ["/predictions", "AI Predictions"],
  ["/value-bets", "Best Value Bets"],
  ["/analysis", "Match Analysis"],
  ["/performance", "Performance"],
  ["/learning", "Learning Center"],
  ["/bankroll", "Bankroll"],
  ["/history", "History"],
  ["/settings", "Settings"],
];

export default function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const [ready, setReady] = useState(false);
  useEffect(() => {
    if (path !== "/login" && !localStorage.getItem(TOKEN_KEY)) router.replace("/login");
    else setReady(true);
  }, [path, router]);
  if (path === "/login") return <>{children}</>;
  if (!ready) return null;
  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-56 shrink-0 flex-col border-r border-pitch-700 bg-pitch-900 p-4 md:flex">
        <div className="mb-6">
          <div className="text-lg font-bold tracking-tight">
            <span className="text-turf-400">AI</span> Football Analyst
          </div>
          <div className="text-xs text-slate-500">dátovo, nie pocitovo</div>
        </div>
        <nav className="flex flex-1 flex-col gap-0.5">
          {NAV.map(([href, label]) => {
            const active = href === "/" ? path === "/" : path.startsWith(href);
            return (
              <Link key={href} href={href} className={`rounded-lg px-3 py-2 text-sm ${active ? "bg-pitch-700 text-turf-400" : "text-slate-300 hover:bg-pitch-800"}`}>
                {label}
              </Link>
            );
          })}
        </nav>
        <button
          className="btn-ghost mt-4"
          onClick={() => {
            localStorage.removeItem(TOKEN_KEY);
            router.replace("/login");
          }}
        >
          Odhlásiť
        </button>
        <p className="mt-4 text-[10px] leading-snug text-slate-500">Žiadna predikcia nie je istota. Systém negarantuje zisk.</p>
      </aside>
      <div className="flex-1">
        <nav className="flex gap-2 overflow-x-auto border-b border-pitch-700 bg-pitch-900 p-2 md:hidden">
          {NAV.map(([href, label]) => (
            <Link key={href} href={href} className="whitespace-nowrap rounded px-2 py-1 text-xs text-slate-300">
              {label}
            </Link>
          ))}
        </nav>
        <main className="mx-auto max-w-7xl p-4 md:p-6">{children}</main>
      </div>
    </div>
  );
}
