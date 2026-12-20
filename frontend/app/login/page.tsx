"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, TOKEN_KEY } from "@/lib/api";

export default function Login() {
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const router = useRouter();
  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <form
        className="card w-full max-w-sm"
        onSubmit={async (e) => {
          e.preventDefault();
          try {
            const r = await api<{ token: string }>("/auth/login", { method: "POST", body: JSON.stringify({ password }) });
            localStorage.setItem(TOKEN_KEY, r.token);
            router.replace("/");
          } catch (err: any) {
            setError(err.message);
          }
        }}
      >
        <h1 className="mb-1 text-xl font-bold">
          <span className="text-turf-400">AI</span> Football Betting Analyst
        </h1>
        <p className="mb-4 text-sm text-slate-400">Osobný prístup</p>
        <input type="password" className="input mb-3 w-full" placeholder="Heslo (APP_PASSWORD)" value={password} onChange={(e) => setPassword(e.target.value)} autoFocus />
        {error && <p className="mb-3 text-sm text-rose-400">{error}</p>}
        <button className="btn w-full">Prihlásiť</button>
      </form>
    </div>
  );
}
