"""AI News Intelligence.

1. Zber správ z RSS zdrojov (nastaviteľné v Settings) a priradenie k tímom podľa názvu.
2. Ak je nastavený ANTHROPIC_API_KEY, Claude z textu vyťaží štruktúrované udalosti
   (zranenie, trest, zmena trénera, rotácia, únava, motivácia, konflikt) s príznakom, či je informácia
   potvrdená. Claude dostane iba text správy a nesmie nič dopĺňať – každá udalosť má zdroj a dátum.
Neoverené špekulácie sa ukladajú s confirmed=false a nízkou spoľahlivosťou; zobrazujú sa ako riziko,
nie ako fakt.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Match, NewsEvent, NewsItem, Team
from app.providers.base import normalize_name
from app.services.settings_store import get_effective_settings

CLAUDE_MODEL = "claude-sonnet-5-5"
EVENT_TYPES = ["injury", "suspension", "return", "coach_change", "rotation", "fatigue", "motivation", "dressing_room", "transfer", "other"]


def _parse_rss(xml_text: str) -> list[dict]:
    items = []
    root = ET.fromstring(xml_text)
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        desc = re.sub(r"<[^>]+>", " ", it.findtext("description") or "").strip()
        pub = it.findtext("pubDate")
        try:
            published = parsedate_to_datetime(pub).astimezone(timezone.utc) if pub else None
        except (TypeError, ValueError):
            published = None
        if title and link:
            items.append({"title": title, "url": link, "text": desc, "published_at": published})
    return items


def _relevant_teams(db: Session) -> list[Team]:
    soon = datetime.now(timezone.utc) + timedelta(days=7)
    ids = set()
    for m in db.scalars(select(Match).where(Match.status == "scheduled", Match.kickoff_utc <= soon)):
        ids.update([m.home_team_id, m.away_team_id])
    return db.scalars(select(Team).where(Team.id.in_(ids))).all() if ids else []


def fetch_news(db: Session) -> dict:
    s = get_effective_settings(db)
    teams = _relevant_teams(db)
    keys = [(t, {normalize_name(t.name), *[normalize_name(a) for a in t.aliases]}) for t in teams]
    added = 0
    for feed in s["news_feeds"]:
        try:
            r = httpx.get(feed, timeout=20, follow_redirects=True, headers={"User-Agent": "afba/1.0"})
            r.raise_for_status()
            items = _parse_rss(r.text)
        except (httpx.HTTPError, ET.ParseError):
            continue
        source = httpx.URL(feed).host
        for it in items:
            text = normalize_name(f"{it['title']} {it['text']}")
            team = next((t for t, names in keys if any(n and len(n) > 3 and f" {n} " in f" {text} " for n in names)), None)
            if team is None or db.scalar(select(NewsItem.id).where(NewsItem.url == it["url"])):
                continue
            item = NewsItem(team_id=team.id, title=it["title"][:512], url=it["url"][:1024], published_at=it["published_at"],
                            raw_text=it["text"], source=source, valid_from=it["published_at"], reliability=0.7)
            db.add(item)
            db.flush()
            for ev in extract_events(team.name, it["title"], it["text"]):
                db.add(NewsEvent(news_item_id=item.id, team_id=team.id, event_type=ev["event_type"],
                                 description=ev["description"][:512], confirmed=ev["confirmed"],
                                 impact_estimate=ev.get("impact"), source=source,
                                 valid_from=it["published_at"], reliability=0.8 if ev["confirmed"] else 0.3))
            added += 1
    db.commit()
    return {"news_added": added, "teams_tracked": len(teams), "llm": bool(get_settings().anthropic_api_key)}


def extract_events(team: str, title: str, text: str) -> list[dict]:
    key = get_settings().anthropic_api_key
    if not key:
        return []
    prompt = (
        f"Si analytik futbalových správ. Z textu nižšie vyťaž iba udalosti, ktoré môžu ovplyvniť najbližší zápas tímu {team}. "
        f"Nič si nedomýšľaj a nepoužívaj vlastné znalosti – iba to, čo je v texte. "
        f"Ak text informáciu iba špekuluje, nastav confirmed=false. Vráť JSON pole objektov "
        f'{{"event_type": jeden z {EVENT_TYPES}, "description": krátky popis po slovensky, "confirmed": bool, '
        f'"impact": číslo od -1 (výrazne oslabí tím) do 1 (výrazne posilní)}}. Ak nič relevantné, vráť [].\n\n'
        f"NADPIS: {title}\nTEXT: {text[:4000]}"
    )
    try:
        r = httpx.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": CLAUDE_MODEL, "max_tokens": 800, "messages": [{"role": "user", "content": prompt}]},
            timeout=60,
        )
        r.raise_for_status()
        content = "".join(b.get("text", "") for b in r.json().get("content", []))
        m = re.search(r"\[.*\]", content, re.S)
        events = json.loads(m.group(0)) if m else []
    except (httpx.HTTPError, ValueError, json.JSONDecodeError):
        return []
    out = []
    for e in events:
        if isinstance(e, dict) and e.get("event_type") in EVENT_TYPES and e.get("description"):
            out.append({"event_type": e["event_type"], "description": str(e["description"]),
                        "confirmed": bool(e.get("confirmed")), "impact": float(e["impact"]) if isinstance(e.get("impact"), (int, float)) else None})
    return out
