"""The full-screen sky page (sky.html, 2026-12-24): the last 48 hours of the upper atmosphere over the US, rebuilt each
run from site_sky.html. Per hour: electron content (NOAA GloTEC), the aurora's southern edge (NOAA OVATION) and how rough
the air read at each station. The May 2024 storm on the same page is a fixed file, site_extra/sky-may2024.json.

Reads what the run just made: out/index.html (this hour's sky and aurora), out/replay.json (past skies),
grid_history.csv (past aurora edges), turb_history.csv and out/turb_now.csv (station readings). Runs last in
rtk_now.py. If it fails, the site keeps the last sky.html, which gives its hour instead of saying "Right now" once it
is 3 hours old. The main page's link to it (id=skylink) stays hidden until there is a sky.html.

OFF-SWITCH, default off: HELIO_SKYPAGE=1 (cloud) or ref/skypage.flag (PC). Turning it off hides the link; the last
sky.html stays on the site until it's deleted there.
    python skylive.py        (builds out/sky.html from the local files)"""
import base64
import json
import os
import re
import zlib
from pathlib import Path

import numpy as np
import pandas as pd

import skymap
import usmap

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
GEO = {"lat0": 3.75, "lon0": -172.5, "dlat": 2.5, "dlon": 5.0, "rows": 28, "cols": 28}     # what the page's drawing code expects
ROUGH = 0.7         # turbulence (ROTI, 90th percentile) from which the page marks a station
MIN_HOURS = 12      # fewer hours of sky than this: keep the last page


def on():
    return os.environ.get("HELIO_SKYPAGE") == "1" or (ROOT / "ref" / "skypage.flag").exists()


def pack(a):
    """TEC in tenths, 16-bit, zlib + base64 (sky.js's skyGrid reads it)."""
    return base64.b64encode(zlib.compress(np.round(np.clip(a, 0, 6000) * 10).astype("<u2").tobytes(), 9)).decode()


def fill(a):
    """Gaps in a sky map take the mean of their neighbors."""
    a = np.array(a, float)
    if np.isnan(a).all():
        raise ValueError("empty sky map")
    while np.isnan(a).any():
        p = np.pad(a, 1, constant_values=np.nan)
        nb = np.stack([p[:-2, 1:-1], p[2:, 1:-1], p[1:-1, :-2], p[1:-1, 2:]])
        n = (~np.isnan(nb)).sum(0)
        m = np.where(n > 0, np.nansum(nb, 0) / np.maximum(n, 1), np.nan)
        a = np.where(np.isnan(a), m, a)
    return a


def grid(v):
    return pack(fill(np.array([np.nan if x is None else x for x in v], float).reshape(GEO["rows"], GEO["cols"])))


def stations(hours):
    """{hour: [[lat, lon, roughness]]} for the hours shown, without stations that read rough in at least half of them
    (a faulty receiver, unless a tenth of the country does: then it's a storm)."""
    H = pd.read_csv(ROOT / "turb_history.csv", usecols=["station", "hour_utc", "lat", "lon", "p90"])
    H["t"] = pd.to_datetime(H.hour_utc).dt.tz_localize(None)
    H = H[H.t.isin(hours)].dropna(subset=["p90"])
    med = H.groupby("station").p90.median()
    rough = med >= ROUGH
    bad = set(med[rough].index) if len(med) and rough.mean() < .1 else set()
    f = OUT / "turb_now.csv"
    now = pd.read_csv(f).dropna(subset=["p90"]) if f.exists() else H[H.t == max(hours)]
    rows = lambda g: [[round(r.lat, 2), round(r.lon, 2), round(r.p90, 2)] for r in g[~g.station.isin(bad)].itertuples()] or None
    return {t: rows(g) for t, g in H.groupby("t")}, rows(now)


def hours(D, RP):
    if {k: RP["skygeo"][k] for k in GEO} != GEO:
        raise ValueError("the sky grid changed shape: update skylive.GEO and site_sky.html")
    ts = [pd.Timestamp(x).tz_localize(None) for x in RP["hours"]]
    past, now = stations(ts)
    A = {}
    if skymap.GRIDS.exists():
        G = pd.read_csv(skymap.GRIDS)
        if "aurora" in G:
            A = G.drop_duplicates("hour", keep="last").set_index("hour").aurora.to_dict()
    out = []
    for t, s in zip(ts[:-1], RP["sky"][:-1]):
        if s is None:           # no sky map that hour: left out rather than guessed
            continue
        u = np.frombuffer(zlib.decompress(base64.b64decode(s[1])), "u1").astype(float)
        a = skymap.unpack_aurora(A.get(t.strftime("%Y-%m-%d %H:00")))
        out.append({"t": f"{pd.Timestamp(s[0]).tz_localize(None).isoformat()}Z", "v": grid(np.where(u == 255, np.nan, u / 2)),
                    "edge": a and a["edge"], "rough": past.get(t)})
    if D.get("sky"):
        out.append({"t": f"{pd.Timestamp(D['sky']['t']).tz_localize(None).isoformat()}Z", "v": grid(D["sky"]["v"]),
                    "edge": (D.get("aurora") or {}).get("edge"), "rough": now})
    if len(out) < MIN_HOURS:
        raise ValueError(f"only {len(out)} hours of sky")
    return out


def write():
    """Write out/sky.html; returns a short summary."""
    page = (OUT / "index.html").read_text(encoding="utf-8")
    D = json.loads(re.search(r"<script type=application/json id=data>(.*?)</script>", page, re.S).group(1))
    L = hours(D, json.loads((OUT / "replay.json").read_text(encoding="utf-8")))
    data = json.dumps({"geo": GEO, "live": L}, separators=(",", ":"), allow_nan=False).replace("</", "<\\/")
    t = (ROOT / "site_sky.html").read_text(encoding="utf-8")
    for k, v in {"FONTS": usmap.FONT_CSS, "SKYDATA": data, "BEACON": usmap.BEACON}.items():
        t = t.replace("{{" + k + "}}", v)
    (OUT / "sky.html").write_text(t, encoding="utf-8")
    return (f"{len(L)} hours to {L[-1]['t']}, {sum(1 for x in L if x['edge'])} with an aurora edge, "
            f"{sum(1 for x in L if x['rough'])} with station readings, {len(t) // 1024} KB")


def link():
    """Show the main page's link once there is a page to open."""
    f = OUT / "index.html"
    if (OUT / "sky.html").exists():
        t = f.read_text(encoding="utf-8")
        f.write_text(t.replace("<a id=skylink hidden ", "<a id=skylink ", 1), encoding="utf-8")


def run():
    try:
        return write()
    finally:
        link()


if __name__ == "__main__":
    print(run())
