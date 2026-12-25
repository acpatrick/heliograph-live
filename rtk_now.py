"""Live RTK-health map: run real RTK between nearby NOAA CORS station pairs for the latest posted
hours and map where it's fixing.

Each pair acts like a farm base and a tractor 8-25 km apart. True offsets come from NOAA's
published station coordinates, so every 30-s epoch is either good (RTK fixed, within 10 cm
horizontally) or not. RTK runs over the last 3 posted hours so it has time to settle; only the
last hour is scored.

Writes gps/rtk_now.csv and the page gps/out/rtk-now.html.
Usage: python gps/rtk_now.py [--pick]     (--pick rebuilds the pair list in ref/rtk_now_pairs.csv)
       python gps/rtk_now.py --at 2026-11-25T16   (score a past hour, UTC)
"""
import gzip, json, os, re, subprocess, sys, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import numpy as np
import pandas as pd
import hatanaka

ROOT = Path(__file__).resolve().parent
EXE = Path(os.environ.get("RNX2RTKP") or ROOT / "tools" / "rtklib" / "x" / "RTKLIB_EX_2.5.1" / "rnx2rtkp.exe")   # RNX2RTKP: Linux build on GitHub Actions
BUCKET = "https://noaa-cors-pds.s3.amazonaws.com"
WORK = ROOT / "rtk_now"; WORK.mkdir(exist_ok=True)
PAIRS = ROOT / "ref" / "rtk_now_pairs.csv"
CONF = """pos1-posmode=kinematic
pos1-frequency=l1+l2
pos1-soltype=forward
pos1-elmask=15
pos1-navsys=5
pos1-ionoopt=brdc
pos1-tropopt=saas
pos2-armode=fix-and-hold
pos2-gloarmode=fix-and-hold
pos2-arthres=3
out-solformat=enu
out-outhead=off
"""
# Partial fixing ('par', four_sys_tune.py 2026-12-02: ~10% fewer failing hours in G1-G3 storms, like modern
# receivers). Always on since 2026-12-12 (was HELIO_PAR / ref/use_par.flag), together with the model trained on
# par labels (ref/rtk_model_par.joblib, rtk_par_relabel.py), which rtk_live.py loads.
PAR = {"pos1-frequency": "l1+l2+l5", "pos2-gloarmode": "off", "pos2-arfilter": "on", "pos2-minfixsats": "4",
       "pos2-minholdsats": "5", "pos2-mindropsats": "10", "pos2-arthresmin": "1.5", "pos2-arthresmax": "5",
       "pos2-arelmask": "20", "pos2-bdsarmode": "on"}


def use_par():
    """Kept for the callers: the live pairs always run 'par' (switch folded in 2026-12-12)."""
    return True


def live_conf():
    """The solver settings the live pairs run with: CONF with PAR."""
    c = CONF
    for k, v in PAR.items():
        c = re.sub(rf"^{k}=\S+$", f"{k}={v}", c, flags=re.M) if re.search(rf"^{k}=", c, re.M) else c + f"{k}={v}\n"
    return c


GOOD_CM = 10


def resolve_on():
    """Stuck-solve retry (2026-12-06). The Linux build of rnx2rtkp the cloud runs sometimes jumps hundreds of metres
    early in the 3-hour window and then rejects every satellite to the end ("not enough double-differenced
    residual, n=0"), so a pair with good files shows "no data". The Windows build solves the same files fine
    (ded2-demi 12-06 11-14 UTC: Linux stops at 11:05, Windows 30/30 fixed in the last 15 min). Not the optimizer
    or NFREQ; removing any one of several GLONASS ephemerides also avoids it, so it is numerical, not a bad record.
    When the solution never reaches the scored last 15 minutes, solve again starting 15 (then 30) minutes later:
    the score only uses the last 15 minutes, and a later start avoids the stuck state (Linux 11:15 start: 30/30).
    Always on since 2026-12-12 (was HELIO_RESOLVE / ref/use_resolve.flag)."""
    return True


