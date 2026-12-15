"""Fresh sky turbulence from the National Park Service GNSS stations (2026-12-14).

NPS posts each station's hourly 1-second RINEX 3 file ~6 min after the hour (NOAA's hourly files, which the live
turbulence layer reads, come ~1 h late). fresh_test.py measured what an hour fresher is worth: with only NOAA
stand-ins for the NPS sites, storm-hour Brier away from test sites at 'now' 0.1381 -> 0.1338 (better in 100% of
2,000 day resamples), passing the rule fixed before the result.

The model can't train on NPS history (1-second files only: ~500 GB for the storm days), so it trains on the NOAA
archive at each NPS site's stand-in (the nearest archive station within 40 km, ref/nps_standins.csv) and reads the
NPS sites that have a stand-in live: the same places in training and live. ROTI is computed exactly as for NOAA
(batch.roti on GPS L1/L2 phase at 30 s): the 1-second files are thinned to 30-second epochs first.

    standins()        -> ref/nps_standins.csv (nps, lat, lon, standin, km)
    station_hour(st, h)  -> (o05, o1, p90) or None for hour starting h (naive UTC)
    live(h)           -> DataFrame station, lat, lon, o05, o1, p90 for the NPS sites with a stand-in
OFF-SWITCH, default off: HELIO_NPS=1 (cloud) or ref/nps.flag (PC); rtk_live.chances uses it only with the switch on
and ref/rtk_model_nps.joblib present.
    python nps.py [YYYY-MM-DDTHH]     (reads one hour live and prints a summary)"""
import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
URL = "https://gnss.nps.gov/doi-gnss/Rinex"
UA = {"User-Agent": "Heliograph (public RTK reliability map; github.com/acpatrick/heliograph)"}
STANDINS = ROOT / "ref" / "nps_standins.csv"
MAX_KM = 40
L1 = ("L1C",)
L2 = ("L2W", "L2X", "L2L", "L2P")


def on():
    return os.environ.get("HELIO_NPS") == "1" or (ROOT / "ref" / "nps.flag").exists()


def standins():
    """Each lower-48 NPS site's stand-in in the training archive: the nearest station with turbulence in out2/out3
    (any NOAA station there, hourly or not: only its place matters) within MAX_KM."""
    n = pd.read_csv(ROOT / "ref" / "stations_nps.csv")
    n = n[(n.lat > 24.5) & (n.lat < 49.5) & (n.lon > -125) & (n.lon < -66.5)].reset_index(drop=True)
    st = pd.concat([pd.read_csv(ROOT / "ref" / "stations.csv"), pd.read_csv(ROOT / "ref" / "stations_dense.csv")])
    st.columns = [c.strip().lower() for c in st.columns]
    latc = next(c for c in st.columns if c.startswith("lat"))
    lonc = next(c for c in st.columns if c.startswith("lon"))
    st = st.rename(columns={st.columns[0]: "station", latc: "lat", lonc: "lon"})[["station", "lat", "lon"]].drop_duplicates("station")
    have = set()
    for d in ("out2", "out3"):
        f = sorted((ROOT / d).glob("*.csv"))
        if f:
            have |= set(pd.read_csv(f[-1], usecols=["station"]).station)
    st = st[st.station.isin(have)].reset_index(drop=True)
    d = np.hypot((n.lat.values[:, None] - st.lat.values) * 111,
                 (n.lon.values[:, None] - st.lon.values) * 111 * np.cos(np.radians(n.lat.values[:, None])))
    j = d.argmin(1)
    S = pd.DataFrame({"nps": n.station, "lat": n.lat, "lon": n.lon, "standin": st.station.values[j], "km": d.min(1).round(1)})
    S = S[S.km <= MAX_KM].drop_duplicates("standin")     # one NPS site per stand-in
    S.to_csv(STANDINS, index=False)
    return S


def _url(st, h):
    j = h.timetuple().tm_yday
    s = st.upper()
    return f"{URL}/{h.year}/{j:03d}/{s}/{s}00USA_S_{h.year}{j:03d}{h.hour:02d}00_01H_01S_MO.crx"


