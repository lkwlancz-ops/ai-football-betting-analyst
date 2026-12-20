"use client";

import { useState } from "react";
import MatchTable from "@/components/MatchTable";
import { Card, ErrorBox, Loading } from "@/components/ui";
import { useApi } from "@/components/useApi";

export default function Predictions() {
  const [scope, setScope] = useState("upcoming");
  const { data, error, loading } = useApi<any[]>(`/predictions?scope=${scope}`);
  return (
    <div className="space-y-4">
      <header className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-bold">AI Predictions</h1>
          <p className="text-sm text-slate-400">Najnovšia revízia každej predikcie. Pôvodné revízie sa nikdy neprepisujú (append-only).</p>
        </div>
        <select className="input" value={scope} onChange={(e) => setScope(e.target.value)}>
          <option value="upcoming">Nadchádzajúce</option>
          <option value="all">Všetky</option>
        </select>
      </header>
      <Card>{loading && !data ? <Loading /> : error ? <ErrorBox error={error} /> : <MatchTable rows={data || []} empty="Zatiaľ žiadne predikcie. Spusti úlohu „predict“ v Settings." />}</Card>
    </div>
  );
}
