"""Live inputs for the tested-chance model and its grid of chances over the lower 48 (rtk_model.py).

- Solar wind: NOAA SWPC real-time 1-minute feed (whichever L1 satellite NOAA marks active), each
  sample moved forward by its travel time to Earth (~1.4 million km at the measured speed) to match the
  time-shifted NASA OMNI data the model was trained on.
- Storm level: the last complete 3-hour Kp block (NOAA SWPC).
- Pairs: this hour's rtk_now results.
- Sky turbulence: ROTI from ~340 NOAA stations' hourly files for the same hour (turb_live.py). Without it
  the previous model (no turbulence) is used.
The grid is every 0.25 degrees (~25 km) over land in the lower 48."""
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import os

import joblib
import numpy as np
import pandas as pd
import requests

from rtk_feats import GLO, glotec_features, glotec_live, mlat, sw_features, turb_features

ROOT = Path(__file__).resolve().parent
SWPC = "https://services.swpc.noaa.gov"
STEP = 0.25
LAT0, LAT1, LON0, LON1 = 24.5, 49.5, -125.0, -66.75
L1_KM = 1.4e6
LIVE = {"ok", "recovering", "degraded", "failing"}


def solar_wind():
    """Recent solar wind as the model's training frame (index = arrival time at Earth). None if down."""
    try:
        m = pd.DataFrame(requests.get(f"{SWPC}/json/rtsw/rtsw_mag_1m.json", timeout=30).json())
        w = pd.DataFrame(requests.get(f"{SWPC}/json/rtsw/rtsw_wind_1m.json", timeout=30).json())
    except Exception:
        return None
    m, w = m[m.active == True], w[w.active == True]                       # noqa: E712
    x = m[["time_tag", "by_gsm", "bz_gsm"]].merge(w[["time_tag", "proton_speed", "proton_density"]], on="time_tag")
    x = x.rename(columns={"by_gsm": "by", "bz_gsm": "bz", "proton_speed": "v", "proton_density": "n"}).dropna()
    if x.empty:
        return None
    t = pd.to_datetime(x.time_tag) + pd.to_timedelta(L1_KM / x.v, unit="s")
    o = x.set_index(t)[["by", "bz", "v", "n"]].sort_index()
    o = o[~o.index.duplicated()]
    bt, th = np.hypot(o.by, o.bz), np.arctan2(o.by, o.bz)
    o["coup"] = o.v ** (4 / 3) * bt ** (2 / 3) * np.abs(np.sin(th / 2)) ** (8 / 3)
    return o


def kp_known(D):
    """Kp of the last 3-hour block that ended at or before D (naive UTC), and that block's start."""
    try:
        d = requests.get(f"{SWPC}/products/noaa-planetary-k-index.json", timeout=30).json()
    except Exception:
        return None, None
    done = [x for x in d if datetime.fromisoformat(x["time_tag"]) + timedelta(hours=3) <= D]
    return (float(done[-1]["Kp"]), done[-1]["time_tag"]) if done else (None, None)


@lru_cache(None)
def land():
    """Grid cells (lat, lon) over land in the lower 48, as flat arrays plus the full grid shape."""
    import shapefile
    from shapely import contains_xy
    from shapely.geometry import shape
    from shapely.ops import unary_union
    r = shapefile.Reader(str(ROOT / "ref" / "states" / "cb_2023_us_state_20m.shp"))
    us = unary_union([shape(s.shape.__geo_interface__) for s in r.iterShapeRecords()
                      if s.record["STUSPS"] not in ("AK", "HI", "PR")])
    lats = np.arange(LAT0, LAT1 + 1e-9, STEP)
    lons = np.arange(LON0, LON1 + 1e-9, STEP)
    LA, LO = np.meshgrid(lats, lons, indexing="ij")
    inside = contains_xy(us, LO, LA)
    return LA, LO, inside


