"""Hourly bookkeeping for storm reports, called by rtk_now.py after each run.

1. Appends this hour's pair results to gps/rtk_now_history.csv, in the same columns as rtk_v2_hours.csv
   (hour, good, n, pair, day, lat, lon, kp, bad), so storm_report.py can report storms after the batch data
   ends. Also appends the hour's sky-turbulence station readings to gps/turb_history.csv, for future replays.
2. The first run after a UTC day whose Kp reached 7 (G3, strong storm) writes that day's storm report
   (storm_report.py; two days if the day before was also Kp 7+) and refreshes the archive page (storm_index.py).
Each report is written once; delete gps/out/storm-DAY.html to have it redone."""
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
HIST = ROOT / "rtk_now_history.csv"
TURB = ROOT / "turb_history.csv"
BIG_KP = 7.0


def rescore_on():
    """Mending (2026-12-04): a re-run of an hour never blanks a pair that was already scored (record below), and
    backfill.py re-scores pairs left blank because their files posted after the hour's last run (~16% of pair-hours,
    mostly late-posting stations). Always on since 2026-12-22 (was HELIO_RESCORE / ref/use_rescore.flag)."""
    return True


def mend_kp():
    """Give every recorded hour the Kp of the 3-hour block it falls in, for the days NOAA's list still covers (switch
    rtk_now.kplast_on). Hours whose block isn't posted yet are left alone and filled by a later run."""
    import os
    import rtk_now
    d = rtk_now.kp_feed()
    if not d or not HIST.exists():
        return 0
    K = {x["time_tag"][:13]: float(x["Kp"]) for x in d}
    H = pd.read_csv(HIST)
    new = pd.Series([K.get(f"{a}T{int(b) // 3 * 3:02d}") for a, b in zip(H.day, H.hour)], index=H.index, dtype=float)
    fix = new.notna() & ~((H.kp - new).abs() < 0.005)
    if fix.any():
        H["kp"] = H.kp.astype(float).where(~fix, new)
        tmp = HIST.with_suffix(".tmp")
        H.to_csv(tmp, index=False)
        os.replace(tmp, HIST)
    return int(fix.sum())


def record(R, h, kp):
    """Add hour h's results (R from rtk_now) to the history, replacing that hour if it's already there."""
    day, hour = h.strftime("%Y-%m-%d"), h.hour
    good = R.good
    if "lag_noaa" in R:        # scored on the hour before (rtk_now.lag1_on): not this hour's result, leave it blank
        good = R.good.where(R.lag_noaa.isna() | (R.lag_noaa == False))   # noqa: E712 (NaN or False = not lagged)
    rows = pd.DataFrame({"hour": float(hour), "good": good, "n": good.notna().map({True: 120, False: 0}),
                         "pair": R.base + "-" + R.rover, "day": day, "lat": R.lat, "lon": R.lon,
                         "kp": kp, "bad": R.status.isin(["failing", "degraded"]) & good.notna()})
    if HIST.exists():
        old = pd.read_csv(HIST)
        same = (old.day == day) & (old.hour == float(hour))
        if rescore_on() and same.any():
            # an earlier run scored a pair this run couldn't (a dropped download): keep the scored row
            prev = old[same]
            keep = prev[prev.good.notna() & prev.pair.isin(rows.pair[rows.good.isna()])]
            if len(keep):
                rows = pd.concat([rows[~rows.pair.isin(keep.pair)], keep], ignore_index=True)
            if pd.isna(kp) and prev.kp.notna().any():
                rows["kp"] = prev.kp.dropna().iloc[0]
        old = old[~same]
        rows = pd.concat([old, rows], ignore_index=True)
    rows.to_csv(HIST, index=False)
    t = ROOT / "out" / "turb_now.csv"
    if t.exists():
        g = pd.read_csv(t)
        if len(g) and str(g.hour_utc.iloc[0]) == h.strftime("%Y-%m-%d %H:00"):
            if TURB.exists():
                o = pd.read_csv(TURB)
                g = pd.concat([o[o.hour_utc != g.hour_utc.iloc[0]], g], ignore_index=True)
            g.to_csv(TURB, index=False)


def run(R, h, kp):
    record(R, h, kp)
    try:
        import rtk_now
        if rtk_now.kplast_on():
            print("storm level mended in", mend_kp(), "rows")
    except Exception as e:                    # never costs the hour its record
        print("storm level mend failed:", type(e).__name__, e)
    H = pd.read_csv(HIST)
    y = (h - timedelta(days=1)).strftime("%Y-%m-%d")
    if h.hour < 1:                            # wait until the day is over and its last hour has posted
        return None
    out = ROOT / "out" / f"storm-{y}.html"
    kmax = H[H.day == y].kp.max()
    if out.exists() or not (kmax >= BIG_KP):      # also covers a day with no record (NaN)
        return None
    if H[H.day == y].hour.nunique() < 18:     # too many missing hours (PC off) for a fair report
        print(f"storm on {y} but only {H[H.day == y].hour.nunique()} hours recorded: no report")
        return None
    yy = (h - timedelta(days=2)).strftime("%Y-%m-%d")
    days = [yy, y] if (H[H.day == yy].kp.max() >= BIG_KP and not (ROOT / "out" / f"storm-{yy}.html").exists()) else [y]
    flags = 0x08000000 if sys.platform == "win32" else 0        # no console window
    subprocess.run([sys.executable, str(ROOT / "storm_report.py"), *days], check=True, creationflags=flags)
    subprocess.run([sys.executable, str(ROOT / "storm_index.py")], check=True, creationflags=flags)
    return days
