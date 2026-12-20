"""Ukladanie normalizovaných dát od poskytovateľov do databázy (tímy, zápasy, štatistiky, kurzy, absencie)."""
from __future__ import annotations

import difflib
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Competition, Injury, Lineup, Match, MatchStatistics, OddsSnapshot, Team
from app.providers.base import InjuryRecord, MatchRecord, OddsRecord, TeamStatsRecord, normalize_name


class TeamResolver:
    """Mapuje názvy tímov od rôznych poskytovateľov na jeden interný tím."""

    def __init__(self, db: Session):
        self.db = db
        self._cache: dict[tuple, int] = {}

    def resolve(self, name: str, country: str, provider: str, provider_id: str | None = None) -> Team:
        key = (provider, provider_id or name, country)
        if key in self._cache:
            return self.db.get(Team, self._cache[key])
        teams = self.db.scalars(select(Team).where(Team.country == country)).all()
        team = None
        if provider_id:
            team = next((t for t in teams if str(t.provider_ids.get(provider)) == str(provider_id)), None)
        if team is None:
            norm = normalize_name(name)
            team = next(
                (t for t in teams if normalize_name(t.name) == norm or norm in [normalize_name(a) for a in t.aliases]),
                None,
            )
        if team is None and teams:
            names = {normalize_name(t.name): t for t in teams}
            match = difflib.get_close_matches(normalize_name(name), list(names), n=1, cutoff=0.88)
            if match:
                team = names[match[0]]
        if team is None:
            team = Team(name=name, country=country, provider_ids={}, aliases=[])
            self.db.add(team)
            self.db.flush()
        changed = False
        if provider_id and str(team.provider_ids.get(provider)) != str(provider_id):
            team.provider_ids = {**team.provider_ids, provider: str(provider_id)}
            changed = True
        if name != team.name and name not in team.aliases:
            team.aliases = [*team.aliases, name]
            changed = True
        if changed:
            self.db.flush()
        self._cache[key] = team.id
        return team


def _apply_stats(db: Session, match: Match, team: Team, is_home: bool, s: TeamStatsRecord, source: str) -> None:
    row = db.scalar(select(MatchStatistics).where(MatchStatistics.match_id == match.id, MatchStatistics.team_id == team.id))
    if row is None:
        row = MatchStatistics(match_id=match.id, team_id=team.id, is_home=is_home)
        db.add(row)
    for f in ("shots", "shots_on_target", "corners", "fouls", "yellow_cards", "red_cards", "possession", "pass_accuracy", "xg"):
        v = getattr(s, f)
        if v is not None:
            setattr(row, f, v)
    row.source = source
    row.fetched_at = datetime.now(timezone.utc)


def add_odds(db: Session, match: Match, odds: list[OddsRecord], source: str) -> int:
    """Kurzy sa ukladajú ako história (nový riadok pri zmene), nikdy sa neprepisujú."""
    added = 0
    now = datetime.now(timezone.utc)
    for o in odds:
        last = db.scalar(
            select(OddsSnapshot)
            .where(
                OddsSnapshot.match_id == match.id,
                OddsSnapshot.bookmaker == o.bookmaker,
                OddsSnapshot.market == o.market,
                OddsSnapshot.selection == o.selection,
                OddsSnapshot.line.is_(None) if o.line is None else OddsSnapshot.line == o.line,
                OddsSnapshot.is_closing == o.is_closing,
            )
            .order_by(OddsSnapshot.captured_at.desc())
            .limit(1)
        )
        if last is not None and abs(last.price - o.price) < 1e-9:
            continue
        captured = o.captured_at
        if captured is None:
            # historické CSV: predzápasový kurz ~ deň pred zápasom, záverečný tesne pred výkopom
            captured = match.kickoff_utc - (timedelta(minutes=1) if o.is_closing else timedelta(hours=24))
        db.add(OddsSnapshot(
            match_id=match.id, bookmaker=o.bookmaker, market=o.market, selection=o.selection, line=o.line,
            price=o.price, captured_at=captured, is_opening=o.is_opening, is_closing=o.is_closing,
            source=source, fetched_at=now, reliability=0.95 if o.bookmaker == "Pinnacle" else 0.85,
        ))
        added += 1
    return added


