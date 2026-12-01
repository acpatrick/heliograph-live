"""EarthScope GNSS access (2026-12-01). The user made a free account (noncommercial license; fine for the free
site, revisit if it's ever sold). Hourly files from ~186 stations, mostly the P-network across the West, where
NOAA coverage is thinnest.

Token: on the PC, `es user get-access-token` (earthscope-cli, logged in once by the user; refreshes itself).
On GitHub Actions: the ES_TOKEN environment variable (set from a secret by the workflow). Never printed.

    python earthscope.py stations     -> ref/stations_es.csv (lower-48 hourly stations not already in NOAA's lists)"""
import os
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import hatanaka
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
BASE = "https://gage-data.earthscope.org/archive/gnss"
STATIONS = ROOT / "ref" / "stations_es.csv"
_TOKEN = {"v": None, "t": 0.0}


def enabled():
    """EarthScope is used live when the switch is on: ref/use_earthscope.flag on the PC, HELIO_ES=1 on GitHub."""
    return (ROOT / "ref" / "use_earthscope.flag").exists() or os.environ.get("HELIO_ES") == "1"


def token():
    if os.environ.get("ES_TOKEN"):
        return os.environ["ES_TOKEN"]
    import time
    if _TOKEN["v"] and time.time() - _TOKEN["t"] < 3600:
        return _TOKEN["v"]
    exe = ROOT / ".venv" / "Scripts" / "es.exe"
    r = subprocess.run([str(exe) if exe.exists() else "es", "user", "get-access-token"], capture_output=True, text=True,
                       timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    v = r.stdout.strip().splitlines()[-1].strip() if r.stdout.strip() else ""
    if not v:
        raise RuntimeError("no EarthScope token (run: es login)")
    _TOKEN.update(v=v, t=time.time())
    return v


def get(url, timeout=120):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token()}", "User-Agent": "heliograph"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def listing(path):
    import re
    html = get(f"{BASE}/{path}").decode("utf-8", "ignore")
    return re.findall(r'href="https://data\.earthscope\.org/archive/gnss/' + re.escape(path) + r'([^"?/]+)/?(?:\?type=file)?"', html)


def hourly_stations(day):
    return sorted(set(listing(f"hourly/rinex/{day:%Y}/{day.timetuple().tm_yday:03d}/")))


def hourly_obs(st, hour):
    """RINEX 2 text of station st for the hour starting at datetime hour (UTC), or None."""
    j, letter = hour.timetuple().tm_yday, chr(ord("a") + hour.hour)
    try:
        b = get(f"{BASE}/hourly/rinex/{hour:%Y}/{j:03d}/{st}/{st}{j:03d}{letter}.{hour:%y}o.Z")
    except Exception:
        return None
    return hatanaka.decompress(b).decode("ascii", "ignore")


def daily_obs(st, day):
    """RINEX 2 text of station st for a UTC day (Hatanaka .d.Z), or None."""
    j = day.timetuple().tm_yday
    try:
        b = get(f"{BASE}/rinex/obs/{day:%Y}/{j:03d}/{st}{j:03d}0.{day:%y}d.Z", timeout=300)
    except Exception:
        return None
    return hatanaka.decompress(b).decode("ascii", "ignore")


def every_30s(text):
    """Drop the epochs between 30-second marks, so turbulence (ROTI over 10 samples) means the same 5 minutes
    as at NOAA's 30-second stations. Works on the RINEX 2 text: header kept, odd epochs removed."""
    head, _, body = text.partition("END OF HEADER")
    lines = body.splitlines(keepends=True)
    head = head + "END OF HEADER" + lines[0]
    out, i, n = [], 1, len(lines)
    import re
    ep = re.compile(r"^ \d\d [ \d]\d [ \d]\d [ \d]\d [ \d]\d [ \d]\d\.\d{7}  [0-6]")
    keep = True
    while i < n:
        ln = lines[i]
        if ep.match(ln):
            keep = abs(float(ln[15:26]) % 30) < 0.5 or abs(float(ln[15:26]) % 30 - 30) < 0.5
        if keep:
            out.append(ln)
        i += 1
    return head + "".join(out)


def ecef_to_latlon(x, y, z):
    a, e2 = 6378137.0, 6.69437999014e-3
    lon = np.degrees(np.arctan2(y, x))
    p = np.hypot(x, y)
    lat = np.arctan2(z, p * (1 - e2))
    for _ in range(5):
        n = a / np.sqrt(1 - e2 * np.sin(lat) ** 2)
        lat = np.arctan2(z + e2 * n * np.sin(lat), p)
    return float(np.degrees(lat)), float(lon)


def build_stations():
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0, tzinfo=None)
    day = now - timedelta(hours=2)
    sts = hourly_stations(day)
    noaa = set()
    for f in ("stations.csv", "stations_dense.csv", "stations_hourly.csv", "all_stations.csv"):
        p = ROOT / "ref" / f
        if p.exists():
            noaa |= set(pd.read_csv(p).iloc[:, 0].astype(str).str.lower())
    rows = []
    for st in sts:
        txt = hourly_obs(st, day) or hourly_obs(st, day - timedelta(hours=1))
        if not txt:
            continue
        for ln in txt.split("END OF HEADER")[0].splitlines():
            if "APPROX POSITION XYZ" in ln:
                x, y, z = (float(v) for v in ln[:60].split()[:3])
                if abs(x) + abs(y) + abs(z) < 1e6:
                    break
                lat, lon = ecef_to_latlon(x, y, z)
                rows.append({"station": st, "lat": round(lat, 4), "lon": round(lon, 4), "in_noaa": st in noaa})
                break
    s = pd.DataFrame(rows)
    s48 = s[s.lat.between(24, 49.5) & s.lon.between(-125, -66.5)]
    keep = s48[~s48.in_noaa][["station", "lat", "lon"]].sort_values("station")
    keep.to_csv(STATIONS, index=False)
    print(f"{len(sts)} hourly stations; {len(s)} with positions; {len(s48)} in the lower 48; "
          f"{(s48.in_noaa).sum()} already NOAA stations; {len(keep)} new -> {STATIONS.name}")
    return keep


if __name__ == "__main__":
    if sys.argv[1:2] == ["stations"]:
        build_stations()
