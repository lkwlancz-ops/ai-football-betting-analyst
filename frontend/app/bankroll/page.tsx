"use client";

import { useState } from "react";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card, ErrorBox, Loading, Stat, tone } from "@/components/ui";
import { useApi } from "@/components/useApi";
import { api } from "@/lib/api";
import { dateOnly, dateTime, money, odds, pct, signedPct } from "@/lib/format";

export default function Bankroll() {
  const { data, error, loading, reload } = useApi<any[]>("/bankroll");
  const [msg, setMsg] = useState<string | null>(null);
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold">Bankroll</h1>
        <p className="text-sm text-slate-400">Fractional Kelly (max 0,25), strop na stávku a denný limit expozície. Žiadny martingale ani dobiehanie strát.</p>
      </header>
      {msg && <div className="rounded-lg border border-pitch-600 bg-pitch-850 p-2 text-sm">{msg}</div>}
      {data!.map((a) => (
        <Account key={a.account.id} a={a} reload={reload} setMsg={setMsg} />
      ))}
      <NewAccount reload={reload} setMsg={setMsg} />
    </div>
  );
}

function Account({ a, reload, setMsg }: { a: any; reload: () => void; setMsg: (s: string) => void }) {
  const cur = a.account.currency;
  const [desc, setDesc] = useState("");
  const [price, setPrice] = useState("");
  const [stake, setStake] = useState("");
  const [prob, setProb] = useState("");
  const [calc, setCalc] = useState<any>(null);
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-semibold">
        {a.account.name} <span className={`ml-2 rounded px-2 py-0.5 text-xs ${a.account.mode === "real" ? "bg-amber-600" : "bg-pitch-700"}`}>{a.account.mode === "real" ? "REÁLNY" : "PAPER"}</span>
      </h2>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
        <Stat label="Zostatok" value={money(a.balance, cur)} hint={`otvorené ${money(a.open_exposure, cur)}`} />
        <Stat label="Profit" value={money(a.profit, cur)} tone={tone(a.profit)} />
        <Stat label="ROI" value={signedPct(a.roi)} tone={tone(a.roi)} hint={`štart ${money(a.account.starting_balance, cur)}`} />
        <Stat label="Yield" value={signedPct(a.yield)} tone={tone(a.yield)} />
        <Stat label="Max drawdown" value={pct(a.max_drawdown_pct)} tone={a.max_drawdown_pct > 0.2 ? "neg" : "neutral"} hint={money(a.max_drawdown, cur)} />
        <Stat label="Stávky" value={`${a.bets_settled} / ${a.bets_open}`} hint={`vyrovnané / otvorené · úspešnosť ${pct(a.win_rate, 0)}`} />
      </div>
      {a.max_drawdown_pct > 0.2 && <div className="rounded-lg border border-rose-500/50 bg-rose-500/10 p-3 text-sm text-rose-200">Drawdown presiahol 20 %. Odporúčanie: pozastaviť reálne stávky a preveriť model.</div>}
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Vývoj bankrollu" className="lg:col-span-2">
          <ResponsiveContainer width="100%" height={220}>
            <AreaChart data={a.curve}>
              <CartesianGrid stroke="#1c3329" strokeDasharray="3 3" />
              <XAxis dataKey="ts" tickFormatter={(v) => dateOnly(v)} stroke="#64748b" fontSize={11} />
              <YAxis stroke="#64748b" fontSize={11} domain={["auto", "auto"]} />
              <Tooltip contentStyle={{ background: "#0b1410", border: "1px solid #1c3329" }} labelFormatter={(v) => dateTime(v as string)} />
              <Area type="monotone" dataKey="balance" stroke="#22c55e" fill="#22c55e22" />
            </AreaChart>
          </ResponsiveContainer>
        </Card>
        <Card title="Kalkulačka vkladu a nová stávka">
          <div className="space-y-2 text-sm">
            <div className="flex gap-2">
              <input className="input w-1/2" placeholder="Pravdep. (napr. 0.55)" value={prob} onChange={(e) => setProb(e.target.value)} />
              <input className="input w-1/2" placeholder="Kurz" value={price} onChange={(e) => setPrice(e.target.value)} />
            </div>
            <button
              className="btn-ghost w-full"
              onClick={async () => setCalc(await api(`/bankroll/stake-calculator?account_id=${a.account.id}&probability=${prob}&price=${price}`, { method: "POST" }))}
            >
              Vypočítať vklad (Kelly × {a.account.kelly_fraction})
            </button>
            {calc && (
              <p className="num text-xs text-slate-300">
                Plný Kelly {pct(calc.full_kelly)} → použité {pct(calc.applied_fraction, 2)} → vklad <b>{money(calc.stake, cur)}</b>, potenciálny zisk {money(calc.potential_profit, cur)}
              </p>
            )}
            <input className="input w-full" placeholder="Popis stávky" value={desc} onChange={(e) => setDesc(e.target.value)} />
            <input className="input w-full" placeholder={`Vklad (max ${pct(a.account.max_stake_pct)} bankrollu)`} value={stake} onChange={(e) => setStake(e.target.value)} />
            <button
              className="btn w-full"
              onClick={async () => {
                try {
                  await api("/bankroll/bets", { method: "POST", body: JSON.stringify({ account_id: a.account.id, description: desc, price: Number(price), stake: Number(stake) }) });
                  setMsg("Stávka zaevidovaná.");
                  reload();
                } catch (e: any) {
                  setMsg(e.message);
                }
              }}
            >
              Zaevidovať stávku
            </button>
          </div>
        </Card>
      </div>
      <Card title="Evidencia stávok">
        <div className="overflow-x-auto">
          <table className="tbl text-xs">
            <thead>
              <tr>
                <th>Čas</th>
                <th>Stávka</th>
                <th>Kurz</th>
                <th>Vklad</th>
                <th>Pot. zisk</th>
                <th>Stav</th>
                <th>Profit</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {a.bets.map((b: any) => (
                <tr key={b.id}>
                  <td className="num whitespace-nowrap">{dateTime(b.placed_at)}</td>
                  <td>{b.description}</td>
                  <td className="num">{odds(b.price)}</td>
                  <td className="num">{money(b.stake, cur)}</td>
                  <td className="num">{money(b.potential_profit, cur)}</td>
                  <td>{b.status}</td>
                  <td className={`num ${(b.profit ?? 0) >= 0 ? "text-turf-400" : "text-rose-400"}`}>{b.profit !== null ? money(b.profit, cur) : "–"}</td>
                  <td className="whitespace-nowrap">
                    {b.status === "open" &&
                      ["win", "loss", "push"].map((o) => (
                        <button
                          key={o}
                          className="btn-ghost mr-1 px-2 py-0.5 text-[11px]"
                          onClick={async () => {
                            await api(`/bankroll/bets/${b.id}/settle`, { method: "POST", body: JSON.stringify({ outcome: o }) });
                            reload();
                          }}
                        >
                          {o}
                        </button>
                      ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </section>
  );
}

function NewAccount({ reload, setMsg }: { reload: () => void; setMsg: (s: string) => void }) {
  const [name, setName] = useState("");
  const [mode, setMode] = useState("paper");
  const [bal, setBal] = useState("1000");
  return (
    <Card title="Nový bankroll účet">
      <div className="flex flex-wrap gap-2">
        <input className="input" placeholder="Názov" value={name} onChange={(e) => setName(e.target.value)} />
        <select className="input" value={mode} onChange={(e) => setMode(e.target.value)}>
          <option value="paper">Paper (bez reálnych peňazí)</option>
          <option value="real">Reálny</option>
        </select>
        <input className="input" placeholder="Počiatočný bankroll" value={bal} onChange={(e) => setBal(e.target.value)} />
        <button
          className="btn"
          onClick={async () => {
            await api("/bankroll/accounts", { method: "POST", body: JSON.stringify({ name: name || "Bankroll", mode, starting_balance: Number(bal) }) });
            setMsg("Účet vytvorený.");
            reload();
          }}
        >
          Vytvoriť
        </button>
      </div>
      <p className="mt-2 text-xs text-slate-500">Odporúčanie: prvé 2–3 mesiace iba paper betting, reálny účet až po 300+ vyhodnotených tipoch s pozitívnym CLV.</p>
    </Card>
  );
}
