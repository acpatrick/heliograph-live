"""Live sky turbulence (ROTI) for the hourly job: the latest hourly 30-second file from each of the ~340
stations the chance model was trained with (stations_hourly.csv), reduced exactly like the
training runs (batch.py): ROTI per satellite, 15-minute bins, then per station the hour's mean share of
bins over 0.5 and 1 TECU/min and the mean 90th percentile.

    live(h) -> DataFrame station, lat, lon, o05, o1, p90 (and writes gps/out/turb_now.csv)
Run alone to test: python gps/turb_live.py"""
import gzip
import os
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import hatanaka
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from batch import parse, roti
from rtk_now import BUCKET, hour_name


def clean(G):
    """Drop readings that are station trouble, not sky: stations that read rough even in quiet hours across
    the archive (ref/station_quiet.csv, mean share > 0.25: mc04-06, ec01, cti4 on 2026-11-29), and a station
    reading rough (>= 0.6) this hour while 2+ neighbours within 200 km all read calm (< 0.2)."""
    q = ROOT / "ref" / "station_quiet.csv"
    if q.exists():
        noisy = set(pd.read_csv(q).query("o05 > 0.25").station)
        G = G[~G.station.isin(noisy)]
    if len(G) < 3:
        return G
    # as numbers: with EarthScope skipped, its empty station table turned lat/lon into objects and np.radians failed,
    # which dropped the whole turbulence layer (12-04 dry run without the es tool)
    la, lo, v = G.lat.to_numpy(float), G.lon.to_numpy(float), G.o05.to_numpy(float)
    d = np.hypot((la[:, None] - la) * 111, (lo[:, None] - lo) * 111 * np.cos(np.radians(la[:, None])))
    np.fill_diagonal(d, np.inf)
    near = d <= 200
    calm_nb = np.array([near[i].sum() >= 2 and (v[near[i]] < 0.2).all() for i in range(len(G))])
    return G[~((v >= 0.6) & calm_nb)]


def stations():
    """The stations the model was trained with that also publish hourly files (ref/stations_hourly.csv,
    found 2026-11-29: 342 of the 509 in stations.csv + stations_dense.csv); all 509 if that list is missing."""
    f = ROOT / "ref" / "stations_hourly.csv"
    if f.exists():
        return pd.read_csv(f)
    st = pd.concat([pd.read_csv(ROOT / "ref" / "stations.csv"), pd.read_csv(ROOT / "ref" / "stations_dense.csv")])
    st.columns = [c.strip().lower() for c in st.columns]
    return st.rename(columns={st.columns[0]: "station"})[["station", "lat", "lon"]].drop_duplicates("station")


EMPTY_ES = pd.DataFrame({"station": pd.Series(dtype=str), "lat": pd.Series(dtype=float), "lon": pd.Series(dtype=float)})


def es_stations():
    """EarthScope stations that post hourly but not at NOAA (ref/stations_es.csv, 2026-12-01), if EarthScope can be
    reached with the user's login; otherwise none, and the map runs on NOAA's stations alone. Tested on the 77
    storm days (rtk_roti_test.py --dense --es): no change in accuracy, but real readings in the West's gaps."""
    f = ROOT / "ref" / "stations_es.csv"
    on = (ROOT / "ref" / "use_earthscope.flag").exists() or os.environ.get("HELIO_ES") == "1"   # switched on together
    if not f.exists() or not on:                                                            # with the site change
        return EMPTY_ES.copy()
    try:
        import earthscope
        earthscope.token()
    except Exception as e:
        print("EarthScope skipped:", e)
        return EMPTY_ES.copy()
    return pd.read_csv(f)


def station_hour(st, h, src="noaa"):
    """(o05, o1, p90) for one station and hour, or None. EarthScope files are 15-second: thinned to 30 s like NOAA's,
    so ROTI (over 10 samples) means the same 5 minutes."""
    try:
        if src == "es":
            import earthscope
            txt = earthscope.hourly_obs(st, h)
            res = parse(txt) if txt else None
            if res is None:
                return None
            keep = (res[0] % 30) == 0
            t, r = roti(res[0][keep], res[1][keep])
        else:
            data = urllib.request.urlopen(f"{BUCKET}/{hour_name(st, h)}", timeout=60).read()
            res = parse(hatanaka.decompress(gzip.decompress(data)).decode("ascii", "ignore"))
            if res is None:
                return None
            t, r = roti(*res)
    except Exception:
        return None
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


