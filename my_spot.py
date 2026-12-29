"""'Will RTK work at my spot?' page: type an address, town, county or ZIP (or lat, lon), use the phone's
location, or tap the map, and get the nearest test pairs' status in plain words, plus an outlook for today
and the next two days from NOAA's 3-day Kp forecast and our measured re-fix rates by storm level, and a
NASA CME watch.

Written by rtk_now.py every hour (out/my-spot.html). Standalone: python my_spot.py
ZIP, town and county centers come from the Census 2024 Gazetteer and are inside the page, so those never
leave the browser. Only a street address that isn't in those lists is looked up, through OpenStreetMap's
Nominatim (free, allows browser requests; credited on the page; one lookup per search, never as you type)."""
import html
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import usmap

LAST = None   # this hour's chance grid, set by write()

DL = ROOT / "ref" / "dl"
ZIPS = ROOT / "ref" / "zip_centers.csv"
PLACES = ROOT / "ref" / "place_centers.csv"
FORECAST = "https://services.swpc.noaa.gov/products/noaa-planetary-k-index-forecast.json"
# Same table as rtk_now.REFIX, from the live solver settings (rtk_refix.py --par, 10,356 cold starts, 2026-12-04):
# lowest Kp, level, back within 5 min, no fix in 15 min. Folded in 2026-12-12 (was HELIO_REFIX_PAR).
REFIX = [(0, "quiet", 0.68, 0.17), (4, "unsettled", 0.55, 0.30), (5, "minor to moderate storm", 0.46, 0.38),
         (7, "strong storm", 0.37, 0.46), (8, "severe storm", 0.35, 0.53)]
LOWER48 = lambda la, lo: la.between(24, 50) & lo.between(-125, -66)


def zip_centers():
    """ZIP -> (lat, lon), lower 48 only, 2 decimals (~1 km). Cached as a small CSV."""
    if not ZIPS.exists():
        z = pd.read_csv(DL / "2024_Gaz_zcta_national.txt", sep="\t", dtype={"GEOID": str})
        z.columns = [c.strip() for c in z.columns]
        z = z[LOWER48(z.INTPTLAT, z.INTPTLONG)]
        z[["GEOID", "INTPTLAT", "INTPTLONG"]].round(2).to_csv(ZIPS, index=False, header=["zip", "lat", "lon"])
    return pd.read_csv(ZIPS, dtype={"zip": str})


def place_centers():
    """Towns, cities and counties of the lower 48 -> (name, state, lat, lon). Census suffixes like 'city' or
    'CDP' are dropped from town names; counties keep 'County' / 'Parish' so 'Story County, IA' finds them."""
    if not PLACES.exists():
        rows = []
        for f, county in (("2024_Gaz_place_national.txt", False), ("2024_Gaz_counties_national.txt", True)):
            p = pd.read_csv(DL / f, sep="\t", dtype=str, encoding="latin-1")
            p.columns = [c.strip() for c in p.columns]
            p["lat"], p["lon"] = p.INTPTLAT.astype(float), p.INTPTLONG.astype(float)
            p = p[LOWER48(p.lat, p.lon)]
            for r in p.itertuples():
                n = r.NAME.strip()
                if not county or n.endswith(" city"):
                    n = re.sub(r" \(balance\)$", "", n)
                    n = re.sub(r" (metropolitan|consolidated|unified) government$| urban county$", "", n)
                    n = re.sub(r" (city|town|village|borough|CDP|municipality|plantation|township)$", "", n)
                rows.append((n.replace("|", " ").replace(";", " "), r.USPS, round(r.lat, 3), round(r.lon, 3)))
        pd.DataFrame(rows, columns=["name", "st", "lat", "lon"]).drop_duplicates(["name", "st"]).to_csv(PLACES, index=False)
    return pd.read_csv(PLACES, keep_default_na=False)


def forecast():
    """NOAA SWPC 3-hour Kp: observed, estimated and predicted rows for about 10 days around now."""
    try:
        d = requests.get(FORECAST, timeout=30).json()
        return [{"t": x["time_tag"] + "Z", "kp": float(x["kp"]), "kind": x["observed"]} for x in d]
    except Exception:
        return []