def lag1_on():
    """Late NOAA hour (2026-12-10). NOAA posts some stations' hourly files 15-45 min after the hour and now and then
    an hour or more late (12-10 12 UTC: LOYX and BACO still missing at 13:45 while their 11 UTC files came at 12:15),
    so the first runs of each hour showed up to 29 of 45 pairs as "no data". When on, a NOAA pair with no data for
    the newest hour is scored on the hour before for the map (hour_lag=1, like the EarthScope pairs; the page says
    the dot is an hour older), and that row is left out of the hourly record so the record never files an older
    hour under the newer one (backfill.py mends the hour once NOAA posts it).
    Always on since 2026-12-22 (was HELIO_LAG1 / ref/use_lag1.flag)."""
    return True


def navwait_on():
    """New-day nav file late (2026-12-11). The run takes the GPS/GLONASS nav file for the scored hour's UTC day, and
    NOAA posts a new day's brdc file some time after 00 UTC (12-11 by 01:15, 12-12 still missing at 01:20), so the
    first run on the 00 UTC hour died on a 404 and the cloud job failed. When on, a 404 for that file ends the run
    cleanly with nothing published: the site keeps the last hour and a later run scores it once NOAA posts the file.
    Always on since 2026-12-22 (was HELIO_NAVWAIT / ref/use_navwait.flag)."""
    return True


def fault1_on():
    """Station fault with one neighbor (2026-12-10). The station-fault label needs 2+ scored pairs within 400 km,
    all ok. On days NOAA leaves many pairs blank that test can't run, so a lone station fault stays red with no
    explanation (12-10 12 UTC: CORB-LOYO near Richmond, 0% fixed at Kp 1, only DED2-DEMI scored nearby). When on,
    one ok neighbor is enough, but only while the storm level is below 4 (an isolated red dot in a storm is often
    just the first to go). Always on since 2026-12-22 (was HELIO_FAULT1 / ref/use_fault1.flag)."""
    return True


# Stations with a fault we have traced (2026-12-22). ok07 (Oklahoma, EarthScope) loses 1-2 satellites for ~45 s out of
# every 90 s, always at the same seconds, growing since 2023; its partner ok06 is clean. Each loss breaks the fix for a
# reading or two, so the pair sits at 70-90% fixed in calm weather and misses the 80% line about 1 live hour in 4. Skipping those readings, 30 s data and leaving satellites out all failed to help, and no
# screened pair within 200 km is steadier.
KNOWN_FAULT = {"ok06-ok07"}


def knownfault_on():
    """A partial miss (50-80% fixed) at a pair in KNOWN_FAULT is labelled 'station?' while the storm level is known and
    below 4. A full failure, or any miss in a storm, is left as it is.
    OFF-SWITCH, default off: HELIO_KNOWNFAULT=1 (cloud) or ref/knownfault.flag (PC)."""
    return os.environ.get("HELIO_KNOWNFAULT") == "1" or (ROOT / "ref" / "knownfault.flag").exists()


def station_faults(R, kp=None):
    """Mark failing pairs that are more likely a station problem than the sky as 'station?' (in place)."""
    if knownfault_on() and kp is not None and kp < 4:
        name = R["pair"] if "pair" in R else R.base + "-" + R.rover      # the replay (replay.py) has pair names only
        known = name.isin(KNOWN_FAULT)
        R.loc[(R.status == "degraded") & known, "status"] = "station?"
    # a pair failing while every other pair within 400 km is ok is more likely a station problem than the sky
    # Only when the country is calm: in big storms an isolated red dot is often just the first to go
    # (history: neighbors start failing within 2 hrs 18% of the time when quiet, 52% in G3+ storms).
    scored = ["ok", "recovering", "degraded", "failing"]
    bad = R.status.isin(["failing", "degraded"])
    calm = bad.sum() <= 0.1 * R.status.isin(scored).sum()
    need = 1 if (fault1_on() and kp is not None and kp < 4) else 2
    for i in (R.index[bad] if calm else []):
        d = np.hypot((R.lat - R.lat[i]) * 111, (R.lon - R.lon[i]) * 111 * np.cos(np.radians(R.lat[i])))
        near = R[(d > 0) & (d < 400) & R.status.isin(scored)]
        if len(near) >= need and (near.status == "ok").all():
            R.loc[i, "status"] = "station?"
    return R


