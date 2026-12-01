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
