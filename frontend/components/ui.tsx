"use client";

import Link from "next/link";
import { ReactNode } from "react";
import { pct } from "@/lib/format";

export function Card({ title, children, className = "", action }: { title?: string; children: ReactNode; className?: string; action?: ReactNode }) {
  return (
    <section className={`card ${className}`}>
      {(title || action) && (
        <div className="mb-3 flex items-center justify-between">
          {title && <h2 className="card-title !mb-0">{title}</h2>}
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

export function Stat({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: ReactNode; tone?: "pos" | "neg" | "neutral" }) {
  const color = tone === "pos" ? "text-turf-400" : tone === "neg" ? "text-rose-400" : "text-chalk";
  return (
    <div className="card">
      <div className="text-xs uppercase tracking-wide text-slate-400">{label}</div>
      <div className={`num mt-1 text-2xl font-semibold ${color}`}>{value}</div>
      {hint && <div className="mt-1 text-xs text-slate-500">{hint}</div>}
    </div>
  );
}

export const tone = (v?: number | null) => (v === null || v === undefined ? "neutral" : v > 0 ? "pos" : v < 0 ? "neg" : "neutral");

export function RiskBadge({ risk }: { risk?: string }) {
  const c = risk === "nízka" ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30" : risk === "stredná" ? "bg-amber-500/15 text-amber-300 border-amber-500/30" : "bg-rose-500/15 text-rose-300 border-rose-500/30";
  return <span className={`rounded border px-1.5 py-0.5 text-xs ${c}`}>riziko {risk ?? "–"}</span>;
}

export function ConfidenceBadge({ value }: { value?: number }) {
  if (value === undefined || value === null) return <span className="text-slate-500">–</span>;
  const c = value >= 80 ? "text-emerald-300 border-emerald-500/40" : value >= 70 ? "text-lime-300 border-lime-500/40" : value >= 60 ? "text-amber-300 border-amber-500/40" : "text-rose-300 border-rose-500/40";
  return <span title="Confidence Score = spoľahlivosť analýzy, nie pravdepodobnosť výhry" className={`num rounded border px-1.5 py-0.5 text-xs ${c}`}>CS {value}</span>;
}

export function VerdictBadge({ verdict }: { verdict?: string }) {
  return verdict === "BET" ? (
    <span className="rounded bg-turf-600 px-2 py-0.5 text-xs font-bold text-white">VALUE</span>
  ) : (
    <span className="rounded border border-slate-600 px-2 py-0.5 text-xs font-bold text-slate-300">NO BET</span>
  );
}

export function ProbBar({ h, d, a }: { h: number; d: number; a: number }) {
  return (
    <div className="w-full min-w-[160px]">
      <div className="flex h-2 overflow-hidden rounded-full bg-pitch-800">
        <div className="bg-turf-500" style={{ width: `${h * 100}%` }} />
        <div className="bg-slate-500" style={{ width: `${d * 100}%` }} />
        <div className="bg-sky-500" style={{ width: `${a * 100}%` }} />
      </div>
      <div className="num mt-1 flex justify-between text-[11px] text-slate-400">
        <span>1 {pct(h, 0)}</span>
        <span>X {pct(d, 0)}</span>
        <span>2 {pct(a, 0)}</span>
      </div>
    </div>
  );
}

export function MatchLink({ id, children }: { id: number; children: ReactNode }) {
  return (
    <Link href={`/analysis/${id}`} className="hover:text-turf-400 hover:underline">
      {children}
    </Link>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-lg border border-dashed border-pitch-600 p-6 text-center text-sm text-slate-400">{children}</div>;
}

export function Loading() {
  return <div className="animate-pulse p-6 text-sm text-slate-400">Načítavam…</div>;
}

export function ErrorBox({ error }: { error: string }) {
  return <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200">{error}</div>;
}

export function PeriodPicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const opts = [["7", "7 dní"], ["30", "30 dní"], ["90", "90 dní"], ["all", "Celá história"]];
  return (
    <div className="flex gap-1 rounded-lg border border-pitch-700 bg-pitch-900 p-1">
      {opts.map(([v, l]) => (
        <button key={v} onClick={() => onChange(v)} className={`rounded-md px-3 py-1 text-sm ${value === v ? "bg-turf-600 text-white" : "text-slate-300 hover:bg-pitch-800"}`}>
          {l}
        </button>
      ))}
    </div>
  );
}
