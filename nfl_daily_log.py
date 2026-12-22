#!/usr/bin/env python3
"""NFL daily projection log.

Each run (1) logs a projection for every game kicking off in the next few days,
once, before it is played, and (2) fills in results for logged games that have
finished. Pre-game fields are never rewritten, so the record is honest.

Usage:  python nfl_daily_log.py [--log nfl_pick_log.csv] [--window 3]
Needs:  pip install pandas
Data:   nflverse games.csv (scores plus closing spread/total lines)
"""
import argparse, datetime as dt, os
import pandas as pd

URL = "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"
K, CARRY, HA = 0.07, 0.6, 2.5      # tuned on 2003-2014, tested on 2015-2025
FLAG_GAP = 3.0                      # flag games where model and book differ by 3+ pts
COLS = ["logged_at_utc", "game_id", "gameday", "away", "home", "model_home_margin",
        "book_home_margin", "total_line", "gap", "model_side", "flagged",
        "final_away", "final_home", "su_correct", "ats_result"]

def load():
    d = pd.read_csv(URL).sort_values(["gameday", "game_id"]).reset_index(drop=True)
    fix = {"OAK": "LV", "SD": "LAC", "STL": "LA", "LAR": "LA"}
    d["home_team"] = d.home_team.replace(fix)
    d["away_team"] = d.away_team.replace(fix)
    r, prev, preds = {}, None, []
    for g in d.itertuples():
        if prev is not None and g.season != prev:
            r = {t: v * CARRY for t, v in r.items()}
        prev = g.season
        rh, ra = r.get(g.home_team, 0.0), r.get(g.away_team, 0.0)
        pred = rh - ra + HA
        preds.append(pred)
        if pd.notna(g.home_score):
            e = (g.home_score - g.away_score) - pred
            r[g.home_team], r[g.away_team] = rh + K * e, ra - K * e
    d["model"] = preds
    return d

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", default="nfl_pick_log.csv")
    ap.add_argument("--window", type=int, default=3)
    ap.add_argument("--asof", default=None, help="test only: pretend today is YYYY-MM-DD")
    a = ap.parse_args()
    now = dt.datetime.now(dt.timezone.utc)
    today = dt.date.fromisoformat(a.asof) if a.asof else now.date()
    stop = (today + dt.timedelta(days=a.window)).isoformat()
    d = load()
    log = pd.read_csv(a.log) if os.path.exists(a.log) else pd.DataFrame(columns=COLS)

    for c in ("final_away", "final_home", "su_correct", "ats_result"):
        log[c] = log[c].astype(object)   # result columns start empty; allow mixed values

    # 1) log upcoming games once
    new = d[d.home_score.isna() & (d.gameday >= today.isoformat()) & (d.gameday <= stop)
            & d.spread_line.notna() & ~d.game_id.isin(set(log.game_id))]
    rows = []
    for g in new.itertuples():
        gap = round(g.model - g.spread_line, 1)
        side = "home" if gap > 0 else "away" if gap < 0 else "none"
        rows.append([now.strftime("%Y-%m-%d %H:%M"), g.game_id, g.gameday, g.away_team,
                     g.home_team, round(g.model, 1), g.spread_line, g.total_line, gap,
                     side, abs(gap) >= FLAG_GAP, None, None, None, None])
    if rows:
        add = pd.DataFrame(rows, columns=COLS)
        log = add if log.empty else pd.concat([log, add], ignore_index=True)

    # 2) grade finished games (only result columns change)
    idx = d.set_index("game_id")
    for i, row in log.iterrows():
        if pd.notna(row.final_home) or row.game_id not in idx.index:
            continue
        g = idx.loc[row.game_id]
        if pd.isna(g.home_score):
            continue
        res = g.home_score - g.away_score
        log.loc[i, ["final_away", "final_home"]] = [g.away_score, g.home_score]
        log.loc[i, "su_correct"] = ("tie" if res == 0 else
                                    bool((row.model_home_margin > 0) == (res > 0)))
        if row.model_side == "none":
            log.loc[i, "ats_result"] = "none"
        elif res == row.book_home_margin:
            log.loc[i, "ats_result"] = "push"
        else:
            log.loc[i, "ats_result"] = ("win" if (res > row.book_home_margin) == (row.model_side == "home") else "loss")
    log.to_csv(a.log, index=False)

    # 3) summary
    gr = log[log.final_home.notna()]
    print(f"Logged {len(rows)} new game(s). Total logged: {len(log)}. Graded: {len(gr)}.")
    su = gr[gr.su_correct.isin([True, False, "True", "False"])]
    if len(su):
        c = (su.su_correct.astype(str) == "True").sum()
        print(f"Straight-up winners: {c}/{len(su)} ({c/len(su):.1%})")
    for name, sub in (("All games", gr), ("Flagged (gap>=3)", gr[gr.flagged.astype(str) == "True"])):
        w = (sub.ats_result == "win").sum(); l = (sub.ats_result == "loss").sum()
        if w + l:
            print(f"Against the spread, {name}: {w}-{l} ({w/(w+l):.1%}; need 52.4% to profit at -110)")

if __name__ == "__main__":
    main()
