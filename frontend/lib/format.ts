const TZ = "Europe/Bratislava";

export const pct = (v?: number | null, d = 1) => (v === null || v === undefined || Number.isNaN(v) ? "–" : `${(v * 100).toFixed(d)} %`);
export const signedPct = (v?: number | null, d = 1) =>
  v === null || v === undefined || Number.isNaN(v) ? "–" : `${v > 0 ? "+" : ""}${(v * 100).toFixed(d)} %`;
export const odds = (v?: number | null) => (v ? v.toFixed(2) : "–");
export const num = (v?: number | null, d = 2) => (v === null || v === undefined ? "–" : v.toFixed(d));
export const money = (v?: number | null, cur = "EUR") =>
  v === null || v === undefined ? "–" : new Intl.NumberFormat("sk-SK", { style: "currency", currency: cur }).format(v);
export const dateTime = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString("sk-SK", { timeZone: TZ, day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "–";
export const dateOnly = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleDateString("sk-SK", { timeZone: TZ, day: "2-digit", month: "2-digit", year: "numeric" }) : "–";

export const SELECTION_LABEL: Record<string, string> = {
  H: "Domáci", D: "Remíza", A: "Hostia", OVER: "Over", UNDER: "Under", YES: "Áno", NO: "Nie", "1X": "1X", "12": "12", X2: "X2",
};
export const MARKET_LABEL: Record<string, string> = { "1X2": "1X2", OU: "Góly", BTTS: "Oba dajú gól", DC: "Dvojitá šanca", DNB: "Stávka bez remízy", AH: "Ázijský handicap" };

export function pickLabel(p?: { market: string; selection: string; line?: number | null } | null) {
  if (!p) return "–";
  const line = p.line !== null && p.line !== undefined ? ` ${p.line}` : "";
  return `${MARKET_LABEL[p.market] ?? p.market}: ${SELECTION_LABEL[p.selection] ?? p.selection}${line}`;
}
