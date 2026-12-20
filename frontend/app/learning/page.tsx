"use client";

import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis } from "recharts";
import { Card, Empty, ErrorBox, Loading } from "@/components/ui";
import { useApi } from "@/components/useApi";
import { api } from "@/lib/api";
import { dateTime, num, pct, signedPct } from "@/lib/format";

export default function Learning() {
  const { data, error, loading, reload } = useApi<any>("/learning");
  const [msg, setMsg] = useState<string | null>(null);
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  const d = data;
  const run = async () => {
    const r = await api("/jobs/train", { method: "POST" });
    setMsg(`Tréning spustený (${r.via}). Výsledok sa zobrazí po dokončení – obnov stránku o pár minút.`);
  };
  const activate = async (id: number) => {
    await api(`/learning/models/${id}/activate`, { method: "POST" });
    setMsg("Verzia aktivovaná ako produkčná.");
    reload();
  };
  const cal1 = d.calibration.bins.filter((b: any) => b.market === "1X2");
  const cal2 = d.calibration.bins.filter((b: any) => b.market === "OU2.5");
  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">Learning Center</h1>
          <p className="max-w-3xl text-sm text-slate-400">
            Modely sa trénujú na historických dátach s časovým rozdelením (walk-forward), testujú na dátach, ktoré pri tréningu nevideli, a nasadzujú sa iba vtedy, keď
            preukázateľne zlepšia log-loss bez zhoršenia kalibrácie. Každá verzia sa dá vrátiť.
          </p>
        </div>
        <button className="btn" onClick={run}>
          Spustiť tréning
        </button>
      </header>
      {msg && <div className="rounded-lg border border-turf-600 bg-turf-600/10 p-2 text-sm">{msg}</div>}

      <Card title="Tréningové behy (champion vs challenger)">
        {!d.training_runs.length ? (
          <Empty>Zatiaľ žiadny tréning. Najprv stiahni históriu (Settings → ingest_history), potom spusti tréning.</Empty>
        ) : (
          <div className="overflow-x-auto">
            <table className="tbl text-xs">
              <thead>
                <tr>
                  <th>Čas</th>
                  <th>Stav</th>
                  <th>Train / Test</th>
                  <th>Log-loss nový</th>
                  <th>Log-loss produkčný</th>
                  <th>Trh</th>
                  <th>ECE</th>
                  <th>Backtest ROI / CLV</th>
                  <th>Rozhodnutie</th>
                </tr>
              </thead>
              <tbody>
                {d.training_runs.map((r: any) => (
                  <tr key={r.id}>
                    <td className="num whitespace-nowrap">{dateTime(r.started_at)}</td>
                    <td className={r.promoted ? "text-turf-400" : ""}>{r.promoted ? "nasadený" : r.status}</td>
                    <td className="num">
                      {r.n_train} / {r.n_test}
                    </td>
                    <td className="num">{num(r.metrics?.logloss_1x2, 4)}</td>
                    <td className="num">{num(r.baseline_metrics?.logloss_1x2, 4)}</td>
                    <td className="num">{num(r.metrics?.market_logloss_1x2, 4)}</td>
                    <td className="num">{num(r.metrics?.ece_1x2, 3)}</td>
                    <td className="num">
                      {r.metrics?.betting ? `${signedPct(r.metrics.betting.roi)} / ${signedPct(r.metrics.betting.avg_clv)} (${r.metrics.betting.bets})` : "–"}
                    </td>
                    <td className="max-w-md whitespace-pre-line text-slate-300">{r.decision}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={`Kalibrácia pravdepodobností${d.calibration.model_version_id ? ` (verzia #${d.calibration.model_version_id})` : ""}`}>
          {!cal1.length ? (
            <p className="text-sm text-slate-400">Bez dát.</p>
          ) : (
            <ResponsiveContainer width="100%" height={260}>
              <ScatterChart>
                <CartesianGrid stroke="#1c3329" strokeDasharray="3 3" />
                <XAxis type="number" dataKey="predicted" domain={[0, 1]} name="predikované" stroke="#64748b" fontSize={11} />
                <YAxis type="number" dataKey="observed" domain={[0, 1]} name="skutočné" stroke="#64748b" fontSize={11} />
                <ZAxis dataKey="count" range={[30, 300]} />
                <Tooltip contentStyle={{ background: "#0b1410", border: "1px solid #1c3329" }} />
                <Legend />
                <Scatter name="1X2" data={cal1} fill="#22c55e" />
                <Scatter name="Over 2.5" data={cal2} fill="#38bdf8" />
                <Scatter name="ideál" data={[{ predicted: 0, observed: 0, count: 1 }, { predicted: 1, observed: 1, count: 1 }]} fill="#64748b" line shape={() => <g />} />
              </ScatterChart>
            </ResponsiveContainer>
          )}
        </Card>
        <Card title="Dôležitosť features (produkčný model)">
          {!d.feature_importance.length ? (
            <p className="text-sm text-slate-400">Produkčný model je čistý Dixon-Coles (bez ML features), alebo ešte neprebehol tréning.</p>
          ) : (
            <ResponsiveContainer width="100%" height={320}>
              <BarChart data={d.feature_importance.slice(0, 15)} layout="vertical">
                <XAxis type="number" stroke="#64748b" fontSize={10} tickFormatter={(v) => pct(v, 0)} />
                <YAxis type="category" dataKey="feature" stroke="#64748b" fontSize={10} width={140} />
                <Bar dataKey="importance" fill="#22c55e" />
              </BarChart>
            </ResponsiveContainer>
          )}
        </Card>
      </div>

      <Card title="Verzie modelov">
        <table className="tbl text-xs">
          <thead>
            <tr>
              <th>#</th>
              <th>Model</th>
              <th>Algoritmus</th>
              <th>Stav</th>
              <th>Parametre</th>
              <th>Test log-loss</th>
              <th>Dáta do</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {d.versions.map((v: any) => (
              <tr key={v.id}>
                <td>{v.id}</td>
                <td>
                  {v.name} {v.version}
                </td>
                <td>{v.algorithm}</td>
                <td className={v.status === "production" ? "font-bold text-turf-400" : "text-slate-400"}>{v.status}</td>
                <td className="num text-slate-400">
                  xi {v.params?.xi} · w {v.params?.blend_w}
                </td>
                <td className="num">{num(v.metrics?.test?.logloss_1x2, 4)}</td>
                <td className="num">{dateTime(v.trained_until)}</td>
                <td>
                  {v.status !== "production" && (
                    <button className="btn-ghost text-xs" onClick={() => activate(v.id)}>
                      Aktivovať / rollback
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Pamäť agenta">
          {!d.memory.length ? (
            <p className="text-sm text-slate-400">Pamäť sa plní po vyhodnotení prvých finálnych tipov.</p>
          ) : (
            <table className="tbl text-xs">
              <tbody>
                {d.memory.map((m: any) => (
                  <tr key={m.scope + m.key}>
                    <td className="text-slate-400">{m.scope}</td>
                    <td>{m.key}</td>
                    <td className="num">
                      {m.scope === "league_market"
                        ? `${m.value.tips} tipov · ROI ${signedPct(m.value.roi)} · CLV ${signedPct(m.value.avg_clv)} · ${m.value.status}`
                        : `${m.value.matches} z. · chyba gólov ${num(m.value.mean_residual)} · faktor ${num(m.value.factor, 3)}${m.value.significant ? " (aktívny)" : ""}`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <Card title="Najčastejšie typy chýb">
          {!d.error_types.length ? (
            <p className="text-sm text-slate-400">Zatiaľ žiadne vyhodnotené predikcie.</p>
          ) : (
            <ul className="space-y-1 text-sm">
              {d.error_types.map((e: any) => (
                <li key={e.type} className="flex justify-between">
                  <span>{e.type.replaceAll("_", " ")}</span>
                  <span className="num">{e.count}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}
