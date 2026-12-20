"use client";

import { useEffect, useState } from "react";
import { Card, ErrorBox, Loading } from "@/components/ui";
import { useApi } from "@/components/useApi";
import { api } from "@/lib/api";
import { dateTime } from "@/lib/format";

const FIELDS: [string, string, string][] = [
  ["min_ev_top", "Min. EV – top ligy", "0.04 = 4 %"],
  ["min_ev_other", "Min. EV – ostatné ligy (SK)", "vyššia neistota"],
  ["min_confidence", "Min. Confidence Score", "0–100"],
  ["min_odds", "Min. kurz", ""],
  ["max_odds", "Max. kurz", ""],
  ["max_edge_vs_market", "Max. rozdiel voči trhu", "väčší = podozrenie na chybu dát"],
  ["max_tips_per_day", "Max. tipov denne", ""],
  ["kelly_fraction", "Podiel Kelly", "max 0.25"],
  ["max_stake_pct", "Max. vklad (% bankrollu)", "0.02 = 2 %"],
  ["max_daily_exposure_pct", "Max. denná expozícia", "0.06 = 6 %"],
  ["availability_coef", "Koeficient vplyvu absencií", "Player Availability Model"],
];

const JOB_LABELS: Record<string, string> = {
  ingest_history: "Stiahnuť históriu (6 sezón)",
  refresh_fixtures: "Zápasy a výsledky",
  refresh_odds: "Kurzy",
  refresh_team_news: "Zranenia, zostavy, správy",
  predict: "Predikcie (7 dní)",
  final_predictions: "Finálne predikcie (do 75 min)",
  settle: "Vyhodnotenie",
  train: "Tréning modelu",
  morning: "Ranný cyklus (všetko)",
  daytime_update: "Denná aktualizácia",
};

export default function Settings() {
  const { data, error, loading, reload } = useApi<any>("/settings");
  const jobs = useApi<any>("/jobs");
  const [vals, setVals] = useState<any>({});
  const [feeds, setFeeds] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => {
    if (data) {
      setVals(data.values);
      setFeeds((data.values.news_feeds || []).join("\n"));
    }
  }, [data]);
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  return (
    <div className="space-y-5">
      <h1 className="text-2xl font-bold">Settings</h1>
      {msg && <div className="rounded-lg border border-pitch-600 bg-pitch-850 p-2 text-sm">{msg}</div>}

      <Card title="Integrácie (API kľúče sa nastavujú iba na serveri v súbore .env)">
        <table className="tbl text-sm">
          <tbody>
            {Object.entries(data.integrations).map(([k, v]: any) => (
              <tr key={k}>
                <td className="font-mono">{k}</td>
                <td className={v.configured ? "text-turf-400" : "text-amber-300"}>{v.configured ? "nakonfigurované" : "chýba"}</td>
                <td className="text-slate-400">{v.purpose}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <Card title="Kritériá value betting a money management">
        <div className="grid gap-3 md:grid-cols-3">
          {FIELDS.map(([k, label, hint]) => (
            <label key={k} className="text-sm">
              <div className="text-slate-300">{label}</div>
              <input className="input mt-1 w-full" value={vals[k] ?? ""} onChange={(e) => setVals({ ...vals, [k]: e.target.value })} />
              {hint && <div className="text-[11px] text-slate-500">{hint}</div>}
            </label>
          ))}
        </div>
        <label className="mt-3 block text-sm">
          <div className="text-slate-300">RSS zdroje správ (jeden na riadok)</div>
          <textarea className="input mt-1 h-24 w-full font-mono text-xs" value={feeds} onChange={(e) => setFeeds(e.target.value)} />
        </label>
        <button
          className="btn mt-3"
          onClick={async () => {
            const payload: any = { news_feeds: feeds.split("\n").map((s) => s.trim()).filter(Boolean) };
            FIELDS.forEach(([k]) => (payload[k] = Number(vals[k])));
            await api("/settings", { method: "PUT", body: JSON.stringify(payload) });
            setMsg("Nastavenia uložené.");
            reload();
          }}
        >
          Uložiť
        </button>
      </Card>

      <Card title="Súťaže">
        <table className="tbl text-sm">
          <thead>
            <tr>
              <th>Kód</th>
              <th>Názov</th>
              <th>Krajina</th>
              <th>Zdroje (ID)</th>
              <th>Aktívna</th>
            </tr>
          </thead>
          <tbody>
            {data.competitions.map((c: any) => (
              <tr key={c.id}>
                <td className="font-mono">{c.code}</td>
                <td>{c.name}</td>
                <td>{c.country}</td>
                <td className="font-mono text-xs text-slate-400">{JSON.stringify(c.provider_ids)}</td>
                <td>
                  <input
                    type="checkbox"
                    checked={c.is_active}
                    onChange={async (e) => {
                      await api(`/competitions/${c.id}?is_active=${e.target.checked}`, { method: "PATCH" });
                      reload();
                    }}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-2 text-xs text-slate-500">Novú ligu pridáš cez POST /api/competitions (kód, názov, krajina, ID u poskytovateľov) a potom spustíš „Stiahnuť históriu“.</p>
      </Card>

      <Card title="Automatizácia – ručné spustenie úloh" action={<button className="btn-ghost text-xs" onClick={jobs.reload}>obnoviť</button>}>
        <div className="mb-4 flex flex-wrap gap-2">
          {(jobs.data?.available || []).map((j: string) => (
            <button
              key={j}
              className="btn-ghost"
              onClick={async () => {
                const r = await api(`/jobs/${j}`, { method: "POST" });
                setMsg(`Úloha ${j} spustená (${r.via}).`);
                setTimeout(jobs.reload, 1500);
              }}
            >
              {JOB_LABELS[j] ?? j}
            </button>
          ))}
        </div>
        <table className="tbl text-xs">
          <thead>
            <tr>
              <th>Úloha</th>
              <th>Stav</th>
              <th>Začiatok</th>
              <th>Koniec</th>
              <th>Detail</th>
            </tr>
          </thead>
          <tbody>
            {(jobs.data?.runs || []).map((r: any) => (
              <tr key={r.id}>
                <td>{r.job}</td>
                <td className={r.status === "ok" ? "text-turf-400" : r.status === "error" ? "text-rose-400" : "text-amber-300"}>{r.status}</td>
                <td className="num">{dateTime(r.started_at)}</td>
                <td className="num">{dateTime(r.finished_at)}</td>
                <td className="max-w-xl truncate font-mono text-[10px] text-slate-400" title={JSON.stringify(r.details)}>
                  {JSON.stringify(r.details).slice(0, 160)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
