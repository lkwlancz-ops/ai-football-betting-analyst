"""Databázová schéma.

Princípy:
- Každý dátový vstup má zdroj, čas získania a hodnotenie spoľahlivosti.
- Predikcie sú append-only (DB trigger zakazuje UPDATE/DELETE, viď app/init_db.py).
- Výsledky predikcií sa ukladajú do samostatnej tabuľky, takže pôvodná predikcia sa nikdy nemení.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SourceMixin:
    """Pôvod a kvalita každého dátového vstupu."""

    source: Mapped[str] = mapped_column(String(64), default="unknown")
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reliability: Mapped[float] = mapped_column(Float, default=0.8)


# ---------------------------------------------------------------- referenčné dáta
class Competition(Base):
    __tablename__ = "competitions"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)  # napr. EPL, SVK1
    name: Mapped[str] = mapped_column(String(128))
    country: Mapped[str] = mapped_column(String(64))
    tier: Mapped[int] = mapped_column(Integer, default=1)
    is_top_league: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    has_xg: Mapped[bool] = mapped_column(Boolean, default=False)
    # Ligy sa pridávajú konfiguráciou: ID u poskytovateľov dát
    provider_ids: Mapped[dict] = mapped_column(JSON, default=dict)


class Team(Base):
    __tablename__ = "teams"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    country: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_ids: Mapped[dict] = mapped_column(JSON, default=dict)
    aliases: Mapped[list] = mapped_column(JSON, default=list)
    __table_args__ = (UniqueConstraint("name", "country", name="uq_team_name_country"),)


class Player(Base):
    __tablename__ = "players"
    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(128))
    position: Mapped[str | None] = mapped_column(String(32), nullable=True)
    provider_ids: Mapped[dict] = mapped_column(JSON, default=dict)
    is_key_player: Mapped[bool] = mapped_column(Boolean, default=False)


# ---------------------------------------------------------------- zápasy a štatistiky
class Match(SourceMixin, Base):
    __tablename__ = "matches"
    id: Mapped[int] = mapped_column(primary_key=True)
    competition_id: Mapped[int] = mapped_column(ForeignKey("competitions.id"), index=True)
    season: Mapped[str] = mapped_column(String(16))
    kickoff_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    home_team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    away_team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    status: Mapped[str] = mapped_column(String(16), default="scheduled")  # scheduled/live/finished/postponed
    home_goals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_goals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ht_home_goals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ht_away_goals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    round: Mapped[str | None] = mapped_column(String(32), nullable=True)
    provider_ids: Mapped[dict] = mapped_column(JSON, default=dict)

    competition: Mapped[Competition] = relationship()
    home_team: Mapped[Team] = relationship(foreign_keys=[home_team_id])
    away_team: Mapped[Team] = relationship(foreign_keys=[away_team_id])
    __table_args__ = (
        UniqueConstraint("competition_id", "kickoff_utc", "home_team_id", "away_team_id", name="uq_match"),
    )


class MatchStatistics(SourceMixin, Base):
    __tablename__ = "match_statistics"
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"), index=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    is_home: Mapped[bool] = mapped_column(Boolean)
    shots: Mapped[int | None] = mapped_column(Integer, nullable=True)
    shots_on_target: Mapped[int | None] = mapped_column(Integer, nullable=True)
    xg: Mapped[float | None] = mapped_column(Float, nullable=True)
    possession: Mapped[float | None] = mapped_column(Float, nullable=True)
    pass_accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    corners: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fouls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    yellow_cards: Mapped[int | None] = mapped_column(Integer, nullable=True)
    red_cards: Mapped[int | None] = mapped_column(Integer, nullable=True)
    __table_args__ = (UniqueConstraint("match_id", "team_id", name="uq_match_stats"),)


class PlayerMatchStats(SourceMixin, Base):
    __tablename__ = "player_match_stats"
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"), index=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"))
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    minutes: Mapped[int] = mapped_column(Integer, default=0)
    goals: Mapped[int] = mapped_column(Integer, default=0)
    assists: Mapped[int] = mapped_column(Integer, default=0)
    key_passes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    xg: Mapped[float | None] = mapped_column(Float, nullable=True)
    xa: Mapped[float | None] = mapped_column(Float, nullable=True)
    tackles: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rating: Mapped[float | None] = mapped_column(Float, nullable=True)


class StandingsSnapshot(SourceMixin, Base):
    __tablename__ = "standings_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    competition_id: Mapped[int] = mapped_column(ForeignKey("competitions.id"))
    season: Mapped[str] = mapped_column(String(16))
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    snapshot_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    position: Mapped[int] = mapped_column(Integer)
    points: Mapped[int] = mapped_column(Integer)
    played: Mapped[int] = mapped_column(Integer)
    goal_diff: Mapped[int] = mapped_column(Integer)


class Lineup(SourceMixin, Base):
    __tablename__ = "lineups"
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"), index=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    player_id: Mapped[int | None] = mapped_column(ForeignKey("players.id"), nullable=True)
    player_name: Mapped[str] = mapped_column(String(128))
    is_starter: Mapped[bool] = mapped_column(Boolean, default=True)
    lineup_type: Mapped[str] = mapped_column(String(16), default="confirmed")  # predicted/confirmed


# ---------------------------------------------------------------- absencie a správy
class Injury(SourceMixin, Base):
    __tablename__ = "injuries"
    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), index=True)
    player_id: Mapped[int | None] = mapped_column(ForeignKey("players.id"), nullable=True)
    player_name: Mapped[str] = mapped_column(String(128))
    absence_type: Mapped[str] = mapped_column(String(32))  # injury/suspension/doubtful/other
    reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    match_id: Mapped[int | None] = mapped_column(ForeignKey("matches.id"), nullable=True)
    expected_return: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="active")


class NewsItem(SourceMixin, Base):
    __tablename__ = "news_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(512))
    url: Mapped[str] = mapped_column(String(1024), unique=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)


class NewsEvent(SourceMixin, Base):
    """Štruktúrovaná udalosť vyťažená zo správy (napr. zranenie, zmena trénera)."""

    __tablename__ = "news_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    news_item_id: Mapped[int] = mapped_column(ForeignKey("news_items.id", ondelete="CASCADE"))
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"), nullable=True)
    event_type: Mapped[str] = mapped_column(String(32))
    description: Mapped[str] = mapped_column(String(512))
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    impact_estimate: Mapped[float | None] = mapped_column(Float, nullable=True)


# ---------------------------------------------------------------- kurzy
class OddsSnapshot(SourceMixin, Base):
    __tablename__ = "odds_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"), index=True)
    bookmaker: Mapped[str] = mapped_column(String(64))
    market: Mapped[str] = mapped_column(String(32))  # 1X2, OU, BTTS, DC
    selection: Mapped[str] = mapped_column(String(32))  # H, D, A, OVER, UNDER, YES, NO, 1X ...
    line: Mapped[float | None] = mapped_column(Float, nullable=True)
    price: Mapped[float] = mapped_column(Float)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    is_opening: Mapped[bool] = mapped_column(Boolean, default=False)
    is_closing: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (Index("ix_odds_lookup", "match_id", "market", "selection", "line"),)


# ---------------------------------------------------------------- modely a predikcie
class ModelVersion(Base):
    __tablename__ = "model_versions"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    version: Mapped[str] = mapped_column(String(32))
    algorithm: Mapped[str] = mapped_column(String(64))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    feature_set: Mapped[list] = mapped_column(JSON, default=list)
    trained_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="candidate")  # candidate/shadow/production/retired
    artifact_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    parent_version_id: Mapped[int | None] = mapped_column(ForeignKey("model_versions.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    promoted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class Prediction(Base):
    """APPEND-ONLY. Nikdy sa neupravuje ani nemaže (vynútené DB triggerom)."""

    __tablename__ = "predictions"
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), index=True)
    model_version_id: Mapped[int | None] = mapped_column(ForeignKey("model_versions.id"), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    is_final: Mapped[bool] = mapped_column(Boolean, default=False)
    stage: Mapped[str] = mapped_column(String(16), default="preliminary")  # preliminary/update/final/backtest
    lambda_home: Mapped[float] = mapped_column(Float)
    lambda_away: Mapped[float] = mapped_column(Float)
    probabilities: Mapped[dict] = mapped_column(JSON)
    top_scores: Mapped[list] = mapped_column(JSON, default=list)
    confidence_score: Mapped[int] = mapped_column(Integer)
    confidence_breakdown: Mapped[dict] = mapped_column(JSON, default=dict)
    risk_level: Mapped[str] = mapped_column(String(16))
    features_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    absences: Mapped[list] = mapped_column(JSON, default=list)
    sources: Mapped[list] = mapped_column(JSON, default=list)
    data_gaps: Mapped[list] = mapped_column(JSON, default=list)
    reasoning: Mapped[list] = mapped_column(JSON, default=list)
    recommendation: Mapped[dict] = mapped_column(JSON, default=dict)  # hlavný/alternatívny tip alebo NO BET

    match: Mapped[Match] = relationship()
    markets: Mapped[list["PredictionMarket"]] = relationship(back_populates="prediction")


class PredictionMarket(Base):
    """APPEND-ONLY. Hodnotenie jednotlivých trhov danej predikcie."""

    __tablename__ = "prediction_markets"
    id: Mapped[int] = mapped_column(primary_key=True)
    prediction_id: Mapped[int] = mapped_column(ForeignKey("predictions.id"), index=True)
    market: Mapped[str] = mapped_column(String(32))
    selection: Mapped[str] = mapped_column(String(32))
    line: Mapped[float | None] = mapped_column(Float, nullable=True)
    probability: Mapped[float] = mapped_column(Float)
    fair_odds: Mapped[float] = mapped_column(Float)
    best_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    bookmaker: Mapped[str | None] = mapped_column(String(64), nullable=True)
    implied_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    market_probability: Mapped[float | None] = mapped_column(Float, nullable=True)  # bez marže
    ev: Mapped[float | None] = mapped_column(Float, nullable=True)
    value_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    edge: Mapped[float | None] = mapped_column(Float, nullable=True)
    recommended: Mapped[bool] = mapped_column(Boolean, default=False)
    rejection_reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    stake_fraction: Mapped[float | None] = mapped_column(Float, nullable=True)

    prediction: Mapped[Prediction] = relationship(back_populates="markets")
    result: Mapped["PredictionResult | None"] = relationship(back_populates="market", uselist=False)


class PredictionResult(Base):
    __tablename__ = "prediction_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    prediction_market_id: Mapped[int] = mapped_column(
        ForeignKey("prediction_markets.id"), unique=True, index=True
    )
    settled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    outcome: Mapped[str] = mapped_column(String(8))  # win/loss/push/void
    closing_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    clv: Mapped[float | None] = mapped_column(Float, nullable=True)
    profit_flat: Mapped[float | None] = mapped_column(Float, nullable=True)  # 1 jednotka, iba pri cene
    log_loss: Mapped[float] = mapped_column(Float)
    brier: Mapped[float] = mapped_column(Float)

    market: Mapped[PredictionMarket] = relationship(back_populates="result")


class ErrorAnalysis(Base):
    __tablename__ = "error_analyses"
    id: Mapped[int] = mapped_column(primary_key=True)
    prediction_id: Mapped[int] = mapped_column(ForeignKey("predictions.id"), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    goal_error_home: Mapped[float] = mapped_column(Float)
    goal_error_away: Mapped[float] = mapped_column(Float)
    outcome_probability: Mapped[float] = mapped_column(Float)  # pravdepodobnosť, ktorú model dal skutočnému 1X2
    error_types: Mapped[list] = mapped_column(JSON, default=list)
    details: Mapped[dict] = mapped_column(JSON, default=dict)


# ---------------------------------------------------------------- bankroll
class BankrollAccount(Base):
    __tablename__ = "bankroll_accounts"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    mode: Mapped[str] = mapped_column(String(8), default="paper")  # paper/real
    currency: Mapped[str] = mapped_column(String(8), default="EUR")
    starting_balance: Mapped[float] = mapped_column(Float)
    kelly_fraction: Mapped[float] = mapped_column(Float, default=0.25)
    max_stake_pct: Mapped[float] = mapped_column(Float, default=0.02)
    auto_paper_bets: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Bet(Base):
    __tablename__ = "bets"
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("bankroll_accounts.id"), index=True)
    prediction_market_id: Mapped[int | None] = mapped_column(ForeignKey("prediction_markets.id"), nullable=True)
    match_id: Mapped[int | None] = mapped_column(ForeignKey("matches.id"), nullable=True)
    description: Mapped[str] = mapped_column(String(256))
    market: Mapped[str | None] = mapped_column(String(32), nullable=True)
    selection: Mapped[str | None] = mapped_column(String(32), nullable=True)
    line: Mapped[float | None] = mapped_column(Float, nullable=True)
    bookmaker: Mapped[str | None] = mapped_column(String(64), nullable=True)
    price: Mapped[float] = mapped_column(Float)
    stake: Mapped[float] = mapped_column(Float)
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(8), default="open")  # open/win/loss/push/void
    payout: Mapped[float | None] = mapped_column(Float, nullable=True)
    profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BankrollLedger(Base):
    __tablename__ = "bankroll_ledger"
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("bankroll_accounts.id"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    change: Mapped[float] = mapped_column(Float)
    balance_after: Mapped[float] = mapped_column(Float)
    reason: Mapped[str] = mapped_column(String(256))
    bet_id: Mapped[int | None] = mapped_column(ForeignKey("bets.id"), nullable=True)


# ---------------------------------------------------------------- učenie a pamäť
class TrainingRun(Base):
    __tablename__ = "training_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    model_version_id: Mapped[int | None] = mapped_column(ForeignKey("model_versions.id"), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    train_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    test_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    test_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    n_train: Mapped[int] = mapped_column(Integer, default=0)
    n_test: Mapped[int] = mapped_column(Integer, default=0)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    baseline_metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    compared_to_version_id: Mapped[int | None] = mapped_column(ForeignKey("model_versions.id"), nullable=True)
    promoted: Mapped[bool] = mapped_column(Boolean, default=False)
    decision: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="running")


class FeatureImportance(Base):
    __tablename__ = "feature_importance"
    id: Mapped[int] = mapped_column(primary_key=True)
    model_version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"), index=True)
    feature: Mapped[str] = mapped_column(String(64))
    importance: Mapped[float] = mapped_column(Float)


class CalibrationBin(Base):
    __tablename__ = "calibration_bins"
    id: Mapped[int] = mapped_column(primary_key=True)
    model_version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"), index=True)
    market: Mapped[str] = mapped_column(String(32))
    bin_index: Mapped[int] = mapped_column(Integer)
    predicted_avg: Mapped[float] = mapped_column(Float)
    observed_freq: Mapped[float] = mapped_column(Float)
    count: Mapped[int] = mapped_column(Integer)


class AgentMemory(Base):
    """Dlhodobá pamäť agenta: agregované poznatky, ktoré riadia rozhodovanie value enginu."""

    __tablename__ = "agent_memory"
    id: Mapped[int] = mapped_column(primary_key=True)
    scope: Mapped[str] = mapped_column(String(32))  # league_market, model, feature
    key: Mapped[str] = mapped_column(String(128))
    value: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (UniqueConstraint("scope", "key", name="uq_memory"),)


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)


class JobRun(Base):
    __tablename__ = "job_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    job_name: Mapped[str] = mapped_column(String(64), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="running")
    details: Mapped[dict] = mapped_column(JSON, default=dict)
