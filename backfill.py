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


# Empty-hour guard (2026-12-15). When no sky-turbulence station answers for a backfilled hour, G is empty and
# G.hour_utc.iloc[0] raised IndexError: the hour's pairs were already in the record but the fill was logged as
# failed. With the switch on, such an hour keeps its pairs and skips the turbulence row. OFF-SWITCH, default off:
# HELIO_FILLGUARD=1 (cloud) or ref/fillguard.flag (PC).
def guard_on():
    import os
    return os.environ.get("HELIO_FILLGUARD") == "1" or (ROOT / "ref" / "fillguard.flag").exists()


def fill(h):
    """Score hour h (naive UTC) and add it to both records."""
    import rtk_now
    import storm_auto
    import turb_live
    h = h.to_pydatetime().replace(tzinfo=timezone.utc) if hasattr(h, "to_pydatetime") else h
    hours = [h - timedelta(hours=k) for k in (2, 1, 0)]
    P = all_pairs() if storm_auto.rescore_on() else pd.read_csv(rtk_now.PAIRS)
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
    if G.empty and guard_on():   # no station answered: keep the pairs just recorded, leave the sky record alone
        print(f"backfill {h:%Y-%m-%d %H}:00: no sky-turbulence stations, turbulence not recorded")
        return int(R.status.isin(LIVE).sum()), len(R)
    if storm_auto.TURB.exists():
        o = pd.read_csv(storm_auto.TURB)
        G = pd.concat([o[o.hour_utc != G.hour_utc.iloc[0]], G.round(3)], ignore_index=True)
    G.to_csv(storm_auto.TURB, index=False)
    return int(R.status.isin(["ok", "recovering", "degraded", "failing"]).sum()), len(R)


def all_pairs():
    """The live pair list: NOAA pairs plus the EarthScope ones (when EarthScope is on). This process imports
    rtk_now fresh (the live run ran it as __main__), so es_pairs() also sets up its EarthScope lookups here."""
    import rtk_now
    return pd.concat([pd.read_csv(rtk_now.PAIRS), rtk_now.es_pairs()], ignore_index=True)


LIVE = ["ok", "recovering", "degraded", "failing"]

# Ages (hours behind the newest posted hour) at which a blank pair is tried again (2026-12-06). The 3-6 h window
# gave up too early: some stations post in batches ~5 h late (mimk, msky, mima and other Michigan ones) and a hole
# in a station's hourly files only comes back with NOAA's daily file after midnight UTC. Cloud logs 12-05/06 said
# "0/N blanks filled" every hour, while the same pairs scored fine ~10 h later. Each 15-minute run takes one age by
# its quarter-hour (:00 -> 4 h, :15 -> 8 h, :30 -> 14 h, :45 -> 30 h), so a run's cost stays about one hour of
# rescoring and every hour gets four tries over a day and a bit. Always on since 2026-12-12 (was HELIO_RESCORE_AGES
# / ref/use_rescore_ages.flag; off kept the 3-6 h window).
AGES = (4, 8, 14, 30)


def ages_on():
    return True


def blank_hours(lo=3, hi=6, age=None):
    """Hours lo to hi hours older than the newest posted hour that still have blank pairs: {hour: [pair, ...]},
    oldest first (or, with age, just the hour that many hours older). Late stations have posted by then; the
    newest hours are still re-run by the live job itself. The window keeps a pair whose station is down from
    being retried for days."""
    import rtk_now
    import storm_auto
    if not storm_auto.HIST.exists():
        return {}
    last = pd.Timestamp(rtk_now.latest_hour().replace(tzinfo=None))
    H = pd.read_csv(storm_auto.HIST)
    t = pd.to_datetime(H.day) + pd.to_timedelta(H.hour, "h")
    if age is not None:
        sel = t == last - pd.Timedelta(hours=age)
    else:
        sel = (t <= last - pd.Timedelta(hours=lo)) & (t > last - pd.Timedelta(hours=hi))
    b = H.assign(t=t)[(H.n == 0) & sel]        # assign before filtering: on an empty frame assign adds every row
    return {k: list(g.pair) for k, g in sorted(b.groupby("t"))}