def get(url, timeout=60):
    """Download url. Since a cloud run died on one
    'connection reset by peer' from NOAA's bucket (2026-12-03; always on since 2026-12-22, was HELIO_RETRY), a dropped connection or timeout is tried up to 3
    times; a real HTTP answer such as 404 (file not posted yet) is never retried."""
    tries = 3
    for i in range(tries):
        try:
            return urllib.request.urlopen(url, timeout=timeout).read()
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            if i == tries - 1:
                raise
            time.sleep(3 * (i + 1))


def hour_name(st, h, ext="d"):
    doy = h.timetuple().tm_yday
    return f"rinex/{h.year}/{doy:03d}/{st}/{st}{doy:03d}{chr(97 + h.hour)}.{h.year % 100:02d}{ext}.gz"


# Newest posted hour from three stations, 2 of 3 enough (2026-12-04): with mnrt alone, one station's outage held the
# whole map an hour or more behind. Always on since 2026-12-22 (was HELIO_PROBE3 / ref/use_probe3.flag).
PROBES = ("mnrt", "txor", "nvca")      # Midwest, Gulf coast, Southwest


def _posted(st, h):
    try:
        urllib.request.urlopen(urllib.request.Request(f"{BUCKET}/{hour_name(st, h)}", method="HEAD"), timeout=30)
        return True
    except Exception:
        return False


def latest_hour(probe="mnrt"):
    probes, need = (PROBES, 2) if probe == "mnrt" else ((probe,), 1)
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    for back in range(1, 6):
        h = now - timedelta(hours=back)
        if sum(_posted(st, h) for st in probes) >= need:
            return h
    raise SystemExit("no recent hourly files found")


_coord_cache = {}
def coord(st):
    if st not in _coord_cache:
        x = get(f"{BUCKET}/coord/coord_20/{st}_20.coord.txt").decode(errors="ignore")
        m = re.search(r"X\s*=\s*(-?\d+\.\d+).*?Y\s*=\s*(-?\d+\.\d+).*?Z\s*=\s*(-?\d+\.\d+)", x, re.S)
        _coord_cache[st] = np.array([float(v) for v in m.groups()])
    return _coord_cache[st]


def enu(base, rover):
    x, y, z = base
    lon = np.arctan2(y, x); lat = np.arctan2(z, np.hypot(x, y) * (1 - 6.69438e-3))  # close enough for a rotation
    d = rover - base
    R = np.array([[-np.sin(lon), np.cos(lon), 0],
                  [-np.sin(lat) * np.cos(lon), -np.sin(lat) * np.sin(lon), np.cos(lat)],
                  [np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)]])
    return R @ d


BAD = {"ncle", "ncsa", "mndn", "mnhk", "infc", "kyte", "iana", "mnca"}  # noisy or never-fixing in validation


def pick_pairs(h, n_max=120, spacing_km=70):
    """Station pairs 8-25 km apart across the lower 48, spread out, both posting hourly data."""
    a = pd.read_csv(ROOT / "ref" / "all_stations.csv")
    a = a[(a.lat > 24.5) & (a.lat < 49.5) & (a.lon > -125) & (a.lon < -66.5)].reset_index(drop=True)
    la, lo = np.radians(a.lat.values), np.radians(a.lon.values)
    km = 6371 * np.hypot(la[:, None] - la[None], (lo[:, None] - lo[None]) * np.cos((la[:, None] + la[None]) / 2))
    i, j = np.where((km > 5) & (km < 30))
    cand = sorted([(abs(km[p, q] - 15), p, q) for p, q in zip(i, j) if p < q])
    chosen, used = [], set()

    def alive(st):
        try:
            urllib.request.urlopen(urllib.request.Request(f"{BUCKET}/{hour_name(st, h)}", method="HEAD"), timeout=30)
            coord(st)
            return True
        except Exception:
            return False

    for _, p, q in cand:
        if p in used or q in used or a.station[p] in BAD or a.station[q] in BAD:
            continue
        mid = ((a.lat[p] + a.lat[q]) / 2, (a.lon[p] + a.lon[q]) / 2)
        if any(111 * np.hypot(mid[0] - c[4], (mid[1] - c[5]) * np.cos(np.radians(mid[0]))) < spacing_km for c in chosen):
            continue
        if not (alive(a.station[p]) and alive(a.station[q])):
            used |= {p, q}
            continue
        chosen.append((a.station[p], a.station[q], round(km[p, q], 1), 0, *mid))
        used |= {p, q}
        print(f"  pair {len(chosen)}: {a.station[p]}-{a.station[q]} {km[p, q]:.1f} km", flush=True)
        if len(chosen) >= n_max:
            break
    P = pd.DataFrame([c[:3] + c[4:] for c in chosen], columns=["base", "rover", "km", "lat", "lon"])
    P.to_csv(PAIRS, index=False)
    return P