def chances(R, D=None):
    """Chance RTK is failing now and 2 hours from now at every land cell.
    R: rtk_now results. D: decision time (naive UTC), default now. Returns dict for the page."""
    M = joblib.load(ROOT / "ref" / "rtk_model_par.joblib")
    D = D or datetime.now(timezone.utc).replace(tzinfo=None)
    LA, LO, inside = land()
    lat, lon = LA[inside], LO[inside]
    F = pd.DataFrame({"lat": lat, "lon": lon})
    kp, kp_t = kp_known(D)
    F["kp_known"] = kp
    live = R[R.status.isin(LIVE) & R.good.notna()]
    if len(live):
        dk = np.hypot((lat[:, None] - live.lat.values) * 111,
                      (lon[:, None] - live.lon.values) * 111 * np.cos(np.radians(lat[:, None])))
        j = dk.argmin(1)
        F["good_nb"] = live.good.values[j]
        F["nb_km"] = np.clip(np.maximum(dk[np.arange(len(F)), j], M["at_pair_km"]), None, M["max_km_0"])
    else:
        F["good_nb"], F["nb_km"] = np.nan, M["max_km_0"]
    F["mlat"] = mlat(lat, lon)
    lst = (D.hour + D.minute / 60 + lon / 15) % 24
    F["night"] = ((lst < 6) | (lst >= 18)).astype(int)
    F["lst_sin"], F["lst_cos"] = np.sin(2 * np.pi * lst / 24), np.cos(2 * np.pi * lst / 24)
    F["aurora_gap_kp"] = F.mlat - (66.5 - 2 * F.kp_known) if kp is not None else np.nan
    o = solar_wind()
    sw = {}
    if o is not None:
        s = sw_features(o, pd.DatetimeIndex([pd.Timestamp(D)])).iloc[0]
        sw = s.to_dict()
    for c in ("bz_min1h", "bz_1h", "v_1h", "n_1h", "coup_1h", "coup_3h", "kp_sw"):
        F[c] = sw.get(c, np.nan)
    F["aurora_gap"] = F.mlat - (66.5 - 2 * F.kp_sw)
    G = None
    try:                                   # sky turbulence for the pairs' hour; the old model if it fails
        import turb_live
        h = datetime.strptime(str(R.hour_utc.iloc[0]), "%Y-%m-%d %H:%M")
        G = turb_live.live(h)
        if len(G) < 100:                   # too few stations reported: the features would mislead
            G = None
    except Exception as e:
        print("turbulence failed:", e)
    use_t = G is not None
    if use_t:
        F = pd.concat([F, turb_features(lat, lon, G)], axis=1)
    # NOAA GloTEC (2026-12-01) and partial fixing ('par', 2026-12-03; switches folded in 2026-12-12): the live pairs
    # run 'par', so the chances come from the model trained on par labels (ref/rtk_model_par.joblib). It was trained
    # with GloTEC missing before May 2025, so when GloTEC fails it takes the GloTEC columns as missing
    # (HistGradientBoosting handles NaN).
    use_g = False
    if use_t:
        GG = glotec_live(D)
        if GG is not None:
            gf = glotec_features(lat, lon, pd.DatetimeIndex([pd.Timestamp(D)] * len(lat)), GG)
            if gf.g_anom.notna().mean() > 0.9:
                F = pd.concat([F, gf], axis=1)
                use_g = True
        if not use_g:
            F = pd.concat([F, pd.DataFrame(np.nan, index=F.index, columns=GLO)], axis=1)
    # Fresh turbulence from the National Park Service (nps.py, 2026-12-14; switch HELIO_NPS / ref/nps.flag, default
    # off): the hour that just ended at the NPS sites, with the model trained on it (ref/rtk_model_nps.joblib, from
    # nps_test.py's rule). Anything short of 15 sites, or any failure, keeps the model above.
    use_n = False
    nps_file = ROOT / "ref" / "rtk_model_nps.joblib"
    if use_t and nps_file.exists() and (os.environ.get("HELIO_NPS") == "1" or (ROOT / "ref" / "nps.flag").exists()):
        try:
            import nps
            if True:
                fl = pd.Timestamp(D).floor("h").to_pydatetime()
                for hh in (fl - timedelta(hours=1), fl - timedelta(hours=2)):
                    N = nps.live(hh)
                    if len(N) >= 15:
                        break
                if len(N) >= 15:
                    import turb_live
                    N = turb_live.clean(N)
                    nf = turb_features(lat, lon, N).rename(columns=lambda c: c.replace("r_", "n_"))
                    F = pd.concat([F, nf], axis=1)
                    M = joblib.load(nps_file)
                    use_n = True
                    print(f"NPS: {len(N)} sites, hour {hh:%Y-%m-%d %H}:00")
                else:
                    print(f"NPS: only {len(N)} sites, not used")
        except Exception as e:
            print("NPS failed:", type(e).__name__, e)
    print("chance model:", "par " + ("turbulence + GloTEC" if use_g else ("turbulence" if use_t else "base"))
          + (" + NPS" if use_n else ""))
    out = {"D": D, "kp": kp, "kp_time": kp_t, "wind": {k: (None if pd.isna(v) else round(float(v), 2)) for k, v in sw.items()},
           "grid": {"lat0": LAT0, "lon0": LON0, "step": STEP, "rows": LA.shape[0], "cols": LA.shape[1]},
           "floor": round(100 * M.get("quiet_floor_0", 0.033), 1),
           "turb": [[round(r.lat, 2), round(r.lon, 2), round(r.o05, 2)] for r in G.itertuples()] if use_t else None,
           "glotec": use_g, "nps": use_n}   # nps: heartbeat label (share.py), only True with HELIO_NPS on
    for lead in (0, 2):
        if use_t:
            raw = M["models"][lead].predict_proba(F[M["features"]].values)[:, 1]
            p = M["calib"][lead].predict(raw)
        else:
            raw = M["models_base"][lead].predict_proba(F[M["features_base"]].values)[:, 1]
            p = M["calib_base"][lead].predict(raw)
        g = np.full(LA.shape, 255, "u1")
        g[inside] = np.clip(np.round(p * 100), 0, 100).astype("u1")
        out[f"p{lead}"] = g
    try:   # chances by the visitor's base distance (basedist.py, 2026-12-22; HELIO_BASEDIST / ref/basedist.flag, default off)
        import basedist
        if basedist.on() and use_t:            # its model was trained with turbulence on every row
            out["base"] = basedist.grids(F, LA.shape, inside)
    except ImportError:                        # a code export without basedist.py
        pass
    except Exception as e:
        print("base distance chances failed:", type(e).__name__, e)
    return out


if __name__ == "__main__":
    R = pd.read_csv(ROOT / "rtk_now.csv")
    c = chances(R)
    print("decision time", c["D"], "Kp", c["kp"], "from", c["kp_time"], "| solar wind", c["wind"],
          "| turbulence stations", len(c["turb"]) if c["turb"] else "none (old model)")
    for lead in (0, 2):
        v = c[f"p{lead}"][c[f"p{lead}"] < 255]
        print(f"lead {lead} h: {len(v):,} land cells, chance median {np.median(v):.0f}%, max {v.max()}%")
