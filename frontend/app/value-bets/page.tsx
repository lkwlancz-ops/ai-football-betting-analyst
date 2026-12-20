"use client";

import { Card, ConfidenceBadge, Empty, ErrorBox, Loading, MatchLink, RiskBadge } from "@/components/ui";
import { useApi } from "@/components/useApi";
import { dateTime, odds, pct, pickLabel, signedPct } from "@/lib/format";

export default function ValueBets() {
  const { data, error, loading } = useApi<any[]>("/value-bets");
  return (
    <div className="space-y-4">
      <header>
        <h1 className="text-2xl font-bold">Best Value Bets</h1>
        <p className="text-sm text-slate-400">Iba príležitosti, ktoré spĺňajú všetky kritériá (EV, Confidence, kurzové pásmo, rozdiel voči trhu, pamäť agenta). Zoradené podľa EV.</p>
      </header>
      <Card>
        {loading && !data ? (
          <Loading />
        ) : error ? (
          <ErrorBox error={error} />
        ) : !data?.length ? (
          <Empty>NO BET – momentálne žiadna príležitosť nespĺňa kritériá hodnoty.</Empty>
        ) : (
          <div className="overflow-x-auto">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Čas</th>
                  <th>Zápas</th>
                  <th>Tip</th>
                  <th>Kurz</th>
                  <th>Pravdep. AI</th>
                  <th>Fair kurz</th>
                  <th>Trh (bez marže)</th>
                  <th>EV</th>
                  <th>Value</th>
                  <th>Vklad (Kelly)</th>
                  <th>Kvalita</th>
                </tr>
              </thead>
              <tbody>
                {data.map((r, i) => (
                  <tr key={i}>
                    <td className="num whitespace-nowrap">{dateTime(r.kickoff)}</td>
                    <td className="whitespace-nowrap">
                      <MatchLink id={r.id}>
                        {r.home} – {r.away}
                      </MatchLink>
                      <div className="text-xs text-slate-500">{r.competition}</div>
                    </td>
                    <td className="font-medium text-turf-400">{pickLabel(r.pick)}</td>
                    <td className="num">
                      {odds(r.pick.best_price)}
                      <div className="text-xs text-slate-500">{r.pick.bookmaker}</div>
                    </td>
                    <td className="num">{pct(r.pick.probability)}</td>
                    <td className="num">{odds(r.pick.fair_odds)}</td>
                    <td className="num">{pct(r.pick.market_probability)}</td>
                    <td className="num text-turf-400">{signedPct(r.pick.ev)}</td>
                    <td className="num">{signedPct(r.pick.value_pct)}</td>
                    <td className="num">{pct(r.pick.stake_fraction, 2)} BR</td>
                    <td>
                      <div className="flex flex-col gap-1">
                        <ConfidenceBadge value={r.prediction.confidence} />
                        <RiskBadge risk={r.prediction.risk} />
                      </div>
                    </td>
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