# Extra pairs with EarthScope stations (2026-12-01; rtk_es_pairs.py vetted them over the 77 storm days: quiet-hour
# failures 1-8%). Their truth is the baseline learned from quiet hours (te_e, te_n), solved from the same base
# position (base_x/y/z), and stations NOAA doesn't post hourly come from EarthScope. Only while EarthScope is on.
ES_PAIRS = ROOT / "ref" / "es_pairs.csv"
ES_INFO = {}


def es_pairs():
    import earthscope
    if not (ES_PAIRS.exists() and earthscope.enabled()):
        return pd.DataFrame(columns=["base", "rover", "km", "lat", "lon"])
    T = pd.read_csv(ES_PAIRS)
    for r in T.itertuples():
        ES_INFO[(r.base, r.rover)] = r
        if not r.base_noaa_hourly:
            ES_INFO[r.base] = "es"
        if not r.rover_noaa_hourly:
            ES_INFO[r.rover] = "es"
    return T[["base", "rover", "km", "lat", "lon"]]


# Midnight fallback (2026-12-09): hours 00 and 01 UTC solve with the previous day's 22:00/23:00 files. NOAA sometimes
# never posts a station's 23:00 hourly file (12-08: 6 of 9 checked), and the old fallback then asked for both days'
# daily files, but today's daily file can't exist yet, so those pairs stayed blank for good (10-16 a day at 00-01 UTC).
# With the switch on, each day is taken on its own: its hourly files if all are posted, else that day's daily file
# (headers match: same observation types, 30 s). Always on since 2026-12-22 (was HELIO_DAYFALL / ref/use_dayfall.flag).
def dayfall_on():
    return True


def _blobs_by_day(st, hours):
    blobs = []
    for d in sorted({h.date() for h in hours}):
        try:
            blobs += [get(f"{BUCKET}/{hour_name(st, h)}") for h in hours if h.date() == d]
        except Exception:
            doy = d.timetuple().tm_yday
            blobs.append(get(f"{BUCKET}/rinex/{d.year}/{doy:03d}/{st}/{st}{doy:03d}0.{d.year % 100:02d}d.gz", 180))
    return blobs


def merged_obs(st, hours, tag):
    """Decompress the hourly files and join them into one RINEX 2 obs file."""
    out = WORK / f"{st}-{tag}.o"
    parts = []
    if ES_INFO.get(st) == "es":                       # an EarthScope station: its hourly files (15 s)
        import earthscope
        txts = [earthscope.hourly_obs(st, h) for h in hours]
        if any(x is None for x in txts):
            raise RuntimeError(f"{st}: EarthScope hour missing")
        for txt in txts:
            k = txt.find("END OF HEADER")
            k = txt.find("\n", k) + 1
            parts.append(txt if not parts else txt[k:])
        out.write_text("".join(parts), newline="\n")
        return out
    try:
        blobs = [get(f"{BUCKET}/{hour_name(st, h)}") for h in hours]
    except Exception:
        if dayfall_on():
            blobs = _blobs_by_day(st, hours)
        else:
            # older days only keep daily files; RTKLIB is then limited to the window with -ts/-te
            days = sorted({h.date() for h in hours})
            blobs = []
            for d in days:
                doy = d.timetuple().tm_yday
                blobs.append(get(f"{BUCKET}/rinex/{d.year}/{doy:03d}/{st}/{st}{doy:03d}0.{d.year % 100:02d}d.gz", 180))
    for b in blobs:
        txt = hatanaka.decompress(gzip.decompress(b)).decode("ascii", "ignore")
        k = txt.find("END OF HEADER")
        k = txt.find("\n", k) + 1
        parts.append(txt if not parts else txt[k:])
    out.write_text("".join(parts), newline="\n")
    return out