def cme_watch():
    """NASA DONKI WSA-Enlil runs from the last 7 days: CMEs predicted to reach Earth. Keeps the newest run per CME
    (or group), arrivals from 12 h ago onward. Tested in rtk_outlook_test.py: a direct hit is a real but noisy storm
    watch; a glancing blow was no worse than a normal day. Returns None if NASA can't be reached."""
    key = ROOT / "secrets" / "nasa_api_key.txt"      # on GitHub Actions: the NASA_API_KEY secret
    key = os.environ.get("NASA_API_KEY") or (key.read_text().strip() if key.exists() else "DEMO_KEY")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        r = requests.get("https://api.nasa.gov/DONKI/WSAEnlilSimulations", timeout=30,
                         params={"startDate": (now - timedelta(days=7)).date().isoformat(),
                                 "endDate": now.date().isoformat(), "api_key": key})
        r.raise_for_status()
        sims = r.json() or []
    except Exception as e:
        print("CME watch failed:", e)
        return None
    best = {}
    for x in sims:
        t = x.get("estimatedShockArrivalTime")
        if not t:
            continue
        ids = tuple(sorted(c.get("CMEID", "") for c in x.get("cmeInputs", [])))
        done = x.get("modelCompletionTime", "")
        if ids not in best or done > best[ids]["done"]:
            best[ids] = {"done": done, "arrival": t.replace("Z", "") + "Z", "direct": not x.get("isEarthGB"),
                         "speed": max([c.get("speed") or 0 for c in x.get("cmeInputs", [])] or [0])}
    keep = [b for b in best.values()
            if datetime.fromisoformat(b["arrival"][:-1]) > now - timedelta(hours=12)]
    return sorted(keep, key=lambda b: b["arrival"])


# Lighter page (2026-12-28). The redesign (12-23) reads only the turbulence numbers ("g"), but the page still carried the
# old map's picture of them: about half of its download. OFF-SWITCH, default off: HELIO_SLIMTURB=1 (cloud) or
# ref/slimturb.flag (PC).
def slimturb_on():
    return os.environ.get("HELIO_SLIMTURB") == "1" or (ROOT / "ref" / "slimturb.flag").exists()


def turbulence(c):
    """The purple layer: last hour's turbulence readings (reused from the chance grid, no second download) as a
    PNG for the web map, plus a coarse grid for the hover text. Web maps stretch latitude (Web Mercator), so the
    rows are resampled from even latitude to even map height or the shading would sit too far south."""
    import base64
    import numpy as np
    import turb_live
    if not c or not c.get("turb") or len(c["turb"]) < 100:
        return None
    G = pd.DataFrame(c["turb"], columns=["lat", "lon", "o05"])
    F = turb_live.field(G)
    T = turb_live
    q = np.where(np.isnan(F), 255, np.clip(np.round(F * 100), 0, 100)).astype("u1")
    slim = {"rows": int(F.shape[0]), "cols": int(F.shape[1]), "lat1": T.LAT1, "lon0": T.LON0, "step": T.STEP,
            "g": base64.b64encode(q.tobytes()).decode(), "n": len(G)}
    if slimturb_on():
        return slim
    merc = lambda la: np.log(np.tan(np.pi / 4 + np.radians(la) / 2))
    H = F.shape[0] * 2
    lat = np.degrees(2 * np.arctan(np.exp(np.linspace(merc(T.LAT1), merc(T.LAT0), H))) - np.pi / 2)
    Fm = F[np.clip(((T.LAT1 - lat) / T.STEP).astype(int), 0, F.shape[0] - 1)]
    ramp = ",".join(f"rgba{r[1][:3] + (round(max(r[1][3], 25) / 255, 2),)} {r[0] * 100 / T.RAMP[-1][0]:.0f}%" for r in T.RAMP)
    return {"png": base64.b64encode(T.png(Fm, F.shape[1] * 2, H)).decode(), "bounds": [[T.LAT0, T.LON0], [T.LAT1, T.LON1]],
            "ramp": ramp, **slim}


# Map dot latitudes (2026-12-15). NOAA pairs carry the midpoint of their stations' geocentric latitudes
# (ref/all_stations.csv, from stations.py), which puts their dots 18-21 km south of the stations; EarthScope pairs
# (ref/es_pairs.csv) are already geodetic. Display only: the chance grid, scorecard and record keep the old
# numbers the models were trained on. OFF-SWITCH, default off: HELIO_DOTLAT=1 (cloud) or ref/dotlat.flag (PC).
def dotlat_on():
    return os.environ.get("HELIO_DOTLAT") == "1" or (ROOT / "ref" / "dotlat.flag").exists()


