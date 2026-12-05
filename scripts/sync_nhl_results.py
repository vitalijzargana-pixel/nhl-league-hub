#!/usr/bin/env python3
"""Sync official NHL scores into the shared JSON store used by NHL League Hub."""
from __future__ import annotations

import json
import re
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML_PATH = ROOT / "index.html"
RESULTS_PATH = ROOT / "data" / "results.json"
API = "https://api-web.nhle.com/v1/score/"
MANUAL_TEAMS = {"SJS", "EDM"}
FINAL_STATES = {"FINAL", "OFF"}


def load_calendar():
    html = HTML_PATH.read_text(encoding="utf-8")
    marker = "const DB="
    start = html.find(marker)
    if start < 0:
        raise RuntimeError("Could not find const DB in index.html")
    decoder = json.JSONDecoder()
    db, _ = decoder.raw_decode(html[start + len(marker):])
    if not isinstance(db, dict) or not isinstance(db.get("games"), list):
        raise RuntimeError("Unexpected calendar structure in index.html")
    return db


def fetch_scoreboard(day: str):
    request = urllib.request.Request(
        API + day,
        headers={
            "User-Agent": "NHL-League-Hub/1.0",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def result_type(game: dict) -> str:
    outcome = game.get("gameOutcome") or {}
    period_type = outcome.get("lastPeriodType")
    if period_type in {"OT", "SO"}:
        return "OT"
    if period_type == "REG":
        return "REG"
    descriptor = game.get("periodDescriptor") or {}
    return "OT" if descriptor.get("periodType") in {"OT", "SO"} else "REG"


def main():
    db = load_calendar()
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    if RESULTS_PATH.exists():
        store = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    else:
        store = {"season": "20262027", "updatedAt": None, "results": {}}

    results = store.setdefault("results", {})
    today = date.today()
    by_day = {}
    for game in db["games"]:
        if game.get("away") in MANUAL_TEAMS or game.get("home") in MANUAL_TEAMS:
            continue
        day = game.get("date")
        if day and date.fromisoformat(day) <= today:
            by_day.setdefault(day, {})[(game["away"], game["home"])] = game["id"]

    # On first run, backfill every elapsed date in the site's calendar.
    # Later runs recheck the last 3 days to catch postponed/finalized games.
    if not results:
        days = sorted(by_day)
    else:
        cutoff = (today - timedelta(days=3)).isoformat()
        days = [day for day in sorted(by_day) if day >= cutoff]

    checked = changed = skipped = 0
    for day in days:
        try:
            payload = fetch_scoreboard(day)
        except Exception as exc:
            print(f"WARNING: scoreboard {day}: {exc}")
            continue

        for game in payload.get("games", []):
            away = game.get("awayTeam") or {}
            home = game.get("homeTeam") or {}
            key = (away.get("abbrev"), home.get("abbrev"))
            game_id = by_day.get(day, {}).get(key)
            if not game_id:
                continue

            checked += 1
            if game.get("gameState") not in FINAL_STATES:
                continue
            away_goals = away.get("score")
            home_goals = home.get("score")
            if not isinstance(away_goals, int) or not isinstance(home_goals, int):
                continue

            record = {
                "awayGoals": away_goals,
                "homeGoals": home_goals,
                "resultType": result_type(game),
                "source": "NHL API",
                "nhlGameId": game.get("id"),
                "updatedAt": today.isoformat(),
            }
            if results.get(game_id) != record:
                results[game_id] = record
                changed += 1

    store["season"] = "20262027"
    store["updatedAt"] = today.isoformat()
    store["results"] = results
    RESULTS_PATH.write_text(
        json.dumps(store, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"Checked {checked} scheduled games; "
        f"added/updated {changed} results; skipped manual SJS/EDM games."
    )


if __name__ == "__main__":
    main()