def nav_files(h):
    doy = h.timetuple().tm_yday
    out = []
    for ext in "ng":
        p = WORK / f"brdc{doy:03d}0.{h.year % 100:02d}{ext}"
        if not p.exists() or (datetime.now().timestamp() - p.stat().st_mtime) > 1800:
            p.write_bytes(gzip.decompress(get(f"{BUCKET}/rinex/{h.year}/{doy:03d}/{p.name}.gz", 120)))
        out.append(p)
    return out


def one(args):
    row, hours, navs = args
    if (row.base, row.rover) in ES_INFO:
        # EarthScope posts each hour ~20-30 min after NOAA: if its newest hour isn't up yet, score the hour before
        # (the dot is then an hour older than the NOAA ones; a later run in the hour usually catches up)
        r = _one(row, hours, navs)
        if r.get("status") == "no data" and "EarthScope hour missing" in str(r.get("err", "")):
            r = _one(row, [h - timedelta(hours=1) for h in hours], navs)
            r["hour_lag"] = 1
        return r
    r = _one(row, hours, navs)
    if r.get("status") == "no data" and lag1_on():      # late NOAA hour: the hour before, for the map only
        r2 = _one(row, [h - timedelta(hours=1) for h in hours], navs)
        if r2.get("status") != "no data":
            r = {**r2, "hour_lag": 1, "lag_noaa": True}
    return r


def _one(row, hours, navs):
    tag = hours[-1].strftime("%Y%m%d%H")
    try:
        ro = merged_obs(row.rover, hours, tag)
        bo = merged_obs(row.base, hours, tag)
    except Exception as e:
        return {"base": row.base, "rover": row.rover, "lat": row.lat, "lon": row.lon, "status": "no data", "err": str(e)[:60]}
    pos = WORK / f"{row.base}-{row.rover}-{tag}.pos"
    esp = ES_INFO.get((row.base, row.rover))
    bx = np.array([esp.base_x, esp.base_y, esp.base_z]) if esp is not None else coord(row.base)
    t1 = hours[-1] + timedelta(hours=1)

    def solve(t0):
        win = ["-ts", t0.strftime("%Y/%m/%d"), t0.strftime("%H:%M:%S"), "-te", t1.strftime("%Y/%m/%d"), t1.strftime("%H:%M:%S")]
        pos.unlink(missing_ok=True)
        subprocess.run([str(EXE), "-k", str(WORK / "rtk.conf"), *win, "-r", *map(str, bx), "-o", str(pos),
                        str(ro), str(bo), *map(str, navs)], capture_output=True, timeout=900,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))   # no flashing windows in the hourly job
        try:
            return pd.read_csv(pos, comment="%", sep=r"\s+", header=None, usecols=range(6), names=["d", "t", "e", "n", "u", "q"])
        except Exception:
            return pd.DataFrame()

    x = solve(hours[0])
    restart = 0
    if resolve_on():
        for k in (15, 30):                     # stuck solve (see resolve_on): start 15, then 30 min later
            if not x.empty and pd.Timestamp(f"{x.d.iloc[-1]} {x.t.iloc[-1]}") >= pd.Timestamp(
                    hours[-1].replace(tzinfo=None)) + pd.Timedelta(minutes=45):
                break                          # the solution reaches the scored last 15 minutes
            x, restart = solve(hours[0] + timedelta(minutes=k)), k
    ro.unlink(missing_ok=True); bo.unlink(missing_ok=True)
    if x.empty:
        return {"base": row.base, "rover": row.rover, "lat": row.lat, "lon": row.lon, "status": "no solution"}
    t = pd.to_datetime(x.d + " " + x.t, format="%Y/%m/%d %H:%M:%S.%f")
    # score the freshest 15 minutes: status ages fast (15 min old matches now ~85%, 2 hrs old ~60%)
    last = t >= pd.Timestamp(hours[-1].replace(tzinfo=None)) + pd.Timedelta(minutes=45)
    # single (q=5) epochs mean no base data reached the solver (a file not fully posted yet), not a failed fix:
    # leave them out so a half-posted base file reads as "no data", not "failing" (seen 2026-12-01 on idnl-p678,
    # NOAA base + EarthScope rover)
    last &= (x.q != 5).values
    te = (esp.te_e, esp.te_n) if esp is not None else enu(bx, coord(row.rover))
    herr = np.hypot(x.e - te[0], x.n - te[1])
    good = (x.q == 1) & (herr < GOOD_CM / 100)
    fixed = x.q == 1
    # where fixed, how far the solution sits from the published offset (checks the truth is right)
    off = float(np.median(herr[fixed & last])) if (fixed & last).sum() else np.nan
    g = float(good[last].mean()) if last.sum() else np.nan
    # trend: the 15 minutes starting 45 min earlier. In big storms a dot that just turned good after
    # failing still fails ~36% of the time 2 hrs later, vs ~17% for steady good (rtk_trend.py).
    h0 = pd.Timestamp(hours[-1].replace(tzinfo=None))
    prev = (t >= h0) & (t < h0 + pd.Timedelta(minutes=15))
    gp = float(good[prev].mean()) if prev.sum() >= 20 else np.nan
    status = "no data" if last.sum() < 20 else ("ok" if g >= 0.8 else ("degraded" if g >= 0.5 else "failing"))
    if status in ("ok", "degraded") and gp < 0.5:
        status = "recovering"
    return {"base": row.base, "rover": row.rover, "km": row.km, "lat": row.lat, "lon": row.lon,
            "epochs": int(last.sum()), "good": g, "good_45min_before": gp, "fixed": float(fixed[last].mean()),
            "fixed_offset_cm": off * 100, "status": status, **({"restart": restart} if restart else {})}


