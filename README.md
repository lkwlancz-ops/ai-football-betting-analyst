# AI Football Betting Analyst

Osobný AI analytik futbalových zápasov a value betting systém. Funguje iba pre jedného používateľa a je chránený heslom.

Ligy: **Niké liga, MONACObet liga, Premier League, Serie A, La Liga**. Ďalšie ligy sa pridávajú konfiguráciou.

> Žiadna predikcia nie je istota a systém negarantuje zisk. Prvé 2 až 3 mesiace odporúčame iba paper betting, teda bez reálnych vkladov.

## Čo aplikácia robí

| Oblasť | Ako je to riešené |
|---|---|
| Zber dát | football-data.co.uk (história, štatistiky a záverečné kurzy top líg, bez kľúča), API-Football (všetky ligy vrátane SK: zápasy, zostavy, zranenia, kurzy), The Odds API (Pinnacle a ďalší pre EV a CLV), RSS správy + Claude (štruktúrované udalosti) |
| Kvalita dát | Každý záznam má `source`, `fetched_at`, `valid_from/until` a `reliability`. Chýbajúce dáta znižujú Confidence Score a sú vypísané v analýze. Nič sa nevymýšľa. |
| Predikčný engine | Elo, Dixon-Coles (časový rozpad, L2), point-in-time features (forma 5/10/15, doma/vonku, strely, xG, únava, výkon proti podobne silným), LightGBM Poisson ensemble, Player Availability Model, ligová korekcia z vyhodnotení |
| Trhy | 1X2, dvojitá šanca, DNB, Over/Under 0,5 až 4,5, BTTS, presný výsledok, ázijský handicap, góly tímu. Všetky trhy pochádzajú z jednej matice skóre, takže sú matematicky konzistentné. |
| Value betting | Implied probability, trh bez marže (power metóda), fair odds, EV = p × kurz − 1, value %, edge, CLV. Kritériá: EV, Confidence, kurzové pásmo, podozrivý rozdiel voči trhu, pamäť agenta, denný limit. Inak **NO BET**. |
| Ukladanie | Predikcie a trhy sú **append-only**: DB trigger zakazuje UPDATE aj DELETE. Revízie majú časové pečiatky. Finálna predikcia sa zamkne pred výkopom. |
| Vyhodnotenie | Výsledok, win/loss/push, log-loss, Brier, CLV voči záverečnému kurzu, flat profit, analýza chyby (typy chýb) |
| Strojové učenie | Walk-forward (mesačný refit), časové rozdelenie train/val/test, výber kandidáta iba na validácii, champion–challenger na teste, párový bootstrap (p < 0,10) a kontrola kalibrácie (ECE). Nasadí sa iba preukázateľne lepší model. Všetky verzie sú uložené a dá sa k nim vrátiť (rollback). |
| Pamäť agenta | Liga × trh: ROI, CLV, počet tipov. Pri 100 a viac tipoch so záporným CLV sa trh prepne na „iba sledovať“. Liga: štatisticky významná systematická chyba gólov sa premietne do korekčného faktora (0,90 až 1,10). |
| Money management | Fractional Kelly s tvrdým stropom 0,25, max. vklad na stávku (predvolene 2 %), denná expozícia (6 %), drawdown, oddelené účty paper a reálny. Žiadny martingale. |
| Automatizácia | Celery Beat: ráno o 6:00 kompletný cyklus, cez deň každé 2 h, pred zápasom každých 10 min finálna predikcia, každých 30 min kurzy, každú hodinu výsledky a vyhodnotenie, v nedeľu o 3:00 tréning |
| Dashboard | Next.js, dark mode, 10 sekcií: Dashboard, Today's Matches, AI Predictions, Best Value Bets, Match Analysis, Performance, Learning Center, Bankroll, History, Settings |

## Spustenie (Windows, Docker Desktop)

