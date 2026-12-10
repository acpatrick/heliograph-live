"""Data for the map redesign, "sky weather plus trouble" (2026-12-10; ROADMAP "Map redesign"). Two switches,
both default off, so the live page and the cloud run don't change until they're turned on:

- HELIO_SKYMAP / ref/skymap.flag: three small blocks of page data for the new map (about 6 KB together):
    sky    NOAA GloTEC total electron content over North America, the newest 10-minute map (2.5 x 5 deg).
           Daytime thick, night thin: the base layer that moves every day, even when nothing is wrong.
    aurora NOAA OVATION aurora nowcast: for each longitude, the southern edge where the chance of aurora
           reaches 5%. Quiet days: far north in Canada. Storms: it comes down over the U.S.
    strip  the last 48 hours of the test sites: per hour, how many had trouble and how many were scored
           (the hourly record, rtk_now_history.csv, plus this run's hour, same rule as storm_auto.record).
- HELIO_GRIDLOG / ref/gridlog.flag: keep each hour's chance grids (now and 2 hours ahead) in grid_history.csv,
  30 days, for the "last 48 hours" replay. Carried in the site's data/ like the hourly record: ci_run.py
  restores it, publish.py merges it by hour. About 9 KB an hour, ~6 MB at 30 days.

my_spot.write calls these inside its own try; every fetch here has short timeouts and its own try too, so a
slow NOAA feed costs only its own block, never the page.
    python skymap.py        (fetch sky and aurora now and print a summary; writes nothing)"""
import base64
import json
import os
import re
import urllib.error
import urllib.request
import zlib
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
BASE = "https://services.swpc.noaa.gov"
UA = {"User-Agent": "Heliograph (public RTK reliability map; github.com/acpatrick/heliograph)"}
GRIDS = ROOT / "grid_history.csv"
KEEP_DAYS = 30
# the part of the globe the page draws: North America with room around the lower 48. It is also how far the map
# lets you pan and zoom out, so it runs well past the lower 48 on every side (2026-12-10: at 10-65 N, 145-50 W the
# U.S. couldn't sit beside the page's card without black showing)
LAT_MIN, LAT_MAX, LON_MIN, LON_MAX = 2.5, 72.5, -175.0, -35.0


def on():
    return os.environ.get("HELIO_SKYMAP") == "1" or (ROOT / "ref" / "skymap.flag").exists()


def gridlog_on():
    return os.environ.get("HELIO_GRIDLOG") == "1" or (ROOT / "ref" / "gridlog.flag").exists()


def _get(url, timeout=30, raw=False):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        b = r.read()
    return b if raw else json.loads(b)


def sky(timeout=30):
    """The newest GloTEC map over North America: {'t', 'lat0', 'lon0', 'dlat', 'dlon', 'rows', 'cols', 'v'} with v
    row by row from lat0 (south) and lon0 (west), TEC in TECU (one decimal), None where GloTEC has no value."""
    idx = _get(f"{BASE}/products/glotec/geojson_2d_urt.json", timeout)
    if idx:
        tries = [(x["url"], x["time_tag"]) for x in idx[-3:]]
    else:   # the index sometimes comes back empty (seen 2026-12-01); the folder listing still works
        html = _get(f"{BASE}/products/glotec/geojson_2d_urt/", timeout, raw=True).decode("utf-8", "ignore")
        tries = [(f"/products/glotec/geojson_2d_urt/{name}", pd.Timestamp(stamp).isoformat())
                 for name, stamp in sorted(set(re.findall(r'href="(glotec_icao_(\d{8}T\d{6})Z\.geojson)"', html)))[-3:]]
    # the index can list the newest map a little before its file is there (404, 2026-12-10): fall back to older ones
    for k, (url, t) in enumerate(reversed(tries)):
        try:
            g = _get(BASE + url, timeout)
            break
        except urllib.error.HTTPError:
            if k == len(tries) - 1:
                raise
    lats = np.arange(LAT_MIN + 1.25, LAT_MAX, 2.5)      # GloTEC cell centers: ..., 11.25, 13.75, ...
    lons = np.arange(LON_MIN + 2.5, LON_MAX, 5.0)       # ..., -142.5, -137.5, ...
    v = np.full((len(lats), len(lons)), np.nan)
    for f in g["features"]:
        lo, la = f["geometry"]["coordinates"][:2]
        i, j = int(round((la - lats[0]) / 2.5)), int(round((lo - lons[0]) / 5.0))
        if 0 <= i < len(lats) and 0 <= j < len(lons) and abs(lats[i] - la) < .1 and abs(lons[j] - lo) < .1:
            x = f["properties"].get("tec")
            if x is not None:
                v[i, j] = x
    if np.isnan(v).mean() > .5:
        raise RuntimeError("GloTEC map mostly empty over North America")
    return {"t": pd.Timestamp(t).strftime("%Y-%m-%dT%H:%MZ"), "lat0": float(lats[0]), "lon0": float(lons[0]), "dlat": 2.5, "dlon": 5.0,
            "rows": len(lats), "cols": len(lons), "v": [None if np.isnan(x) else round(float(x), 1) for x in v.ravel()]}