# If RTK drops now, how long until it fixes again? From rtk_refix.py (10,388 cold starts, 30-s
# GPS+GLONASS data, so absolute times are pessimistic; the change with storm level is the point).
# Re-fix table from the live solver settings (rtk_refix.py --par, 10,356 cold starts, 2026-12-04): (lowest Kp, level,
# fixed within 5 min, no fix in 15 min). Folded in 2026-12-12 (was HELIO_REFIX_PAR); the old non-par table was
# (0.56, 0.24), (0.43, 0.39), (0.35, 0.46), (0.29, 0.55), (0.25, 0.62) from 10,388 cold starts.
REFIX = [
    (0, "quiet", 0.68, 0.17), (4, "unsettled", 0.55, 0.30), (5, "minor to moderate storm (G1-G2)", 0.46, 0.38),
    (7, "strong storm (G3)", 0.37, 0.46), (8, "severe storm (G4+)", 0.35, 0.53)]
REFIX_PAR = REFIX


def kplast_on():
    """Storm level fixes (2026-12-22). NOAA posts each 3-hour Kp after its block ends, so for the newest hour it is often
    not out yet. Two things went wrong. The page then had no storm level (about a third of runs), and read that as a
    quiet sky: in a storm the headline could fall back to 'Working normally'. And the first hour of each block took the
    block before's Kp, in the hourly record too (49 of 61 such hours checked against NOAA). When on: kp_at gives only
    the block that holds the hour, kp_shown (page, badge, status.json) falls back to the last finished block, and
    storm_auto fills the record from NOAA's list once a block is posted.
    OFF-SWITCH, default off: HELIO_KPLAST=1 (cloud) or ref/kplast.flag (PC)."""
    return os.environ.get("HELIO_KPLAST") == "1" or (ROOT / "ref" / "kplast.flag").exists()


def kp_feed():
    """NOAA SWPC's last 7 days of 3-hour Kp, oldest first (None if the feed is down)."""
    try:
        return json.loads(get("https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json", 30))
    except Exception:
        return None


def kp_shown(h):
    """Kp to show for hour h: its own block, else the last finished one if that began within 9 hours (one late post
    is fine, a feed that stopped is not). Same as kp_at while the switch is off."""
    if not kplast_on():
        return kp_at(h)
    return kp_at(h, 9)


def kp_at(h, back=None):
    """3-hour planetary Kp covering hour h, from NOAA SWPC's last-7-days feed (None if older or feed down).
    back: accept a block that began up to this many hours before h."""
    d = kp_feed()
    if not d:
        return None
    t = h.replace(tzinfo=None).isoformat()
    m = [x for x in d if x["time_tag"] <= t]
    if not m:
        return None
    age = (h.replace(tzinfo=None) - datetime.fromisoformat(m[-1]["time_tag"])).total_seconds() / 3600
    if (age > back) if back is not None else (age >= 3 if kplast_on() else age > 3):
        return None
    return float(m[-1]["Kp"]), m[-1]["time_tag"]


