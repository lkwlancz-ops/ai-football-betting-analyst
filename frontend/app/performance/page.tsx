"use client";

import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card, ErrorBox, Loading, PeriodPicker, Stat, tone } from "@/components/ui";
import { useApi } from "@/components/useApi";
import { num, odds, pct, signedPct } from "@/lib/format";

export default function Performance() {
  const [period, setPeriod] = useState("all");
  const { data, error, loading } = useApi<any>(`/performance?period=${period}`);
  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">Performance</h1>
          <p className="text-sm text-slate-400">Prioritou je dlhodobý ROI, yield, CLV a kalibrácia – nie počet tipov ani percento úspešnosti.</p>
        </div>
        <PeriodPicker value={period} onChange={setPeriod} />
      </header>
      {loading && !data ? (
        <Loading />
      ) : error ? (
        <ErrorBox error={error} />
      ) : (
        <Body d={data} />
      )}
    </div>
  );
}

function Body({ d }: { d: any }) {
  const t = d.tips;
  return (
    <>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 lg:grid-cols-6">
        <Stat label="ROI (sim.)" value={signedPct(t.roi)} tone={tone(t.roi)} hint="flat 1 j./tip" />
        <Stat label="Yield" value={signedPct(t.yield)} tone={tone(t.yield)} />
        <Stat label="Profit (sim.)" value={`${num(t.profit)} j.`} tone={tone(t.profit)} />
        <Stat label="Priemerné CLV" value={signedPct(t.avg_clv)} tone={tone(t.avg_clv)} hint={`kladné v ${pct(t.clv_positive_share, 0)}`} />
        <Stat label="Tipy V / P" value={`${t.wins} / ${t.losses}`} hint={`úspešnosť ${pct(t.hit_rate)}`} />
        <Stat label="Priem. kurz / EV" value={odds(t.avg_odds)} hint={`EV ${signedPct(t.avg_ev)}`} />
      </div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Analyzované zápasy" value={d.analysed_matches} />
        <Stat label="Úspešnosť predikcií 1X2" value={pct(d.predictions.accuracy_1x2)} hint={`${d.predictions.final_predictions} finálnych predikcií`} />
        <Stat label="Log-loss / Brier" value={num(d.predictions.logloss_1x2, 3)} hint={`Brier ${num(d.predictions.brier_1x2, 3)}`} />
        <Stat label="Reálne stávky" value={`${num(d.bets.real.profit)} €`} tone={tone(d.bets.real.profit)} hint={`${d.bets.real.bets} stávok · paper ${num(d.bets.paper.profit)} €`} />
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Vývoj simulovaného profitu (j.)">
          <ResponsiveContainer width="100%" height={240}>
            <LineChart data={d.timeline}>
              <CartesianGrid stroke="#1c3329" strokeDasharray="3 3" />
              <XAxis dataKey="date" stroke="#64748b" fontSize={11} />
              <YAxis stroke="#64748b" fontSize={11} />
              <Tooltip contentStyle={{ background: "#0b1410", border: "1px solid #1c3329" }} />
              <Line dataKey="cumulative_profit" name="profit" stroke="#22c55e" dot={false} />
            </LineChart>
          </ResponsiveContainer>
        </Card>
        <Card title="Vývoj ROI">
          <ResponsiveContainer width="100%" height={240}>
            <LineChart data={d.timeline}>
              <CartesianGrid stroke="#1c3329" strokeDasharray="3 3" />
              <XAxis dataKey="date" stroke="#64748b" fontSize={11} />
              <YAxis stroke="#64748b" fontSize={11} tickFormatter={(v) => `${(v * 100).toFixed(0)}%`} />
              <Tooltip contentStyle={{ background: "#0b1410", border: "1px solid #1c3329" }} formatter={(v: any) => signedPct(v)} />
              <Line dataKey="roi" stroke="#38bdf8" dot={false} />
            </LineChart>
          </ResponsiveContainer>
        </Card>
      </div>
      <Breakdown title="Liga Performance Ranking" rows={d.by_league} showStatus />
      <div className="grid gap-4 lg:grid-cols-3">
        <Breakdown title="Podľa typu stávky" rows={d.by_market} />
        <Breakdown title="Podľa kurzu" rows={d.by_odds} />
        <Breakdown title="Podľa Confidence Score" rows={d.by_confidence} />
      </div>
    </>
  );
}

function Breakdown({ title, rows, showStatus }: { title: string; rows: any[]; showStatus?: boolean }) {
  return (
    <Card title={title}>
      {!rows.length ? (
        <p className="text-sm text-slate-400">Zatiaľ bez vyhodnotených tipov.</p>
      ) : (
        <>
          <ResponsiveContainer width="100%" height={Math.max(100, rows.length * 28)}>
            <BarChart data={rows} layout="vertical">
              <XAxis type="number" stroke="#64748b" fontSize={10} tickFormatter={(v) => `${(v * 100).toFixed(0)}%`} />
              <YAxis type="category" dataKey="key" stroke="#64748b" fontSize={11} width={110} />
              <Tooltip contentStyle={{ background: "#0b1410", border: "1px solid #1c3329" }} formatter={(v: any) => signedPct(v)} />
              <Bar dataKey="roi">
                {rows.map((r, i) => (
                  <Cell key={i} fill={(r.roi ?? 0) >= 0 ? "#22c55e" : "#f43f5e"} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
          <table className="tbl mt-2 text-xs">
            <thead>
              <tr>
                <th></th>
                <th>Tipy</th>
                <th>ROI</th>
                <th>CLV</th>
                <th>Kurz</th>
                {showStatus && <th>Stav</th>}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.key}>
                  <td>{r.key}</td>
                  <td className="num">{r.tips}</td>
                  <td className={`num ${(r.roi ?? 0) >= 0 ? "text-turf-400" : "text-rose-400"}`}>{signedPct(r.roi)}</td>
                  <td className="num">{signedPct(r.avg_clv)}</td>
                  <td className="num">{odds(r.avg_odds)}</td>
                  {showStatus && <td>{r.status}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </Card>
  );
}
