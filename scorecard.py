"""Public scorecard (2026-12-07): what the map said at the test sites, scored against what then happened there.

Every run logs the chance the page showed at each live test pair (the 25 km grid cell holding it, the same number
a visitor standing there sees) into pred_history.csv: 'now' (p0) and '2 hours ahead' (p2), keyed by the pairs' data
hour h. Matching the training table (rtk_model.table: decision time D = label hour - lead, pair status from D - 2 h),
p0 is the chance for hour h + 2 and p2 for hour h + 4. Each is scored against that pair's row in
rtk_now_history.csv once it has a result (blank hours are left out, not counted as fine). The record travels with
the site in data/, like the hourly record, so it builds up across cloud runs.

Nothing is recomputed after the fact: only chances that were live on the page count, so the record starts the day
the switch goes on. OFF-SWITCH, default off: HELIO_SCORECARD=1 (cloud workflow) or ref/scorecard.flag (PC).
    python scorecard.py        (prints the summary from the PC's copies of the two records)"""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
PRED = ROOT / "pred_history.csv"
HIST = ROOT / "rtk_now_history.csv"
LIVE = {"ok", "recovering", "degraded", "failing"}
BINS = [(0, 10), (10, 30), (30, 60), (60, 101)]          # chance bands for the all-time table, in percent
DAYS = 30                                               # days in the chart


def on():
    return os.environ.get("HELIO_SCORECARD") == "1" or (ROOT / "ref" / "scorecard.flag").exists()


def at_pairs(c, R):
    """The page's chances at each live test pair: grid cell nearest the pair (rtk_live grid, row = lat)."""
    g = c["grid"]
    rows = []
    for r in R[R.status.isin(LIVE) & R.good.notna()].itertuples():
        i, j = round((r.lat - g["lat0"]) / g["step"]), round((r.lon - g["lon0"]) / g["step"])
        if not (0 <= i < g["rows"] and 0 <= j < g["cols"]):
            continue
        if c["p0"][i, j] == 255:                         # cell over water (a coastal pair): nearest land cell around it
            near = [(abs(a) + abs(b), i + a, j + b) for a in (-1, 0, 1) for b in (-1, 0, 1)
                    if 0 <= i + a < g["rows"] and 0 <= j + b < g["cols"] and c["p0"][i + a, j + b] != 255]
            if not near:
                continue
            _, i, j = min(near)
        p0, p2 = int(c["p0"][i, j]), int(c["p2"][i, j])
        rows.append((f"{r.base}-{r.rover}", p0, p2))
    return rows


def log(c, R, h):
    """Add this run's chances at the pairs, replacing the same data hour if an earlier run of it logged one
    (the last run of an hour is what the page showed longest)."""
    made = h.strftime("%Y-%m-%d %H:00")
    new = pd.DataFrame(at_pairs(c, R), columns=["pair", "p0", "p2"])
    if new.empty:
        return 0
    new.insert(0, "made", made)
    if PRED.exists():
        old = pd.read_csv(PRED)
        new = pd.concat([old[old.made != made], new], ignore_index=True)
    tmp = PRED.with_suffix(".tmp")
    new.sort_values(["made", "pair"]).to_csv(tmp, index=False)
    os.replace(tmp, PRED)
    return int((new.made == made).sum())


def scored(P=None, H=None):
    """One row per (prediction, lead) with its outcome: target hour, said (0-1), bad (0/1)."""
    P = pd.read_csv(PRED) if P is None else P
    H = pd.read_csv(HIST) if H is None else H
    H = H[H.good.notna()].copy()
    H["t"] = pd.to_datetime(H.day) + pd.to_timedelta(H.hour.astype(float), unit="h")
    out = H.set_index(["pair", "t"]).bad.astype(str).str.lower().eq("true").astype(int)
    out = out[~out.index.duplicated(keep="last")]
    made = pd.to_datetime(P.made)
    parts = []
    for lead in (0, 2):
        t = made + pd.Timedelta(hours=2 + lead)
        bad = out.reindex(list(zip(P.pair, t))).values
        parts.append(pd.DataFrame({"lead": lead, "pair": P.pair.values, "t": t.values,
                                   "said": P[f"p{lead}"].values / 100, "bad": bad}))
    S = pd.concat(parts, ignore_index=True)
    return S[S.bad.notna()]


def summary(now=None, P=None, H=None):
    """What the page shows: yesterday (UTC) for both leads, the last 30 days by day for the 2-hour chance, and
    every scored hour so far by chance band. None if nothing is scored yet."""
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    if P is None and not PRED.exists():
        return None
    S = scored(P, H)
    P = pd.read_csv(PRED) if P is None else P
    start = str(P.made.min())[:10]
    if S.empty:
        return {"start": start, "yesterday": None, "days": [], "bands": []}
    S["day"] = S.t.dt.strftime("%Y-%m-%d")
    yday = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    y = {}
    for lead in (0, 2):
        k = S[(S.day == yday) & (S.lead == lead)]
        if len(k):
            y[f"lead{lead}"] = {"n": int(len(k)), "said": round(float(k.said.mean()) * 100, 1),
                                "happened": round(float(k.bad.mean()) * 100, 1), "bad_hours": int(k.bad.sum()),
                                "warned": int(((k.said >= 0.3) & (k.bad == 1)).sum()), "pairs": int(k.pair.nunique())}
    L2 = S[S.lead == 2]
    first = (now - timedelta(days=DAYS)).strftime("%Y-%m-%d")
    days = [{"day": d, "n": int(len(g)), "said": round(float(g.said.mean()) * 100, 1),
             "happened": round(float(g.bad.mean()) * 100, 1)}
            for d, g in L2[(L2.day >= first) & (L2.day < now.strftime("%Y-%m-%d"))].groupby("day")]
    bands = []
    for lo, hi in BINS:
        g = L2[(L2.said * 100 >= lo) & (L2.said * 100 < hi)]
        bands.append({"band": f"{lo}-{min(hi, 100)}%", "n": int(len(g)),
                      "said": round(float(g.said.mean()) * 100, 1) if len(g) else None,
                      "happened": round(float(g.bad.mean()) * 100, 1) if len(g) else None})
    return {"start": start, "yday": yday, "yesterday": y or None, "days": days, "bands": bands,
            "scored": int(len(L2))}


if __name__ == "__main__":
    print(json.dumps(summary(), indent=1))