if __name__ == "__main__":
    if "--at" in sys.argv:
        h = datetime.strptime(sys.argv[sys.argv.index("--at") + 1], "%Y-%m-%dT%H").replace(tzinfo=timezone.utc)
    else:
        h = latest_hour()
    hours = [h - timedelta(hours=k) for k in (2, 1, 0)]
    print("scoring hour", h.strftime("%Y-%m-%d %H:00 UTC"), flush=True)
    P = pick_pairs(h) if ("--pick" in sys.argv or not PAIRS.exists()) else pd.read_csv(PAIRS)
    try:
        P = pd.concat([P, es_pairs()], ignore_index=True)
    except Exception as e:
        print("EarthScope pairs skipped:", e)
    (WORK / "rtk.conf").write_text(live_conf())
    for f in list(WORK.glob("*.pos")) + list(WORK.glob("*.o")):  # hourly runs: keep two days of work files
        if datetime.now().timestamp() - f.stat().st_mtime > 2 * 86400:
            f.unlink(missing_ok=True)
    try:
        navs = nav_files(h)
    except urllib.error.HTTPError as e:
        if e.code != 404 or not navwait_on():
            raise
        print(f"nav file for {h:%Y-%m-%d} not posted by NOAA yet: skipped, the site keeps the last hour", flush=True)
        sys.exit(0)
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(one, [(r, hours, navs) for r in P.itertuples()]))
    R = pd.DataFrame(res)
    R["hour_utc"] = h.strftime("%Y-%m-%d %H:00")
    kpn = None
    if fault1_on():
        k = kp_at(h, 3)          # up to the block before, as always here
        kpn = k[0] if k else None
    station_faults(R, kpn)
    R.to_csv(ROOT / "rtk_now.csv", index=False)
    print(R.status.value_counts().to_dict())
    print(R[["base", "rover", "km", "good", "fixed", "fixed_offset_cm", "status"]].round(2).to_string())

    try:                       # the site: one page with the live map, your-spot verdict and outlook (my_spot.py)
        import my_spot
        print("wrote", my_spot.write(R, h, kp_shown(h)))
    except Exception as e:
        print("site page failed:", e)
    try:                       # alerts for subscribed spots (written to out/alerts/outbox.jsonl; nothing is sent yet)
        try:
            import alerts      # PC only: not shipped to GitHub Actions, so the step is skipped there
        except ImportError:
            raise RuntimeError("not installed here, skipped")
        if my_spot.LAST is not None:
            for m in alerts.run(my_spot.LAST, datetime.now(timezone.utc).replace(tzinfo=None, minute=0, second=0, microsecond=0)):
                print("alert:", m["to"], m["kind"])
    except Exception as e:
        print("alerts step failed:", e)
    try:                       # per-state alert feeds (alert_feeds.py, 2026-12-17; switch HELIO_ALERTFEEDS, default off)
        import alert_feeds
        if alert_feeds.on() and my_spot.LAST is not None:
            for e in alert_feeds.run(my_spot.LAST):
                print("alert feed:", e["id"])
    except Exception as e:
        print("alert feeds failed:", type(e).__name__, e)
    try:                       # keep the hour for storm reports; write one after a Kp 7+ day
        import storm_auto
        k = kp_at(h)
        done = storm_auto.run(R, h, k[0] if k else None)
        if done:
            print("storm report written for", done)
    except Exception as e:
        print("storm report step failed:", e)
    try:                       # log extra space-weather inputs (GloTEC, 1-minute Kp) for testing later; on the PC
        if os.environ.get("GITHUB_ACTIONS"):      # only, so the logs build up in one place
            raise RuntimeError("skipped on GitHub Actions")
        import sky_extra
        print("sky_extra:", sky_extra.run())
    except Exception as e:
        print("sky_extra step failed:", e)
    try:                       # mend the hourly record: score up to 2 missed hours from NOAA's archive (backfill.py)
        import backfill
        print("backfill:", backfill.run(days=3, max_hours=2))
    except Exception as e:
        print("backfill step failed:", e)
    try:                       # the full-screen sky page (skylive.py, 2026-12-24; switch HELIO_SKYPAGE, default off)
        import skylive
        if skylive.on():
            print("sky page:", skylive.run())
    except Exception as e:
        print("sky page failed:", type(e).__name__, e)