def rescore(h, pairs):
    """Score only the blank pairs of hour h and fill them in. Never replaces a scored pair-hour, never touches
    the turbulence record. Returns how many were filled and why the others were not."""
    import os
    import rtk_now
    import storm_auto
    P = all_pairs()
    P = P[(P.base + "-" + P.rover).isin(pairs)]
    if P.empty:
        return 0, "not in the pair list"
    hd = h.to_pydatetime().replace(tzinfo=timezone.utc)
    hours = [hd - timedelta(hours=k) for k in (2, 1, 0)]
    (rtk_now.WORK / "rtk.conf").write_text(rtk_now.live_conf())
    navs = rtk_now.nav_files(hd)
    with ThreadPoolExecutor(8) as ex:          # _one, not one: score this exact hour, no EarthScope hour-lag fallback
        R = pd.DataFrame(list(ex.map(lambda r: rtk_now._one(r, hours, navs), P.itertuples())))
    why = "; ".join(f"{r.base}-{r.rover} {r.status}" + (f" ({r.err})" if isinstance(getattr(r, "err", None), str) else "")
                    for r in R.itertuples() if r.status not in LIVE)      # logged, so a cloud 0/N can be read
    if "good" not in R:                        # every pair came back "no data": no good column (was AttributeError)
        return 0, why
    R = R[R.status.isin(LIVE) & R.good.notna()]
    H = pd.read_csv(storm_auto.HIST)            # read again just before writing
    hr = (H.day == hd.strftime("%Y-%m-%d")) & (H.hour == float(hd.hour))
    filled = 0
    for r in R.itertuples():
        m = hr & (H.pair == f"{r.base}-{r.rover}") & H.good.isna()
        if m.any():
            H.loc[m, ["good", "n", "bad"]] = [r.good, 120, r.status in ("failing", "degraded")]
            filled += int(m.sum())
    if hr.any() and H.loc[hr, "kp"].isna().all():
        k = rtk_now.kp_at(hd)
        if k:
            H.loc[hr, "kp"] = k[0]
    tmp = storm_auto.HIST.with_suffix(".tmp")
    H.to_csv(tmp, index=False)
    os.replace(tmp, storm_auto.HIST)            # all or nothing: a crash mid-write never leaves half a record
    return filled, why


def run(days=3, max_hours=2):
    import storm_auto
    gaps = missing_hours(days)
    done = []
    for t in gaps[:max_hours]:                 # oldest first, so a day's record fills in order
        try:
            scored, n = fill(t)
            done.append(f"{t:%Y-%m-%d %H}:00 ({scored}/{n} pairs)")
        except Exception as e:
            done.append(f"{t:%Y-%m-%d %H}:00 failed: {type(e).__name__}: {e}")
    out = {"missing": len(gaps), "filled": done}
    if storm_auto.rescore_on():                # mend blank pairs too (off-switch: storm_auto.rescore_on)
        res = []
        try:
            if ages_on():
                todo = list(blank_hours(age=AGES[datetime.now(timezone.utc).minute // 15]).items())
            else:
                todo = list(blank_hours().items())[:max_hours]
            for t, pairs in todo:
                try:
                    k, why = rescore(t, pairs)
                    res.append(f"{t:%Y-%m-%d %H}:00 {k}/{len(pairs)} blanks filled" + (f" [{why}]" if why else ""))
                except Exception as e:
                    res.append(f"{t:%Y-%m-%d %H}:00 failed: {type(e).__name__}: {e}")
        except Exception as e:
            res.append(f"failed: {type(e).__name__}: {e}")
        out["rescored"] = res
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    print(run(int(a[0]) if a else 3, int(a[1]) if len(a) > 1 else 6))