1. Nainštaluj [Docker Desktop](https://www.docker.com/products/docker-desktop/).
2. Stiahni repozitár a v jeho priečinku vytvor `.env`:
   ```
   copy .env.example .env
   ```
   Doplň `APP_PASSWORD`, `SECRET_KEY` a API kľúče (pozri nižšie).
3. Spusti:
   ```
   docker compose up -d --build
   ```
4. Otvor http://localhost:3000 a prihlás sa heslom `APP_PASSWORD`.
5. V **Settings → Automatizácia** spusti postupne:
   1. **Stiahnuť históriu (6 sezón)**: pre top ligy trvá pár minút, pre SK ligy treba `API_FOOTBALL_KEY`.
   2. **Zápasy a výsledky**
   3. **Tréning modelu**: výsledok uvidíš v Learning Center.
   4. **Predikcie (7 dní)**

   Odvtedy všetko beží automaticky podľa harmonogramu.

## Čo treba nakonfigurovať

| Premenná | Povinné | Na čo | Cena |
|---|---|---|---|
| `APP_PASSWORD`, `SECRET_KEY` | áno | prihlásenie | – |
| `API_FOOTBALL_KEY` | pre SK ligy, zranenia a zostavy | https://dashboard.api-football.com | Free 100 req/deň, Pro 16 $/mes. |
| `ODDS_API_KEY` | odporúčané | kurzy Pinnacle pre EV a CLV v top ligách | Free 500 kreditov, 20K 30 $/mes. |
| `ANTHROPIC_API_KEY` | voliteľné | AI vyťaženie udalostí zo správ | podľa spotreby |

Bez kľúčov aplikácia funguje pre Premier League, Serie A a La Ligu (história, nadchádzajúce zápasy a kurzy z football-data.co.uk). Kľúče sú uložené iba na serveri v `.env` a do prehliadača sa nikdy nedostanú.

## Lokálny vývoj bez Dockeru

```bash
# backend
cd backend
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export DATABASE_URL=postgresql+psycopg://afba:afba@localhost:5432/afba
uvicorn app.main:app --reload
celery -A app.worker.celery_app worker -l info     # voliteľne
celery -A app.worker.celery_app beat -l info       # voliteľne

# frontend
cd frontend && npm install && npm run dev
```

Testy (potrebujú PostgreSQL s databázou `afba_test`): `cd backend && pytest`.

## Štruktúra

```
backend/app/
  providers/   adaptéry zdrojov dát (football-data.co.uk, API-Football, The Odds API)
  engine/      Elo, Dixon-Coles, trhy, value, Kelly, Confidence Score
  ml/          point-in-time features, modely, tréning a champion–challenger
  services/    ingest, predikcie, vyhodnotenie, výkonnosť, bankroll, správy, úlohy
  api/         REST API pre frontend
  worker.py    Celery + harmonogram
frontend/app/  10 sekcií dashboardu
```

## Pridanie ligy

`POST /api/competitions` s kódom, názvom, krajinou a ID u poskytovateľov, napr. `{"code":"BL1","name":"Bundesliga","country":"Germany","is_top_league":true,"provider_ids":{"api_football":78,"football_data":"D1","odds_api":"soccer_germany_bundesliga"}}`. Potom spusti „Stiahnuť históriu“.

## Známe obmedzenia (fáza 1)

- **xG** je zatiaľ iba z API-Football (ak ho poskytuje pre daný zápas). Pre slovenské ligy xG nie je, preto majú nižší Confidence Score a prísnejší prah EV (7 %).
- **Player Availability Model** používa prior koeficient 0,6 (nastaviteľný). Historické absencie nie sú v tréningových dátach, takže koeficient zatiaľ nie je naučený z histórie.
- **Správy** sa zobrazujú v analýze a ako riziká. Do pravdepodobností zatiaľ nevstupujú priamo, iba cez zranenia a tresty z API-Football.
- Pri 2. lige pokrytie štatistík a kurzov závisí od API-Football. Treba ho overiť po prvom stiahnutí.