def aurora(timeout=60):
    """OVATION's southern aurora edge (5% chance) for each longitude across the map (LON_MIN to LON_MAX): {'t', 'edge': [[lon, lat]]};
    lat None where the chance never reaches 5% between 24 and 72 N. Same reading as sky_extra.ovation's log."""
    g = _get(f"{BASE}/json/ovation_aurora_latest.json", timeout)
    col = {}
    for lon, lat, a in g["coordinates"]:
        lon = lon - 360 if lon > 180 else lon
        if LON_MIN <= lon <= LON_MAX and 24 <= lat <= 72:
            col.setdefault(lon, []).append((lat, a))
    edge = [[int(lon), next((la for la, a in sorted(col[lon]) if a >= 5), None)] for lon in sorted(col)]
    return {"t": pd.Timestamp(g["Observation Time"]).strftime("%Y-%m-%dT%H:%MZ"), "edge": edge}


def strip(R, h, hours=48):
    """Per hour over the 48 hours ending at h (the pairs' data hour): [hour 'YYYY-MM-DDTHHZ', bad, scored].
    bad and scored follow storm_auto.record: failing or degraded, among pairs with a score; this run's hour comes
    from R (the record only gets it after the page is written). Hours missing from the record: [t, None, 0]."""
    h = pd.Timestamp(h).tz_localize(None) if pd.Timestamp(h).tzinfo else pd.Timestamp(h)
    h = h.floor("h")
    rows = []
    hist = ROOT / "rtk_now_history.csv"
    if hist.exists():
        H = pd.read_csv(hist, usecols=["hour", "good", "day", "bad"])
        H["t"] = pd.to_datetime(H.day) + pd.to_timedelta(H.hour, unit="h")
        H = H[(H.t > h - timedelta(hours=hours)) & (H.t < h)]
        H["bad"] = H.bad.astype(str).eq("True")
        for t, g in H.groupby("t"):
            rows.append((t, int((g.bad & g.good.notna()).sum()), int(g.good.notna().sum())))
    good = R.good
    if "lag_noaa" in R:                     # lagged rows (rtk_now.lag1_on) are left out, as in the record
        good = R.good.where(R.lag_noaa.isna() | (R.lag_noaa == False))   # noqa: E712
    rows.append((h, int((R.status.isin(["failing", "degraded"]) & good.notna()).sum()), int(good.notna().sum())))
    have = {t: (b, n) for t, b, n in rows}
    out = []
    for k in range(hours - 1, -1, -1):
        t = h - timedelta(hours=k)
        b, n = have.get(t, (None, 0))
        out.append([t.strftime("%Y-%m-%dT%HZ"), b if n else None, n])
    return out


def page_data(R, h):
    """The three blocks for the page, each left out on its own if it fails."""
    out = {}
    for name, fn in (("sky", sky), ("aurora", aurora), ("strip", lambda: strip(R, h))):
        try:
            out[name] = fn()
        except Exception as e:
            print(f"sky map {name} failed: {type(e).__name__}: {e}")
    return out


def _pack(a):
    return base64.b64encode(zlib.compress(np.ascontiguousarray(a, "u1").tobytes(), 9)).decode()


def unpack(s, rows, cols):
    """One stored grid back to a (rows, cols) uint8 array (255 = off land)."""
    return np.frombuffer(zlib.decompress(base64.b64decode(s)), "u1").reshape(rows, cols)


def log_grid(c, h):
    """Keep this hour's chance grids (rtk_live.chances result c) in grid_history.csv under the pairs' data hour h.
    A later run in the same hour replaces it (later runs have more pairs scored). Returns the hours kept."""
    h = pd.Timestamp(h).tz_localize(None) if pd.Timestamp(h).tzinfo else pd.Timestamp(h)
    g = c["grid"]
    row = {"hour": h.strftime("%Y-%m-%d %H:00"), "made": pd.Timestamp(c["D"]).strftime("%Y-%m-%dT%H:%MZ"),
           "kp": c.get("kp"), "grid": f'{g["lat0"]},{g["lon0"]},{g["step"]},{g["rows"]},{g["cols"]}',
           "p0": _pack(c["p0"]), "p2": _pack(c["p2"])}
    old = pd.read_csv(GRIDS) if GRIDS.exists() else pd.DataFrame(columns=list(row))
    old = old[old.hour != row["hour"]]
    new = pd.concat([old, pd.DataFrame([row])], ignore_index=True)
    cut = (h - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d %H:00")
    new = new[new.hour >= cut].sort_values("hour")
    new.to_csv(GRIDS, index=False)
    return len(new)


if __name__ == "__main__":
    s = sky()
    v = [x for x in s["v"] if x is not None]
    print("sky", s["t"], f'{s["rows"]}x{s["cols"]}', "TEC", min(v), "to", max(v), f'({len(json.dumps(s))} bytes)')
    a = aurora()
    us = [la for lo, la in a["edge"] if -125 <= lo <= -65 and la is not None]
    print("aurora", a["t"], "edge over the lower 48's longitudes:", min(us), "to", max(us), f'({len(json.dumps(a))} bytes)')