def parse3(text, step=30):
    """RINEX 3 text -> (epoch seconds, TEC-like (t, 33) array) like batch.parse: GPS only, L1C and one L2 phase per
    satellite (the code with the most values this hour), keeping only epochs on `step`-second marks."""
    from batch import C, F1, F2, K
    head, _, body = text.partition("END OF HEADER")
    types, cur = {}, None
    for ln in head.splitlines():
        if ln[60:].strip() == "SYS / # / OBS TYPES":
            if ln[0] != " ":
                cur = ln[0]
                types[cur] = []
            types[cur] += ln[7:60].split()
    g = types.get("G", [])
    i1 = next((g.index(c) for c in L1 if c in g), None)
    i2s = [(c, g.index(c)) for c in L2 if c in g]
    if i1 is None or not i2s:
        return None
    times, sv, a1, a2 = [], [], [], {c: [] for c, _ in i2s}
    for chunk in body.split("\n>")[1:]:
        nl = chunk.find("\n")
        hd = chunk[:nl]
        try:
            ss = float(hd[18:29])
            if abs(ss - round(ss)) > 0.01 or round(ss) % step:
                continue
            if hd[29:32].strip() not in ("0", "1"):
                continue
            t = int((datetime(int(hd[1:5]), int(hd[6:8]), int(hd[9:11]), int(hd[12:14]), int(hd[15:17]))
                     - datetime(1970, 1, 1)).total_seconds()) + int(round(ss))
        except ValueError:
            continue
        for ln in chunk[nl + 1:].split("\n"):
            if not ln.startswith("G"):
                continue
            def val(i):
                x = ln[3 + 16 * i: 3 + 16 * i + 14].strip()
                return float(x) if x else np.nan
            times.append(t)
            sv.append(int(ln[1:3]))
            a1.append(val(i1))
            for c, i in i2s:
                a2[c].append(val(i))
    if not times:
        return None
    t, s, p1 = np.array(times, "int64"), np.array(sv), np.array(a1)
    p2 = np.full(len(t), np.nan)
    for prn in np.unique(s):
        k = s == prn
        best = max(a2, key=lambda c: np.isfinite(np.array(a2[c])[k]).sum())
        p2[k] = np.array(a2[best])[k]
    ok = np.isfinite(p1) & np.isfinite(p2) & (s > 0) & (s < 33)
    if not ok.any():
        return None
    ut = np.unique(t[ok])
    T = np.full((len(ut), 33), np.nan)
    T[np.searchsorted(ut, t[ok]), s[ok]] = (p1[ok] * C / F1 - p2[ok] * C / F2) / K
    return ut, T


def summarize(t, r):
    """(o05, o1, p90) from ROTI the same way as turb_live.station_hour."""
    b = (t % 86400) // 900
    o05, o1, p90 = [], [], []
    for k in np.unique(b):
        v = r[b == k]
        ok = np.isfinite(v).any(0)
        if ok.sum() < 3:
            continue
        with np.errstate(all="ignore"):
            ps = np.nanmax(v[:, ok], axis=0)
        o05.append((ps > 0.5).mean())
        o1.append((ps > 1).mean())
        p90.append(np.percentile(ps, 90))
    if not o05:
        return None
    return float(np.mean(o05)), float(np.mean(o1)), float(np.mean(p90))


def station_hour(st, h, timeout=120):
    import hatanaka
    from batch import roti
    try:
        b = urllib.request.urlopen(urllib.request.Request(_url(st, h), headers=UA), timeout=timeout).read()
        res = parse3(hatanaka.decompress(b).decode("ascii", "ignore"))
        if res is None:
            return None
        return summarize(*roti(*res))
    except Exception:
        return None


def live(h, threads=12):
    """NPS readings for the hour starting h (naive UTC) at the sites with a stand-in; reuses out/nps_now.csv if it
    already holds that hour (the cloud runs three times an hour)."""
    f = ROOT / "out" / "nps_now.csv"
    key = h.strftime("%Y-%m-%d %H:00")
    if f.exists():
        old = pd.read_csv(f)
        if len(old) and str(old.hour_utc.iloc[0]) == key:
            return old
    S = pd.read_csv(STANDINS)
    with ThreadPoolExecutor(threads) as ex:
        res = list(ex.map(lambda s: station_hour(s, h, timeout=40), S.nps))   # a stuck NPS server can't hold up the run
    G = S.rename(columns={"nps": "station"})[["station", "lat", "lon", "standin"]].assign(
        o05=[r[0] if r else np.nan for r in res], o1=[r[1] if r else np.nan for r in res],
        p90=[r[2] if r else np.nan for r in res]).dropna()
    G["hour_utc"] = key
    if len(G) >= 0.8 * len(S):          # a half-posted hour isn't kept: the next run tries it again
        f.parent.mkdir(exist_ok=True)
        G.round(3).to_csv(f, index=False)
    return G


def fresh_hour(D):
    """The newest NPS hour a run at decision time D (naive UTC) can read: the hour that ended at floor(D), once 10
    minutes past it (files post ~6 min after the hour), else the one before. Training reads the hour starting D-1 h
    for an on-the-hour D, the same thing."""
    D = pd.Timestamp(D)
    f = D.floor("h")
    return (f - timedelta(hours=1) if D - f >= timedelta(minutes=10) else f - timedelta(hours=2)).to_pydatetime()


if __name__ == "__main__":
    import sys
    import time
    if not STANDINS.exists() or "--standins" in sys.argv:
        S = standins()
        print(f"{len(S)} NPS sites with a stand-in within {MAX_KM} km (median {S.km.median():.0f} km)")
    arg = next((a for a in sys.argv[1:] if not a.startswith("--")), None)
    h = datetime.fromisoformat(arg) if arg else fresh_hour(datetime.now(timezone.utc).replace(tzinfo=None))
    t0 = time.time()
    G = live(h)
    print(f"hour {h:%Y-%m-%d %H}:00 UTC: {len(G)} NPS sites in {time.time() - t0:.0f} s; "
          f"disturbed (o05 >= 0.25) {(G.o05 >= 0.25).mean():.0%}; p90 median {G.p90.median():.2f}")
