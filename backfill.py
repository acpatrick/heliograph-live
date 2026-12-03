"""Fill missing hours in the hourly record (2026-12-01). The record (rtk_now_history.csv, turb_history.csv) is
what storm reports are built from, and an hour is lost whenever a run is missed (the PC asleep, a failed cloud
run). NOAA keeps every hourly file, so a missed hour can be scored later exactly as it would have been live:
the same pairs, the same RTK solve, the same sky-turbulence stations. Called at the end of each hourly run,
a couple of hours at a time, so the record mends itself without slowing a run down.

    python backfill.py [DAYS] [MAX_HOURS]     (by hand; defaults 3 days back, 6 hours)"""
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def missing_hours(days=3):
    import rtk_now
    import storm_auto
    last = rtk_now.latest_hour().replace(tzinfo=None) - timedelta(hours=1)     # the live run covers the newest
    first = last - timedelta(days=days)
    have = set()
    if storm_auto.HIST.exists():
        H = pd.read_csv(storm_auto.HIST)
        have = set(pd.to_datetime(H.day) + pd.to_timedelta(H.hour, "h"))
        first = max(first, min(have)) if have else first      # don't reach back before the record began
    return [t for t in pd.date_range(first, last, freq="h") if t not in have]


def fill(h):
    """Score hour h (naive UTC) and add it to both records."""
    import rtk_now
    import storm_auto
    import turb_live
    h = h.to_pydatetime().replace(tzinfo=timezone.utc) if hasattr(h, "to_pydatetime") else h
    hours = [h - timedelta(hours=k) for k in (2, 1, 0)]
    P = pd.read_csv(rtk_now.PAIRS)
    (rtk_now.WORK / "rtk.conf").write_text(rtk_now.live_conf())
    navs = rtk_now.nav_files(h)
    with ThreadPoolExecutor(8) as ex:
        R = pd.DataFrame(list(ex.map(rtk_now.one, [(r, hours, navs) for r in P.itertuples()])))
    k = rtk_now.kp_at(h)
    storm_auto.record(R, h, k[0] if k else None)
    # sky turbulence for the same hour, appended the way the live run does (without touching out/turb_now.csv)
    st = pd.concat([turb_live.stations().assign(src="noaa"), turb_live.es_stations().assign(src="es")], ignore_index=True)
    with ThreadPoolExecutor(24) as ex:
        res = list(ex.map(lambda a: turb_live.station_hour(a[0], h, a[1]), zip(st.station, st.src)))
    G = turb_live.clean(st.assign(o05=[r[0] if r else np.nan for r in res], o1=[r[1] if r else np.nan for r in res],
                                  p90=[r[2] if r else np.nan for r in res]).dropna())
    G["hour_utc"] = h.strftime("%Y-%m-%d %H:00")
    if storm_auto.TURB.exists():
        o = pd.read_csv(storm_auto.TURB)
        G = pd.concat([o[o.hour_utc != G.hour_utc.iloc[0]], G.round(3)], ignore_index=True)
    G.to_csv(storm_auto.TURB, index=False)
    return int(R.status.isin(["ok", "recovering", "degraded", "failing"]).sum()), len(R)


def run(days=3, max_hours=2):
    gaps = missing_hours(days)
    done = []
    for t in gaps[:max_hours]:                 # oldest first, so a day's record fills in order
        try:
            scored, n = fill(t)
            done.append(f"{t:%Y-%m-%d %H}:00 ({scored}/{n} pairs)")
        except Exception as e:
            done.append(f"{t:%Y-%m-%d %H}:00 failed: {type(e).__name__}: {e}")
    return {"missing": len(gaps), "filled": done}


if __name__ == "__main__":
    a = sys.argv[1:]
    print(run(int(a[0]) if a else 3, int(a[1]) if len(a) > 1 else 6))
