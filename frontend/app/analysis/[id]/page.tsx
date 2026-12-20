"use client";

import { use } from "react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card, ConfidenceBadge, Empty, ErrorBox, Loading, ProbBar, RiskBadge, VerdictBadge } from "@/components/ui";
import { useApi } from "@/components/useApi";
import { dateOnly, dateTime, num, odds, pct, pickLabel, signedPct, SELECTION_LABEL, MARKET_LABEL } from "@/lib/format";

export default function Analysis({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { data, error, loading } = useApi<any>(`/matches/${id}/analysis`);
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  const d = data;
  const m = d.match;
  const p = d.prediction;
  const rec = p?.recommendation;
  const f = p?.features || {};
  return (
    <div className="space-y-4">
      <header className="card">
        <div className="text-xs uppercase tracking-wide text-slate-400">
          {m.competition} · {dateTime(m.kickoff)} {m.round ? `· ${m.round}` : ""}
        </div>
        <div className="mt-1 flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-2xl font-bold">
            {m.home} <span className="text-slate-500">vs</span> {m.away}
            {m.status === "finished" && <span className="num ml-3 text-turf-400">{m.home_goals}:{m.away_goals}</span>}
          </h1>
          {p && (
            <div className="flex items-center gap-2">
              <VerdictBadge verdict={rec.verdict} />
              <ConfidenceBadge value={p.confidence} />
              <RiskBadge risk={p.risk} />
              <span className="text-xs text-slate-400">
                revízia {p.revision} · {p.stage}
                {p.is_final ? " · zamknutá" : ""} · {dateTime(p.created_at)}
              </span>
            </div>
          )}
        </div>
        {p?.confidence < 60 && <p className="mt-2 rounded bg-rose-500/10 p-2 text-sm text-rose-300">Nízko dôveryhodná analýza – nedostatočné alebo neaktuálne dáta.</p>}
      </header>

      {!p ? (
        <Empty>Pre tento zápas ešte neexistuje predikcia.</Empty>
      ) : (
        <>
          <div className="grid gap-4 lg:grid-cols-3">
            <Card title="Pravdepodobnosti" className="lg:col-span-2">
              <ProbBar h={p.probabilities["1X2"].H} d={p.probabilities["1X2"].D} a={p.probabilities["1X2"].A} />
              <div className="mt-4 grid grid-cols-1 gap-x-6 gap-y-1 text-sm md:grid-cols-2 xl:grid-cols-3">
                <Kv k="Očakávané góly" v={`${num(p.lambda_home)} – ${num(p.lambda_away)}`} />
                {["1.5", "2.5", "3.5"].map((l) => (
                  <Kv key={l} k={`Over/Under ${l}`} v={`${pct(p.probabilities.OU[l].OVER, 0)} / ${pct(p.probabilities.OU[l].UNDER, 0)}`} />
                ))}
                <Kv k="BTTS áno/nie" v={`${pct(p.probabilities.BTTS.YES, 0)} / ${pct(p.probabilities.BTTS.NO, 0)}`} />
                <Kv k="1X / 12 / X2" v={`${pct(p.probabilities.DC["1X"], 0)} / ${pct(p.probabilities.DC["12"], 0)} / ${pct(p.probabilities.DC.X2, 0)}`} />
                <Kv k="DNB 1 / 2" v={`${pct(p.probabilities.DNB.H, 0)} / ${pct(p.probabilities.DNB.A, 0)}`} />
                <Kv k="AH −1.5 domáci" v={pct(p.probabilities.AH["-1.5"].H, 0)} />
              </div>
              <div className="mt-4">
                <div className="card-title">Presné výsledky</div>
                <div className="flex flex-wrap gap-2">
                  {p.top_scores.map((s: any) => (
                    <span key={s.score} className="num rounded border border-pitch-600 px-2 py-1 text-xs">
                      {s.score} <span className="text-slate-400">{pct(s.probability)}</span>
                    </span>
                  ))}
                </div>
              </div>
            </Card>
            <Card title="Predikcia AI">
              <dl className="space-y-1.5 text-sm">
                <Kv k="Hlavný tip" v={rec.main ? pickLabel(rec.main) : "NO BET"} strong />
                <Kv k="Alternatívny tip" v={rec.alternative ? `${pickLabel(rec.alternative)} (EV ${signedPct(rec.alternative.ev)})` : "–"} />
                <Kv k="Kurz" v={rec.main ? `${odds(rec.main.price)} (${rec.main.bookmaker})` : "–"} />
                <Kv k="Vypočítaná pravdepodobnosť" v={rec.main ? pct(rec.main.probability) : "–"} />
                <Kv k="Fair Odds" v={rec.main ? odds(rec.main.fair_odds) : "–"} />
                <Kv k="Expected Value" v={rec.main ? signedPct(rec.main.ev) : "–"} />
                <Kv k="Confidence Score" v={`${p.confidence} – ${rec.confidence_band}`} />
                <Kv k="Rizikovosť" v={p.risk} />
                <Kv k="Navrhovaný vklad" v={rec.main?.stake_fraction ? `${pct(rec.main.stake_fraction, 2)} bankrollu` : "–"} />
              </dl>
              {rec.no_bet_reason && <p className="mt-3 rounded bg-pitch-800 p-2 text-sm text-slate-300">{rec.no_bet_reason}</p>}
              <div className="card-title mt-4">Dôvody predikcie</div>
              <ul className="list-disc space-y-1 pl-4 text-sm text-slate-300">
                {p.reasoning.map((r: string, i: number) => (
                  <li key={i}>{r}</li>
                ))}
              </ul>
            </Card>
          </div>

          <Card title="Analýza kurzov a hodnoty (všetky trhy)">
            <div className="overflow-x-auto">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Trh</th>
                    <th>Výber</th>
                    <th>AI</th>
                    <th>Fair</th>
                    <th>Najlepší kurz</th>
                    <th>Implied</th>
                    <th>Trh bez marže</th>
                    <th>Edge</th>
                    <th>EV</th>
                    <th>Stav</th>
                    {m.status === "finished" && <th>Výsledok / CLV</th>}
                  </tr>
                </thead>
                <tbody>
                  {p.markets.map((r: any) => (
                    <tr key={r.id} className={r.recommended ? "bg-turf-600/10" : ""}>
                      <td>
                        {MARKET_LABEL[r.market] ?? r.market} {r.line ?? ""}
                      </td>
                      <td>{SELECTION_LABEL[r.selection] ?? r.selection}</td>
                      <td className="num">{pct(r.probability)}</td>
                      <td className="num">{odds(r.fair_odds)}</td>
                      <td className="num">
                        {odds(r.best_price)} <span className="text-xs text-slate-500">{r.bookmaker}</span>
                      </td>
                      <td className="num">{pct(r.implied_probability)}</td>
                      <td className="num">{pct(r.market_probability)}</td>
                      <td className="num">{signedPct(r.edge)}</td>
                      <td className={`num ${r.ev > 0 ? "text-turf-400" : "text-slate-400"}`}>{signedPct(r.ev)}</td>
                      <td className="text-xs">{r.recommended ? <span className="font-bold text-turf-400">ODPORÚČANÉ</span> : <span className="text-slate-500">{r.rejection_reason}</span>}</td>
                      {m.status === "finished" && (
                        <td className="num text-xs">
                          {r.result ? `${r.result.outcome} · CLV ${signedPct(r.result.clv)}` : "–"}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        {(["home", "away"] as const).map((side) => (
          <Card key={side} title={`${side === "home" ? m.home : m.away} – forma a štatistiky`}>
            <div className="mb-2 text-sm text-slate-300">
              {d.table[side] ? `${d.table[side].position}. miesto z ${d.table[side].teams} · ${d.table[side].points} b. · skóre ${d.table[side].goal_diff > 0 ? "+" : ""}${d.table[side].goal_diff}` : "Tabuľka: bez dát"}
            </div>
            <div className="mb-3 flex flex-wrap gap-1">
              {d.form[side].map((g: any, i: number) => (
                <span
                  key={i}
                  title={`${dateOnly(g.date)} ${g.venue} ${g.opponent} ${g.score}`}
                  className={`num flex h-6 w-6 items-center justify-center rounded text-xs font-bold ${g.result === "V" ? "bg-turf-600" : g.result === "R" ? "bg-slate-600" : "bg-rose-700"}`}
                >
                  {g.result}
                </span>
              ))}
            </div>
            <table className="tbl text-xs">
              <thead>
                <tr>
                  <th></th>
                  <th>Zápasy</th>
                  <th>Body/z</th>
                  <th>Góly</th>
                  <th>Inkas.</th>
                </tr>
              </thead>
              <tbody>
                {(["doma", "vonku"] as const).map((v) => {
                  const s = d.venue_stats[side][v];
                  return (
                    <tr key={v}>
                      <td>{v}</td>
                      <td className="num">{s?.zapasy ?? "–"}</td>
                      <td className="num">{num(s?.body_na_zapas)}</td>
                      <td className="num">{num(s?.goly_strelene)}</td>
                      <td className="num">{num(s?.goly_inkasovane)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {p && (
              <div className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-xs">
                <Kv k="Elo" v={num(f[`elo_${side}`], 0)} />
                <Kv k="Body/z (5/10/15)" v={`${num(f[`ppg5_${side}`])} / ${num(f[`ppg10_${side}`])} / ${num(f[`ppg15_${side}`])}`} />
                <Kv k="Strely na bránu (10)" v={`${num(f[`sot_for10_${side}`], 1)} : ${num(f[`sot_against10_${side}`], 1)}`} />
                <Kv k="xG : xGA (10)" v={`${num(f[`xg_for10_${side}`])} : ${num(f[`xg_against10_${side}`])}`} />
                <Kv k="Proti podobne silným" v={`${num(f[`vs_similar_ppg_${side}`])} b/z`} />
                <Kv k="Odpočinok" v={`${num(f[`rest_days_${side}`], 0)} dní`} />
              </div>
            )}
          </Card>
        ))}
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Zranenia a absencie">
          {d.injuries.length ? (
            <ul className="space-y-1 text-sm">
              {d.injuries.map((i: any, k: number) => (
                <li key={k}>
                  <span className="text-slate-400">{i.team === "home" ? m.home : m.away}:</span> {i.player} <span className="text-xs text-amber-300">({i.type}{i.reason ? `, ${i.reason}` : ""})</span>
                  <div className="text-[11px] text-slate-500">
                    {i.source} · {dateTime(i.fetched_at)} · spoľahlivosť {pct(i.reliability, 0)}
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-slate-400">Bez údajov o absenciách (vyžaduje API-Football).</p>
          )}
          {p?.absences?.length > 0 && <p className="mt-2 text-xs text-slate-400">Vplyv na model je zahrnutý v očakávaných góloch.</p>}
        </Card>
        <Card title="Očakávané / potvrdené zostavy">
          {d.lineups.length ? (
            <div className="grid grid-cols-2 gap-2 text-xs">
              {(["home", "away"] as const).map((s) => (
                <ul key={s}>
                  {d.lineups
                    .filter((l: any) => l.team === s && l.starter)
                    .map((l: any, k: number) => (
                      <li key={k}>{l.player}</li>
                    ))}
                </ul>
              ))}
            </div>
          ) : (
            <p className="text-sm text-slate-400">Zostavy zatiaľ nie sú zverejnené.</p>
          )}
        </Card>
        <Card title="Motivácia, únava, riziká">
          <ul className="space-y-1 text-sm">
            {[...d.motivation, ...d.risks].map((r: string, i: number) => (
              <li key={i} className="text-slate-300">
                • {r}
              </li>
            ))}
            {!d.motivation.length && !d.risks.length && <li className="text-slate-400">Bez identifikovaných rizík.</li>}
          </ul>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Vzájomné zápasy">
          {d.h2h.length ? (
            <table className="tbl text-sm">
              <tbody>
                {d.h2h.map((h: any, i: number) => (
                  <tr key={i}>
                    <td className="num text-slate-400">{dateOnly(h.date)}</td>
                    <td>
                      {h.home} – {h.away}
                    </td>
                    <td className="num">{h.score}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p className="text-sm text-slate-400">Bez vzájomných zápasov v databáze.</p>
          )}
          <p className="mt-2 text-xs text-slate-500">{d.h2h_note}</p>
        </Card>
        <Card title="Pohyb kurzov 1X2">
          <OddsChart rows={d.odds_history} />
        </Card>
      </div>

      <Card title="Aktuálne správy">
        {d.news.length ? (
          <ul className="space-y-2 text-sm">
            {d.news.map((n: any, i: number) => (
              <li key={i}>
                <a href={n.url} target="_blank" rel="noreferrer" className="hover:text-turf-400">
                  {n.title}
                </a>
                <div className="text-[11px] text-slate-500">
                  {n.source} · {dateTime(n.published_at)} · spoľahlivosť {pct(n.reliability, 0)}
                </div>
                {n.event && (
                  <div className={`text-xs ${n.event.confirmed ? "text-emerald-300" : "text-amber-300"}`}>
                    {n.event.type}: {n.event.description} {n.event.confirmed ? "(potvrdené)" : "(nepotvrdené – nepoužité ako fakt)"}
                  </div>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-slate-400">Žiadne správy k tímom za posledných 7 dní.</p>
        )}
      </Card>

      {p && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="Confidence Score – rozpad">
            <ResponsiveContainer width="100%" height={180}>
              <BarChart data={Object.entries(p.confidence_breakdown).map(([k, v]) => ({ k, v }))} layout="vertical">
                <XAxis type="number" stroke="#64748b" fontSize={11} />
                <YAxis type="category" dataKey="k" stroke="#64748b" fontSize={11} width={110} />
                <Bar dataKey="v" fill="#22c55e" />
              </BarChart>
            </ResponsiveContainer>
            <ul className="mt-2 space-y-1 text-xs text-slate-400">
              {p.data_gaps.map((g: string, i: number) => (
                <li key={i}>⚠ {g}</li>
              ))}
            </ul>
          </Card>
          <Card title="Revízie predikcie a zdroje">
            <table className="tbl text-xs">
              <thead>
                <tr>
                  <th>Rev.</th>
                  <th>Fáza</th>
                  <th>Čas</th>
                  <th>1 / X / 2</th>
                  <th>Verdikt</th>
                </tr>
              </thead>
              <tbody>
                {d.revisions.map((r: any) => (
                  <tr key={r.revision}>
                    <td>{r.revision}</td>
                    <td>{r.stage}</td>
                    <td className="num">{dateTime(r.created_at)}</td>
                    <td className="num">
                      {pct(r.H, 0)} / {pct(r.D, 0)} / {pct(r.A, 0)}
                    </td>
                    <td>{r.verdict}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <ul className="mt-3 space-y-1 text-[11px] text-slate-500">
              {p.sources.map((s: any, i: number) => (
                <li key={i}>
                  {s.type}: {s.source} · {dateTime(s.fetched_at)} · spoľahlivosť {pct(s.reliability, 0)}
                </li>
              ))}
            </ul>
          </Card>
        </div>
      )}

      {d.error_analysis && (
        <Card title="Spätná analýza predikcie">
          <p className="text-sm">{d.error_analysis.details.summary}</p>
        </Card>
      )}
    </div>
  );
}

function Kv({ k, v, strong }: { k: string; v: any; strong?: boolean }) {
  return (
    <div className="flex justify-between gap-2 border-b border-pitch-800 py-0.5">
      <dt className="text-slate-400">{k}</dt>
      <dd className={`num text-right ${strong ? "font-bold text-turf-400" : ""}`}>{v}</dd>
    </div>
  );
}

function OddsChart({ rows }: { rows: any[] }) {
  const real = rows.filter((r) => !["Average", "Max"].includes(r.bookmaker));
  if (!real.length) return <p className="text-sm text-slate-400">Bez kurzov.</p>;
  const book = real.some((r) => r.bookmaker === "Pinnacle") ? "Pinnacle" : real[0].bookmaker;
  const byTs: Record<string, any> = {};
  real.filter((r) => r.bookmaker === book).forEach((r) => {
    byTs[r.ts] = { ...(byTs[r.ts] || { ts: r.ts }), [r.selection]: r.price };
  });
  const data = Object.values(byTs).sort((a: any, b: any) => a.ts.localeCompare(b.ts));
  return (
    <>
      <ResponsiveContainer width="100%" height={180}>
        <LineChart data={data}>
          <CartesianGrid stroke="#1c3329" strokeDasharray="3 3" />
          <XAxis dataKey="ts" tickFormatter={(v) => dateTime(v)} stroke="#64748b" fontSize={10} />
          <YAxis stroke="#64748b" fontSize={11} domain={["auto", "auto"]} />
          <Tooltip contentStyle={{ background: "#0b1410", border: "1px solid #1c3329" }} labelFormatter={(v) => dateTime(v as string)} />
          <Line dataKey="H" stroke="#22c55e" dot />
          <Line dataKey="D" stroke="#94a3b8" dot />
          <Line dataKey="A" stroke="#38bdf8" dot />
        </LineChart>
      </ResponsiveContainer>
      <p className="text-xs text-slate-500">Bookmaker: {book}</p>
    </>
  );
}
