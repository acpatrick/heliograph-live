"""The map's "last 48 hours" replay (ROADMAP map redesign, Part 4, concept C; 2026-12-14).

Each hourly run writes out/replay.json (publish.py copies it to the site root): one frame per hour for the 48 hours
ending at the pairs' data hour h, the same hours as the page's 48 h strip:
    hours   'YYYY-MM-DDTHHZ' (oldest first; the last is this run's hour)
    kp      storm level the chance grid was made with
    p0      that hour's 'now' chance grid as logged in grid_history.csv (zlib + base64, 255 = off land), or None
    sky     GloTEC map near when that grid was made (skymap.pack_sky values), or None
    s       one letter per test site: o ok, r recovering, d spotty, b losing it, f station fault, - no data
The page fetches it only when someone opens the replay (about 250-350 KB), so the page itself stays as it is.

Sky history: with this switch on, skymap.log_grid keeps the run's sky map in grid_history.csv's 'sky' column; hours
logged before that (or by a run whose sky fetch failed) get theirs from SWPC's month of 10-minute GloTEC maps, up to
FILL hours a run, written back to the log so each hour is fetched once.

OFF-SWITCH, default off: HELIO_REPLAY=1 (cloud) or ref/replay.flag (PC). Needs HELIO_GRIDLOG (the grids) and
HELIO_SKYMAP (the page's sky and strip). my_spot.write calls build() inside its own try.
    python replay.py        (builds out/replay.json from the local logs and rtk_now.csv; prints a summary)"""
import json
import os
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

import skymap

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out" / "replay.json"
HOURS = 48
FILL = 6
CODE = {"ok": "o", "recovering": "r", "degraded": "d", "failing": "b", "station?": "f"}


def on():
    return os.environ.get("HELIO_REPLAY") == "1" or (ROOT / "ref" / "replay.flag").exists()


def rec_on():
    """Past hours take 'trouble' from the record's own bad flag (2026-12-14): a site under 80% that the page called
    'recovering' at the time isn't bad there, so recomputing from good alone counted it as spotty and the replay's
    count ran above the strip's (Sun 3 AM: 8 vs 7). OFF-SWITCH, default off: HELIO_REPLAY_REC=1 or ref/replay_rec.flag."""
    return os.environ.get("HELIO_REPLAY_REC") == "1" or (ROOT / "ref" / "replay_rec.flag").exists()


def _naive(h):
    h = pd.Timestamp(h)
    return (h.tz_localize(None) if h.tzinfo else h).floor("h")


def fill_sky(h, n=FILL):
    """Give up to n hours of the last 48 without a sky map one from SWPC's archive (newest hours first). Returns how
    many were filled. A failed fetch is marked '-' so a gap in SWPC's maps isn't retried every run."""
    if not skymap.GRIDS.exists():
        return 0
    G = pd.read_csv(skymap.GRIDS)
    if "sky" not in G:
        G["sky"] = np.nan
    G["sky"] = G.sky.astype(object)
    cut = (h - timedelta(hours=HOURS)).strftime("%Y-%m-%d %H:00")
    need = G.index[(G.hour > cut) & G.sky.isna()][::-1][:n]
    if not len(need):
        return 0
    idx = skymap.sky_index()
    done = 0
    for i in need:
        try:
            G.at[i, "sky"] = skymap.pack_sky(skymap.sky(at=pd.Timestamp(str(G.made[i]).rstrip("Z")), index=idx))
            done += 1
        except Exception as e:
            print(f"replay sky {G.hour[i]}: {type(e).__name__}: {e}")
            G.at[i, "sky"] = "-"
    G.to_csv(skymap.GRIDS, index=False)
    return done


def _status(good):
    """The live rule (rtk_now): ok at 80%+ of the 15 minutes holding a good fix, spotty at 50-80%, else losing it.
    The record keeps no 45-minutes-earlier value, so past hours have no 'recovering'."""
    return np.where(np.isnan(good), "no data", np.where(good >= 0.8, "ok", np.where(good >= 0.5, "degraded", "failing")))


