"use client";

import { useState } from "react";
import MatchTable from "@/components/MatchTable";
import { Card, ErrorBox, Loading } from "@/components/ui";
import { useApi } from "@/components/useApi";

const today = () => new Date().toLocaleDateString("sv-SE", { timeZone: "Europe/Bratislava" });

export default function Matches() {
  const [day, setDay] = useState(today());
  const [comp, setComp] = useState("");
  const { data, error, loading } = useApi<any[]>(`/matches?day=${day}${comp ? `&competition=${comp}` : ""}`);
  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <h1 className="text-2xl font-bold">Today&apos;s Matches</h1>
        <div className="flex gap-2">
          <input type="date" className="input" value={day} onChange={(e) => setDay(e.target.value)} />
          <select className="input" value={comp} onChange={(e) => setComp(e.target.value)}>
            <option value="">Všetky ligy</option>
            <option value="SVK1">Niké liga</option>
            <option value="SVK2">MONACObet liga</option>
            <option value="EPL">Premier League</option>
            <option value="SA">Serie A</option>
            <option value="LL">La Liga</option>
          </select>
        </div>
      </header>
      <Card>{loading && !data ? <Loading /> : error ? <ErrorBox error={error} /> : <MatchTable rows={data || []} empty="V tento deň nie sú zápasy." />}</Card>
    </div>
  );
}
