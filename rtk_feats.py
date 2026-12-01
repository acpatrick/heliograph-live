"""Features shared by the RTK model's training (rtk_science.py, rtk_model.py) and the live page
(rtk_live.py), so both compute them the same way: solar wind summaries and magnetic latitude."""
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent


# --- solar wind ------------------------------------------------------------------------------------
def omni():
    cols = {0: "yr", 1: "doy", 2: "hr", 3: "mn", 13: "B", 17: "by", 18: "bz", 21: "v", 25: "n"}
    parts = []
    for y in (2023, 2024, 2025, 2026):
        x = np.loadtxt(ROOT / "ref" / "omni" / f"omni_5min{y}.asc", usecols=list(cols))
        parts.append(pd.DataFrame(x, columns=list(cols.values())))
    o = pd.concat(parts)
    for c, bad in (("B", 999), ("by", 999), ("bz", 999), ("v", 9999), ("n", 999)):
        o.loc[o[c].abs() >= bad, c] = np.nan
    o["t"] = pd.to_datetime(o.yr.astype(int).astype(str), format="%Y") + pd.to_timedelta(o.doy - 1, "D") \
        + pd.to_timedelta(o.hr, "h") + pd.to_timedelta(o.mn, "min")
    o = o.set_index("t")[["B", "by", "bz", "v", "n"]]
    bt = np.hypot(o.by, o.bz)
    theta = np.arctan2(o.by, o.bz)
    o["coup"] = o.v ** (4 / 3) * bt ** (2 / 3) * np.abs(np.sin(theta / 2)) ** (8 / 3)   # Newell et al. 2007
    return o


def sw_features(o, times):
    """Solar wind summaries over the hour (and 3 hours) before each decision time."""
    r1 = o.rolling("60min").mean()
    r3 = o.rolling("180min").mean()
    bzmin = o.bz.rolling("60min").min()
    f = pd.DataFrame(index=times)
    pick = lambda s: s.reindex(times, method="ffill", tolerance=pd.Timedelta("15min")).values
    f["bz_min1h"] = pick(bzmin)
    f["bz_1h"] = pick(r1.bz)
    f["v_1h"] = pick(r1.v)
    f["n_1h"] = pick(r1.n)
    f["coup_1h"] = pick(r1.coup)
    f["coup_3h"] = pick(r3.coup)
    # Newell 2008 Kp from solar wind: 0.05 + 2.244e-4 dPhi/dt + 2.844e-6 n^0.5 v^2 (3-hour means)
    f["kp_sw"] = 0.05 + 2.244e-4 * f.coup_3h + 2.844e-6 * np.sqrt(pick(r3.n)) * pick(r3.v) ** 2
    return f


def mlat(lat, lon, plat=80.8, plon=-72.8):
    a, b, pa, pb = map(np.radians, (lat, lon, plat, plon))
    return np.degrees(np.arcsin(np.sin(a) * np.sin(pa) + np.cos(a) * np.cos(pa) * np.cos(b - pb)))


TURB = ["r_o05", "r_o1", "r_p90", "r_km", "r_wp90", "r_max05", "r_n", "r_nat"]


def turb_features(lat, lon, G, nat=None):
    """Sky turbulence (ROTI) features for places (lat, lon arrays) from one hour of station results G
    (columns lat, lon, o05, o1, p90: share of 15-min bins over 0.5 / 1 TECU/min, and mean p90).
    As tested in rtk_roti_test.py: the nearest station's values and distance, the distance-weighted
    p90 and the worst share within 300 km, how many stations are within 300 km, and the national share
    of disturbed stations (o05 >= 0.25). Returns a DataFrame with TURB columns (NaN without stations)."""
    lat, lon = np.asarray(lat, float), np.asarray(lon, float)
    out = pd.DataFrame(np.nan, index=range(len(lat)), columns=TURB)
    if G is None or len(G) == 0 or len(lat) == 0:
        return out
    gl, go = G.lat.values, G.lon.values
    dk = np.hypot((lat[:, None] - gl) * 111, (lon[:, None] - go) * 111 * np.cos(np.radians(lat[:, None])))
    j = dk.argmin(1)
    r = np.arange(len(lat))
    out["r_o05"], out["r_o1"], out["r_p90"], out["r_km"] = G.o05.values[j], G.o1.values[j], G.p90.values[j], dk[r, j]
    w = dk <= 300
    out["r_n"] = w.sum(1)
    ww = np.where(w, 1 / np.maximum(dk, 20), 0)
    s = ww.sum(1)
    with np.errstate(invalid="ignore", divide="ignore"):
        out["r_wp90"] = np.where(s > 0, (ww * G.p90.values).sum(1) / s, np.nan)
    out["r_max05"] = np.where(w.any(1), np.where(w, G.o05.values, -1).max(1), np.nan)
    out["r_nat"] = float((G.o05 >= 0.25).mean()) if nat is None else nat
    return out


# --- NOAA GloTEC (2026-12-01) ----------------------------------------------------------------------------
# Global map of the upper atmosphere (total electron content) every 10 minutes, with an 'anomaly' from normal.
# Tested in rtk_roti_test.py --glotec on 28 storm days (held out by day and place): storm-hour Brier 2 hours
# ahead 0.117 -> 0.109, better in all 2,000 day resamples. Grid 2.5 deg lat x 5 deg lon (72 x 72).
GLO = ["g_anom", "g_tec", "g_danom", "g_maxabs"]
GLO_LAT = np.arange(-88.75, 90, 2.5)
GLO_LON = np.arange(-177.5, 180, 5.0)