def frames_sites(R, h):
    """Per hour, each test site's state: the record (rtk_now_history.csv) for past hours, R for hour h."""
    import rtk_now
    cur = R.assign(pair=R.base + "-" + R.rover)
    sites = cur[["pair", "lat", "lon"]].drop_duplicates("pair")
    past = pd.DataFrame(columns=["pair", "t", "good", "lat", "lon", "kp"])
    hist = ROOT / "rtk_now_history.csv"
    if hist.exists():
        H = pd.read_csv(hist, usecols=lambda c: c in ("hour", "good", "pair", "day", "lat", "lon", "kp", "bad"))
        H["t"] = pd.to_datetime(H.day) + pd.to_timedelta(H.hour, unit="h")
        past = H[(H.t > h - timedelta(hours=HOURS)) & (H.t < h)]
        extra = past[~past.pair.isin(sites.pair)].drop_duplicates("pair")[["pair", "lat", "lon"]]
        sites = pd.concat([sites, extra], ignore_index=True)
    sites = sites.reset_index(drop=True)
    try:   # draw the dots where the live map does (my_spot.dot_lat, switch HELIO_DOTLAT, default off)
        from my_spot import dot_lat
        sites["lat"] = [dot_lat(p, la) for p, la in zip(sites.pair, sites.lat)]
    except ImportError:
        pass
    pos = {p: i for i, p in enumerate(sites.pair)}
    out = {}
    for t, g in past.groupby("t"):
        f = g.drop_duplicates("pair").reset_index(drop=True).copy()
        f["status"] = _status(pd.to_numeric(f.good, errors="coerce").to_numpy(float))
        if rec_on() and "bad" in f:   # under 80% but not bad in the record: the page said 'recovering' then
            f.loc[f.status.isin(["degraded", "failing"]) & ~f.bad.astype(str).eq("True"), "status"] = "recovering"
        kp = pd.to_numeric(f.kp, errors="coerce").dropna()
        rtk_now.station_faults(f, float(kp.iloc[0]) if len(kp) else None)
        s = ["-"] * len(sites)
        for p, st in zip(f.pair, f.status):
            s[pos[p]] = CODE.get(st, "-")
        out[t] = "".join(s)
    s = ["-"] * len(sites)
    good = cur.good
    if "lag_noaa" in cur:                   # lagged rows are an hour old: left out, as in the record and the strip
        good = cur.good.where(cur.lag_noaa.isna() | (cur.lag_noaa == False))   # noqa: E712
    for p, st, g in zip(cur.pair, cur.status, good):
        if pd.notna(g):
            s[pos[p]] = CODE.get(st, "-")
    out[h] = "".join(s)
    return sites, out


def build(R, h):
    """Write out/replay.json for the 48 hours ending at h; returns the small stamp the page gets ({'url', 'n'})."""
    h = _naive(h)
    try:
        print("replay: sky filled for", fill_sky(h), "hours")
    except Exception as e:
        print("replay sky fill failed:", type(e).__name__, e)
    G = pd.read_csv(skymap.GRIDS) if skymap.GRIDS.exists() else pd.DataFrame(columns=["hour", "kp", "grid", "p0"])
    G = G.drop_duplicates("hour", keep="last").set_index("hour")
    sites, st = frames_sites(R, h)
    hours = [h - timedelta(hours=k) for k in range(HOURS - 1, -1, -1)]
    grid = None
    f = {"hours": [], "kp": [], "p0": [], "sky": [], "s": []}
    for t in hours:
        key = t.strftime("%Y-%m-%d %H:00")
        row = G.loc[key] if key in G.index else None
        f["hours"].append(t.strftime("%Y-%m-%dT%HZ"))
        f["kp"].append(None if row is None or pd.isna(row.kp) else round(float(row.kp), 2))
        f["p0"].append(None if row is None or not isinstance(row.p0, str) else row.p0)
        sk = skymap.unpack_sky(row.sky) if row is not None and "sky" in G and isinstance(row.sky, str) else None
        f["sky"].append(None if sk is None else [sk["t"], row.sky.split("|", 1)[1]])
        f["s"].append(st.get(t, "-" * len(sites)))
        if row is not None and grid is None and isinstance(row.grid, str):
            a, b, c, r, k = row.grid.split(",")
            grid = {"lat0": float(a), "lon0": float(b), "step": float(c), "rows": int(r), "cols": int(k)}
    lats, lons = np.arange(skymap.LAT_MIN + 1.25, skymap.LAT_MAX, 2.5), np.arange(skymap.LON_MIN + 2.5, skymap.LON_MAX, 5.0)
    doc = {"v": 1, "made": h.strftime("%Y-%m-%dT%HZ"), "grid": grid,
           "skygeo": {"lat0": float(lats[0]), "lon0": float(lons[0]), "dlat": 2.5, "dlon": 5.0, "rows": len(lats), "cols": len(lons)},
           "sites": {"name": [p.upper() for p in sites.pair], "lat": [round(float(x), 3) for x in sites.lat],
                     "lon": [round(float(x), 3) for x in sites.lon]}, **f}
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(doc, separators=(",", ":")), encoding="utf-8")
    n = sum(p is not None for p in f["p0"])
    return {"url": f"replay.json?h={h:%Y%m%d%H}", "n": n, "sky": sum(s is not None for s in f["sky"])}


if __name__ == "__main__":
    R = pd.read_csv(ROOT / "rtk_now.csv")
    h = pd.Timestamp(R.hour_utc.iloc[0])
    print(build(R, h), f"{OUT.stat().st_size / 1e3:.0f} KB")
