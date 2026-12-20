"use client";

import MatchTable from "@/components/MatchTable";
import { Card, ErrorBox, Loading } from "@/components/ui";
import { useApi } from "@/components/useApi";

export default function AnalysisIndex() {
  const { data, error, loading } = useApi<any[]>("/predictions?scope=upcoming");
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold">Match Analysis</h1>
      <p className="text-sm text-slate-400">Vyber zápas pre hĺbkovú analytickú kartu.</p>
      <Card>{loading && !data ? <Loading /> : error ? <ErrorBox error={error} /> : <MatchTable rows={data || []} />}</Card>
    </div>
  );
}