def find_match(db: Session, comp: Competition, home: Team, away: Team, kickoff: datetime, provider: str | None = None,
               provider_match_id: str | None = None) -> Match | None:
    if provider_match_id:
        for m in db.scalars(select(Match).where(Match.competition_id == comp.id, Match.home_team_id == home.id,
                                                Match.away_team_id == away.id)):
            if str(m.provider_ids.get(provider)) == str(provider_match_id):
                return m
    return db.scalar(
        select(Match).where(
            Match.competition_id == comp.id,
            Match.home_team_id == home.id,
            Match.away_team_id == away.id,
            Match.kickoff_utc.between(kickoff - timedelta(days=4), kickoff + timedelta(days=4)),
        )
    )


def upsert_matches(db: Session, records: list[MatchRecord]) -> dict:
    resolver = TeamResolver(db)
    comps = {c.code: c for c in db.scalars(select(Competition))}
    stats = {"created": 0, "updated": 0, "odds": 0}
    now = datetime.now(timezone.utc)
    for r in records:
        comp = comps.get(r.competition_code)
        if comp is None:
            continue
        home = resolver.resolve(r.home_team, comp.country, r.provider, r.home_provider_id)
        away = resolver.resolve(r.away_team, comp.country, r.provider, r.away_provider_id)
        m = find_match(db, comp, home, away, r.kickoff_utc, r.provider, r.provider_match_id)
        if m is None:
            m = Match(competition_id=comp.id, season=r.season, kickoff_utc=r.kickoff_utc, home_team_id=home.id,
                      away_team_id=away.id, provider_ids={}, source=r.provider, reliability=r.reliability)
            db.add(m)
            stats["created"] += 1
        else:
            stats["updated"] += 1
        # Výsledok neprepisujeme na "scheduled", ak ho už máme z iného zdroja
        if r.status == "finished" or m.status != "finished":
            m.status = r.status
            m.kickoff_utc = r.kickoff_utc
        if r.home_goals is not None:
            m.home_goals, m.away_goals = r.home_goals, r.away_goals
            m.ht_home_goals, m.ht_away_goals = r.ht_home_goals, r.ht_away_goals
        if r.round:
            m.round = r.round
        if r.provider_match_id:
            m.provider_ids = {**(m.provider_ids or {}), r.provider: r.provider_match_id}
        m.fetched_at = now
        db.flush()
        if r.home_stats:
            _apply_stats(db, m, home, True, r.home_stats, r.provider)
        if r.away_stats:
            _apply_stats(db, m, away, False, r.away_stats, r.provider)
        if r.odds:
            stats["odds"] += add_odds(db, m, r.odds, r.provider)
    db.commit()
    return stats


def match_by_teams(db: Session, comp: Competition, home_name: str, away_name: str, kickoff: datetime, provider: str) -> Match | None:
    resolver = TeamResolver(db)
    home = resolver.resolve(home_name, comp.country, provider)
    away = resolver.resolve(away_name, comp.country, provider)
    return find_match(db, comp, home, away, kickoff)


def replace_injuries(db: Session, match: Match, records: list[InjuryRecord], provider: str) -> int:
    """Absencie k zápasu: staré záznamy sa označia ako neaktuálne (história ostáva), nové sa pridajú."""
    now = datetime.now(timezone.utc)
    for old in db.scalars(select(Injury).where(Injury.match_id == match.id, Injury.status == "active")):
        old.status = "superseded"
        old.valid_until = now
    resolver = TeamResolver(db)
    comp = db.get(Competition, match.competition_id)
    for r in records:
        team = resolver.resolve(r.team, comp.country, provider, r.provider_team_id)
        db.add(Injury(team_id=team.id, match_id=match.id, player_name=r.player_name, absence_type=r.absence_type,
                      reason=r.reason, status="active", source=provider, fetched_at=now, valid_from=now,
                      reliability=0.85))
    db.commit()
    return len(records)


def replace_lineups(db: Session, match: Match, rows: list[dict], provider: str, lineup_type: str = "confirmed") -> int:
    now = datetime.now(timezone.utc)
    db.query(Lineup).filter(Lineup.match_id == match.id, Lineup.lineup_type == lineup_type).delete()
    resolver = TeamResolver(db)
    comp = db.get(Competition, match.competition_id)
    for r in rows:
        team = resolver.resolve(r["team"], comp.country, provider, r.get("team_provider_id"))
        db.add(Lineup(match_id=match.id, team_id=team.id, player_name=r["player"], is_starter=r["is_starter"],
                      lineup_type=lineup_type, source=provider, fetched_at=now, reliability=0.95))
    db.commit()
    return len(rows)
