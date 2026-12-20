"use client";

import { ConfidenceBadge, Empty, MatchLink, ProbBar, RiskBadge, VerdictBadge } from "@/components/ui";
import { dateTime, num, odds, pct, pickLabel, signedPct } from "@/lib/format";

export default function MatchTable({ rows, empty = "Žiadne zápasy." }: { rows: any[]; empty?: string }) {
  if (!rows?.length) return <Empty>{empty}</Empty>;
  return (
    <div className="overflow-x-auto">
      <table className="tbl">
        <thead>
          <tr>
            <th>Čas</th>
            <th>Súťaž</th>
            <th>Zápas</th>
            <th>1X2</th>
            <th>xG</th>
            <th>O2.5</th>
            <th>BTTS</th>
            <th>Verdikt</th>
            <th>Tip</th>
            <th>Kvalita</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((m) => {
            const p = m.prediction;
            const main = p?.recommendation?.main;
            return (
              <tr key={m.id}>
                <td className="num whitespace-nowrap text-slate-300">{dateTime(m.kickoff)}</td>
                <td className="whitespace-nowrap text-slate-400">{m.competition}</td>
                <td className="whitespace-nowrap font-medium">
                  <MatchLink id={m.id}>
                    {m.home} – {m.away}
                  </MatchLink>
                  {m.status === "finished" && <span className="num ml-2 text-slate-400">{m.home_goals}:{m.away_goals}</span>}
                </td>
                <td>{p ? <ProbBar h={p.H} d={p.D} a={p.A} /> : <span className="text-slate-500">bez predikcie</span>}</td>
                <td className="num whitespace-nowrap">{p ? `${num(p.xg_home)} – ${num(p.xg_away)}` : "–"}</td>
                <td className="num">{p ? pct(p.over25, 0) : "–"}</td>
                <td className="num">{p ? pct(p.btts, 0) : "–"}</td>
                <td>{p && <VerdictBadge verdict={p.recommendation?.verdict} />}</td>
                <td className="whitespace-nowrap text-xs">
                  {main ? (
                    <>
                      <div className="font-medium text-turf-400">{pickLabel(main)}</div>
                      <div className="num text-slate-400">
                        @{odds(main.price)} · EV {signedPct(main.ev)}
                      </div>
                    </>
                  ) : (
                    <span className="text-slate-500">–</span>
                  )}
                </td>
                <td className="whitespace-nowrap">
                  {p && (
                    <div className="flex flex-col gap-1">
                      <ConfidenceBadge value={p.confidence} />
                      <RiskBadge risk={p.risk} />
                    </div>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
