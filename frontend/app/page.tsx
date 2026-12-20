"use client";

import Link from "next/link";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import MatchTable from "@/components/MatchTable";
import { Card, ErrorBox, Loading, Stat, tone } from "@/components/ui";
import { useApi } from "@/components/useApi";
import { dateOnly, dateTime, money, num, pct, signedPct } from "@/lib/format";

export default function Dashboard() {
  const { data, error, loading } = useApi<any>("/dashboard");
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  const d = data;
  const br = d.bankroll;
  const tips = d.performance_30d.tips;
  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold">Denný prehľad</h1>
          <p className="text-sm text-slate-400">
            {dateOnly(d.date)} · model {d.model ? `${d.model.name} ${d.model.version}` : "–"}
          </p>
        </div>
        <div className="flex gap-2 text-xs">
          {Object.entries(d.config).map(([k, v]) => (
            <span key={k} className={`rounded border px-2 py-1 ${v ? "border-emerald-600 text-emerald-300" : "border-amber-600 text-amber-300"}`}>
              {k}: {v ? "OK" : "nenastavené"}
            </span>
          ))}
        </div>
      </header>

      {d.no_bet_day && (
        <div className="rounded-xl border border-slate-600 bg-pitch-850 p-4">
          <div className="text-lg font-bold">Dnes NO BET</div>
          <p className="text-sm text-slate-400">Analyzovaných {d.analysed_today} z {d.matches_today} zápasov, žiadna príležitosť nespĺňa kritériá hodnoty. Systém nevytvára tipy len preto, aby nejaký bol.</p>
        </div>
      )}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Dnešné zápasy" value={d.matches_today} hint={`analyzovaných ${d.analysed_today}`} />
        <Stat label="Value tipy dnes" value={d.value_bets_today.length} hint="po filtri EV, Confidence, kurzu" />
        <Stat label="Bankroll" value={br ? money(br.balance, br.account.currency) : "–"} hint={br ? `${br.account.mode} · drawdown ${pct(br.max_drawdown_pct)}` : ""} />
        <Stat label="Yield tipov 30 d" value={signedPct(tips.yield)} tone={tone(tips.yield)} hint={`${tips.tips} tipov · CLV ${signedPct(tips.avg_clv)}`} />
      </div>

      <Card title="Dnešné hodnotné príležitosti" action={<Link className="text-xs text-turf-400" href="/value-bets">všetky →</Link>}>
        <MatchTable rows={d.value_bets_today} empty="Dnes žiadny value tip." />
      </Card>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Vývoj bankrollu" className="lg:col-span-2">
          {br && br.curve.length > 1 ? (
            <ResponsiveContainer width="100%" height={220}>
              <AreaChart data={br.curve}>
                <CartesianGrid stroke="#1c3329" strokeDasharray="3 3" />
                <XAxis dataKey="ts" tickFormatter={(v) => dateOnly(v)} stroke="#64748b" fontSize={11} />
                <YAxis stroke="#64748b" fontSize={11} domain={["auto", "auto"]} />
                <Tooltip contentStyle={{ background: "#0b1410", border: "1px solid #1c3329" }} labelFormatter={(v) => dateTime(v as string)} />
                <Area type="monotone" dataKey="balance" stroke="#22c55e" fill="#22c55e22" />
              </AreaChart>
            </ResponsiveContainer>
          ) : (
            <p className="text-sm text-slate-400">Zatiaľ žiadne vyrovnané stávky.</p>
          )}
        </Card>
        <Card title="Úspešnosť predikcií (30 dní)">
          <dl className="space-y-2 text-sm">
            <Row k="Finálne predikcie" v={d.performance_30d.predictions.final_predictions} />
            <Row k="Úspešnosť 1X2" v={pct(d.performance_30d.predictions.accuracy_1x2)} />
            <Row k="Log-loss 1X2" v={num(d.performance_30d.predictions.logloss_1x2, 3)} />
            <Row k="Tipy výhra/prehra" v={`${tips.wins} / ${tips.losses}`} />
            <Row k="Simulovaný profit" v={`${num(d.performance_30d.simulated_profit_units)} j.`} />
          </dl>
        </Card>
      </div>

      <Card title="Dnešné zápasy">
        <MatchTable rows={d.today} empty="Dnes nie sú v sledovaných ligách žiadne zápasy." />
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Posledné výsledky">
          <MatchTable rows={d.recent_results} empty="Žiadne výsledky za posledné 3 dni." />
        </Card>
        <Card title="Automatizácia – posledné behy">
          <table className="tbl">
            <tbody>
              {d.jobs.map((j: any, i: number) => (
                <tr key={i}>
                  <td>{j.job}</td>
                  <td className={j.status === "ok" ? "text-turf-400" : j.status === "error" ? "text-rose-400" : "text-amber-300"}>{j.status}</td>
                  <td className="num text-slate-400">{dateTime(j.started_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      </div>
    </div>
  );
}

function Row({ k, v }: { k: string; v: any }) {
  return (
    <div className="flex justify-between border-b border-pitch-800 pb-1">
      <dt className="text-slate-400">{k}</dt>
      <dd className="num">{v}</dd>
    </div>
  );
}
