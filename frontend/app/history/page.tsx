"use client";

import { useState } from "react";
import { Card, ErrorBox, Loading, MatchLink } from "@/components/ui";
import { useApi } from "@/components/useApi";
import { dateTime, odds, pct, pickLabel, signedPct } from "@/lib/format";

export default function History() {
  const [onlyTips, setOnlyTips] = useState(true);
  const { data, error, loading } = useApi<any[]>(`/history?only_tips=${onlyTips}`);
  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold">History</h1>
          <p className="text-sm text-slate-400">Finálne predikcie uložené pred výkopom s časovou pečiatkou. Nikdy sa spätne neupravujú.</p>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={onlyTips} onChange={(e) => setOnlyTips(e.target.checked)} /> iba odporúčané tipy
        </label>
      </header>
      <Card>
        {loading && !data ? (
          <Loading />
        ) : error ? (
          <ErrorBox error={error} />
        ) : (
          <div className="overflow-x-auto">
            <table className="tbl text-xs">
              <thead>
                <tr>
                  <th>Zápas</th>
                  <th>Predikcia vytvorená</th>
                  <th>Tip</th>
                  <th>Pravdep.</th>
                  <th>Kurz</th>
                  <th>Fair</th>
                  <th>EV</th>
                  <th>CS</th>
                  <th>Výsledok</th>
                  <th>Uzáv. kurz</th>
                  <th>CLV</th>
                  <th>Profit (j.)</th>
                </tr>
              </thead>
              <tbody>
                {data!.map((r) => (
                  <tr key={r.id}>
                    <td className="whitespace-nowrap">
                      <span className="text-slate-400">{dateTime(r.kickoff)}</span>{" "}
                      <MatchLink id={r.match_id}>
                        {r.home} – {r.away}
                      </MatchLink>
                      {r.status === "finished" && <span className="num ml-1 text-slate-400">({r.home_goals}:{r.away_goals})</span>}
                    </td>
                    <td className="num whitespace-nowrap">{dateTime(r.prediction_created_at)}</td>
                    <td>{pickLabel(r)}</td>
                    <td className="num">{pct(r.probability)}</td>
                    <td className="num">{odds(r.best_price)}</td>
                    <td className="num">{odds(r.fair_odds)}</td>
                    <td className="num">{signedPct(r.ev)}</td>
                    <td className="num">{r.confidence}</td>
                    <td className={r.result?.outcome === "win" ? "text-turf-400" : r.result?.outcome === "loss" ? "text-rose-400" : ""}>{r.result?.outcome ?? "čaká"}</td>
                    <td className="num">{odds(r.result?.closing_price)}</td>
                    <td className="num">{signedPct(r.result?.clv)}</td>
                    <td className="num">{r.result?.profit_flat !== undefined && r.result?.profit_flat !== null ? r.result.profit_flat.toFixed(2) : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