def live(h, threads=24):
    """Station readings for hour h; reuses gps/out/turb_now.csv if it already holds that hour (the national
    page and the my-spot page both need it in the same hourly run)."""
    f = ROOT / "out" / "turb_now.csv"
    if f.exists():
        old = pd.read_csv(f)
        if len(old) and str(old.hour_utc.iloc[0]) == h.strftime("%Y-%m-%d %H:00"):
            return old
    st = pd.concat([stations().assign(src="noaa"), es_stations().assign(src="es")], ignore_index=True)
    with ThreadPoolExecutor(threads) as ex:
        res = list(ex.map(lambda a: station_hour(a[0], h, a[1]), zip(st.station, st.src)))
    st = clean(st.assign(o05=[r[0] if r else np.nan for r in res], o1=[r[1] if r else np.nan for r in res],
                         p90=[r[2] if r else np.nan for r in res]).dropna())
    st["hour_utc"] = h.strftime("%Y-%m-%d %H:00")
    (ROOT / "out").mkdir(exist_ok=True)
    st.round(3).to_csv(ROOT / "out" / "turb_now.csv", index=False)
    return st


if __name__ == "__main__":
    import time
    from rtk_now import latest_hour
    h = latest_hour()
    t0 = time.time()
    G = live(h)
    print(f"hour {h:%Y-%m-%d %H}:00 UTC: {len(G)} stations in {time.time() - t0:.0f} s; "
          f"disturbed (o05 >= 0.25) {(G.o05 >= 0.25).mean():.0%}; p90 median {G.p90.median():.2f}")


# --- the shaded map ------------------------------------------------------------------------------------
LAT0, LAT1, LON0, LON1, STEP = 24.0, 50.0, -125.0, -66.0, 0.1      # same frame as usmap (linear lon/lat)
REACH_KM, SIGMA_KM, W0 = 250, 80, 1.5
# single-hue sequential ramp (violet, kept apart from the green/amber/red pair status colors), dark mode:
# calm is see-through, rougher is brighter and more opaque. Words on the page: calm < 0.1, a little
# unsettled 0.1-0.3, rough 0.3+ (share of the hour with ROTI over 0.5 TECU/min); the top stops keep
# structure visible in big storms, when most of the country is rough.
RAMP = [(0.06, (80, 50, 130, 0)), (0.12, (100, 65, 160, 60)), (0.20, (125, 80, 190, 100)), (0.30, (150, 95, 215, 140)),
        (0.50, (180, 120, 235, 175)), (0.75, (215, 160, 250, 205)), (1.00, (245, 215, 255, 230))]


def field(G):
    """Turbulence share (0-1) on a 0.1-degree grid over the lower 48 from station readings: Gaussian weights
    (SIGMA_KM) within REACH_KM, faded where few stations back it; NaN beyond any station or off land."""
    sys.path.insert(0, str(ROOT))
    import shapefile
    from shapely import contains_xy
    from shapely.geometry import shape
    from shapely.ops import unary_union
    lats = np.arange(LAT1 - STEP / 2, LAT0, -STEP)
    lons = np.arange(LON0 + STEP / 2, LON1, STEP)
    LA, LO = np.meshgrid(lats, lons, indexing="ij")
    r = shapefile.Reader(str(ROOT / "ref" / "states" / "cb_2023_us_state_20m.shp"))
    us = unary_union([shape(x.shape.__geo_interface__) for x in r.iterShapeRecords() if x.record["STUSPS"] not in ("AK", "HI", "PR")])
    land = contains_xy(us, LO, LA)
    out = np.full(LA.shape, np.nan)
    la, lo = LA[land], LO[land]
    num = np.zeros(len(la))
    den = np.zeros(len(la))
    for s_ in G.itertuples():
        d = np.hypot((la - s_.lat) * 111, (lo - s_.lon) * 111 * np.cos(np.radians(la)))
        w = np.where(d <= REACH_KM, np.exp(-0.5 * (d / SIGMA_KM) ** 2), 0)
        num += w * s_.o05
        den += w
    # dividing by at least W0 fades places backed by one far station and tames a single noisy one,
    # instead of drawing a hard disc around it
    v = np.where(den > 0.02, num / np.maximum(den, W0), np.nan)
    out[land] = v
    return out


def png(F, width, height):
    """RGBA PNG (bytes) of the field, smoothed and scaled to the map size."""
    import io
    from PIL import Image, ImageFilter
    rgba = np.zeros(F.shape + (4,), "uint8")
    v = np.nan_to_num(F, nan=-1)
    xs = [r[0] for r in RAMP]
    for c in range(4):
        rgba[..., c] = np.interp(v, xs, [r[1][c] for r in RAMP], left=0, right=RAMP[-1][1][c]).astype("uint8")
    rgba[v < 0] = 0
    im = Image.fromarray(rgba, "RGBA").resize((width, height), Image.BILINEAR).filter(ImageFilter.GaussianBlur(1.5))
    b = io.BytesIO()
    im.save(b, "PNG", optimize=True)
    return b.getvalue()