def glotec_archive():
    """{'time': DatetimeIndex, 'anom': (T,72,72), 'tec': (T,72,72)} from the daily NetCDF files in ref/glotec_nc
    (services.swpc.noaa.gov/products/glotec/netcdf_2d_urt/, from 2025-05-12), or None."""
    files = sorted((ROOT / "ref" / "glotec_nc").glob("GloTEC_TEC_*.nc"))
    if not files:
        return None
    import xarray as xr
    parts = [xr.open_dataset(f)[["TEC", "anomaly"]].load() for f in files]
    G = xr.concat(parts, dim="time").sortby("time")
    G = G.sel(latitude=GLO_LAT, longitude=GLO_LON, method="nearest")
    return {"time": pd.DatetimeIndex(G.time.values), "anom": G.anomaly.values, "tec": G.TEC.values}


def glotec_live(D, timeout=60):
    """The same dict from SWPC's live GeoJSON maps: the latest map that was out by decision time D and the one
    about an hour earlier (enough for every feature). None if SWPC can't be reached."""
    import json
    import urllib.request
    base = "https://services.swpc.noaa.gov"
    try:
        idx = json.loads(urllib.request.urlopen(f"{base}/products/glotec/geojson_2d_urt.json", timeout=timeout).read())
        if not idx:          # the index sometimes comes back empty (seen 2026-12-01); the folder listing still works
            import re
            html = urllib.request.urlopen(f"{base}/products/glotec/geojson_2d_urt/", timeout=timeout).read().decode("utf-8", "ignore")
            names = sorted(set(re.findall(r'href="(glotec_icao_(\d{8}T\d{6})Z\.geojson)"', html)))
            idx = [{"url": f"/products/glotec/geojson_2d_urt/{f}", "time_tag": pd.Timestamp(s).isoformat()} for f, s in names]
        tt = pd.DatetimeIndex([pd.Timestamp(e["time_tag"]).tz_localize(None) for e in idx]).as_unit("ns")
        D = (pd.Timestamp(D).tz_localize(None) if pd.Timestamp(D).tzinfo else pd.Timestamp(D)).as_unit("ns")
        pick = sorted({int(np.searchsorted(tt, D - pd.Timedelta(minutes=10), side="right") - 1),
                       int(np.searchsorted(tt, D - pd.Timedelta(minutes=70), side="right") - 1)})
        times, A, E = [], [], []
        for k in pick:
            if k < 0:
                continue
            g = None
            for kk in range(k, max(k - 4, -1), -1):   # the index can list a map that isn't on the server (404, seen
                try:                                  # 2026-12-01): step back to the one before, up to 30 min
                    g = json.loads(urllib.request.urlopen(base + idx[kk]["url"], timeout=timeout).read())
                    k = kk
                    break
                except Exception:
                    continue
            if g is None:
                continue
            a = np.full((72, 72), np.nan); e = np.full((72, 72), np.nan)
            for f in g["features"]:
                lo, la = f["geometry"]["coordinates"][:2]
                i, j = int(round((la - GLO_LAT[0]) / 2.5)), int(round((lo - GLO_LON[0]) / 5.0))
                if 0 <= i < 72 and 0 <= j < 72:
                    a[i, j] = f["properties"].get("anomaly", np.nan); e[i, j] = f["properties"].get("tec", np.nan)
            times.append(tt[k]); A.append(a); E.append(e)
        if not times:
            return None
        return {"time": pd.DatetimeIndex(times), "anom": np.array(A), "tec": np.array(E)}
    except Exception as ex:
        print("GloTEC live failed:", ex)
        return None


def glotec_features(lat, lon, D, G):
    """GloTEC features for places at decision times D (one per row, naive UTC): the anomaly and TEC of the latest
    map out by then (maps post ~10 min late), the anomaly's change over the hour before, and the largest |anomaly|
    within +-5 deg lat / +-5 deg lon. NaN where no map is within the hour (e.g. before the archive starts)."""
    lat, lon = np.asarray(lat, float), np.asarray(lon, float)
    out = pd.DataFrame(np.nan, index=range(len(lat)), columns=GLO)
    if G is None or len(lat) == 0:
        return out
    D = pd.DatetimeIndex(D)
    if D.tz is not None:
        D = D.tz_localize(None)
    D = D.as_unit("ns")                 # same unit on both sides (searchsorted refuses mixed units)
    gt = pd.DatetimeIndex(G["time"]).as_unit("ns")
    li = np.clip(np.round((lat - GLO_LAT[0]) / 2.5).astype(int), 0, 71)
    lj = np.clip(np.round((lon - GLO_LON[0]) / 5.0).astype(int), 0, 71)

    def at(ts):
        k = gt.searchsorted(ts - pd.Timedelta(minutes=10), side="right") - 1
        kc = np.clip(k, 0, len(gt) - 1)
        return kc, (k >= 0) & (np.abs((gt[kc] - ts).total_seconds()) < 3600)
    k0, ok0 = at(D)
    k1, ok1 = at(D - pd.Timedelta(hours=1))
    A, E = G["anom"], G["tec"]
    out["g_anom"] = np.where(ok0, A[k0, li, lj], np.nan)
    out["g_tec"] = np.where(ok0, E[k0, li, lj], np.nan)
    out["g_danom"] = out.g_anom.values - np.where(ok1, A[k1, li, lj], np.nan)
    win = [(a, b) for a in (-2, -1, 0, 1, 2) for b in (-1, 0, 1)]
    with np.errstate(all="ignore"):
        out["g_maxabs"] = np.where(ok0, np.nanmax([np.abs(A[k0, np.clip(li + a, 0, 71), (lj + b) % 72]) for a, b in win], 0), np.nan)
    return out