_GEODETIC = None


def dot_lat(pair, lat):
    """Where to draw pair 'base-rover' (any case): its geodetic latitude with the switch on, else lat as given."""
    import numpy as np
    global _GEODETIC
    if not dotlat_on() or pd.isna(lat):
        return lat
    if _GEODETIC is None:
        es = ROOT / "ref" / "es_pairs.csv"
        E = pd.read_csv(es) if es.exists() else pd.DataFrame(columns=["base", "rover"])
        _GEODETIC = set((E.base.astype(str) + "-" + E.rover.astype(str)).str.lower())
    if str(pair).lower() in _GEODETIC:
        return lat
    return float(np.degrees(np.arctan(np.tan(np.radians(lat)) / (1 - 6.69437999014e-3))))


REDIRECT = ('<!doctype html><meta charset="utf-8"><title>Heliograph</title>'
            '<script>location.replace("index.html" + location.search + location.hash)</script>'
            '<a href="index.html">Heliograph</a>')


def write(R, h, kp_now=None):
    """The whole site in one page (out/index.html): live map, your-spot verdict, 3-day outlook. R: rtk_now result
    table; h: the scored hour (UTC); kp_now: (Kp, time) or None. The old page names forward to it."""
    z = zip_centers()
    pl = place_centers()
    pairs = [{"name": f"{r.base.upper()}-{r.rover.upper()}", "lat": round(dot_lat(f"{r.base}-{r.rover}", r.lat), 3),
              "lon": round(r.lon, 3),
              "km": None if pd.isna(getattr(r, "km", None)) else round(float(r.km), 1),
              "status": r.status, "good": None if pd.isna(getattr(r, "good", None)) else round(float(r.good), 2),
              # an hour older than the rest (late NOAA hour, rtk_now.lag1_on; EarthScope too)
              **({"lag": 1} if getattr(r, "hour_lag", None) == 1 else {})}
             for r in R.itertuples()]
    t0 = h + timedelta(minutes=45)
    data = {"pairs": pairs, "asof": t0.strftime("%Y-%m-%dT%H:%MZ"), "kp": kp_now[0] if kp_now else None,
            "forecast": forecast(), "cme": cme_watch(), "refix": REFIX,
            "colors": {k: v[0] for k, v in usmap.STATUS.items()}, "names": {k: v[1] for k, v in usmap.STATUS.items()},
            "zips": ";".join(f"{a}:{b:.2f},{c:.2f}" for a, b, c in z.itertuples(index=False)),
            "places": ";".join(f"{n}|{s}|{a}|{b}" for n, s, a, b in pl.itertuples(index=False)), "turb": None}
    c = None
    try:   # the tested chance (rtk_model.py) on a 25 km grid; the page falls back to the plain rules without it
        import base64
        import rtk_live
        c = rtk_live.chances(R)
        global LAST
        LAST = c                      # the alerts step (rtk_now.py) reuses this hour's grid
        data["chance"] = {"grid": c["grid"], "p0": base64.b64encode(c["p0"].tobytes()).decode(),
                          "p2": base64.b64encode(c["p2"].tobytes()).decode(), "made": c["D"].strftime("%Y-%m-%dT%H:%MZ"),
                          "wind": c["wind"], "kp": c["kp"], "floor": c["floor"]}
        data["turb"] = turbulence(c)
        if c.get("base"):   # only with basedist.py's switch on (default off): the "how far is your base?" box
            try:
                import basedist
                (ROOT / "out").mkdir(exist_ok=True)
                data["basedist"] = basedist.write(c, h, ROOT / "out")
            except Exception as e:
                print("base distance file failed:", type(e).__name__, e)
    except Exception as e:
        print("chance grid or turbulence failed:", e)
    try:   # public scorecard (scorecard.py, 2026-12-07; switch HELIO_SCORECARD / ref/scorecard.flag, default off)
        import scorecard
        if scorecard.on():
            if c is not None:
                print("scorecard: logged", scorecard.log(c, R, h), "pairs")
            data["score"] = scorecard.summary()
    except Exception as e:
        print("scorecard failed:", e)
    gps = None
    try:   # GPS satellite outage notices (gpssats.py, 2026-12-07; switch HELIO_NANU / ref/nanu.flag, default off)
        import gpssats
        if gpssats.on():
            gps = data["gps"] = gpssats.status()       # None if NAVCEN and CelesTrak both fail: the page leaves it out
    except Exception as e:
        print("GPS satellite notices failed:", e)
    try:   # 4-week storm calendar (outlook27.py, 2026-12-17; switch HELIO_CAL27 / ref/cal27.flag, default off)
        import outlook27
        if outlook27.on():
            data["cal27"] = outlook27.page_data()
    except ImportError:          # a code export without outlook27.py
        pass
    except Exception as e:
        print("4-week calendar failed:", type(e).__name__, e)
    rp = False
    try:   # the 48 h replay (replay.py, 2026-12-14; switch HELIO_REPLAY / ref/replay.flag, default off)
        import replay
        rp = replay.on()
    except ImportError:          # a code export without replay.py
        pass
    try:   # map redesign data (skymap.py, 2026-12-10; switches HELIO_SKYMAP / ref/skymap.flag and HELIO_GRIDLOG /
        import skymap   # ref/gridlog.flag, both default off): sky, aurora edge, 48 h strip; hourly chance grids kept
        extra = skymap.page_data(R, h) if skymap.on() else {}
        if skymap.gridlog_on() and c is not None:   # with the replay on, the grid log keeps this run's sky map too
            print("grid log:", skymap.log_grid(c, h, extra.get("sky") if rp else None, extra.get("aurora")), "hours kept")
        data.update(extra)
    except Exception as e:
        print("sky map data failed:", e)
    if rp:
        try:
            data["replay"] = replay.build(R, h)
            print("replay:", data["replay"])
        except Exception as e:
            print("replay failed:", type(e).__name__, e)
    out = ROOT / "out"
    out.mkdir(exist_ok=True)
    # Speed (2026-11-30): the town and ZIP lists (1.6 MB) live in lookup.json, fetched only when someone searches and
    # cached by the browser across hourly updates. A template that still reads D.zips gets them inline.
    look = json.dumps({"zips": data["zips"], "places": data["places"]}, separators=(",", ":"))
    lj = out / "lookup.json"
    if not lj.exists() or lj.read_text(encoding="utf-8") != look:
        lj.write_text(look, encoding="utf-8")
    full = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    lite = json.dumps({k: v for k, v in data.items() if k not in ("zips", "places")}, separators=(",", ":")).replace("</", "<\\/")
    fill = lambda tpl: tpl.replace("{{FONTS}}", usmap.FONT_CSS).replace("{{DATA}}", full if "D.zips" in tpl else lite)
    # Release rule (user, 2026-11-30): the live page is built only from site_page.html, the approved design.
    # Design work happens in site_page_next.html, which is built with the same data to out/preview/ (hidden from
    # search engines, links point back to the live site) so it can be checked on a phone. Ship = promote_design.py.
    (out / "index.html").write_text(fill((ROOT / "site_page.html").read_text(encoding="utf-8")), encoding="utf-8")
    nxt, prev = ROOT / "site_page_next.html", out / "preview"
    if nxt.exists():
        prev.mkdir(exist_ok=True)
        page = fill(nxt.read_text(encoding="utf-8")).replace(
            "<head>", '<head><meta name="robots" content="noindex"><base href="../">', 1)
        if "basedist" in data:   # the preview carries its own copy: the live site has none until the switch is on there
            import shutil
            shutil.copyfile(out / "basedist.json", prev / "basedist.json")
            page = page.replace('"url":"basedist.json', '"url":"preview/basedist.json', 1)
        (prev / "index.html").write_text(page, encoding="utf-8")
    elif prev.exists():
        import shutil
        shutil.rmtree(prev)
    for old in ("rtk-now.html", "my-spot.html"):
        (out / old).write_text(REDIRECT, encoding="utf-8")
    try:                       # preview card, status badge and status.json for others to share and embed (share.py)
        import share
        share.write(R, h, kp_now, chance=c, gps=gps)
    except Exception as e:
        print("share files failed:", e)
    return out / "index.html"


if __name__ == "__main__":
    import rtk_now
    R = pd.read_csv(ROOT / "rtk_now.csv")
    h = datetime.strptime(R.hour_utc.iloc[0], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
    print("wrote", write(R, h, rtk_now.kp_shown(h)))
