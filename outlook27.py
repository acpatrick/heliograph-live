"""Four-week storm calendar from NOAA's 27-day outlook (2026-12-17; tested in outlook27_test.py).

NOAA's Twenty-seven Day Outlook (issued each Monday, about 02:30 UTC) predicts daily Ap and largest Kp for 27 days,
mostly from coronal holes that come back as the Sun turns. The page shows, for each day left in the current issue,
the chance of a storm day (max Kp 5+), from a logistic fit on 843 past outlooks (2010-2026) plus what the Sun did
27 and 54 days earlier and the last year's storm-day rate (the test's "noaa+"). Held out by year it beat
climatology and plain recurrence at every lead band, and its chances are calibrated. Honest size: on a flagged day
(chance FLAG+) RTK trouble at a site is only about a third more likely than usual (see the check in the model file).

Inputs each week: services.swpc.noaa.gov/text/27-day-outlook.txt (~2 KB) and GFZ Potsdam's Kp (CC BY 4.0, already
credited on the site) for the 400 days before the issue (~110 KB). If GFZ fails, the outlook-only fit ("noaa") is
used. The result is kept in the site's data/cal27.json (publish.py copies it while the switch is on) and reused by
every run until NOAA issues a new outlook, so GFZ is asked about once a week.

OFF-SWITCH, default off: HELIO_CAL27=1 (cloud workflow) or ref/cal27.flag (PC).
    outlook27.page_data()       the page's "cal27" block (or None), from my_spot.write
    python outlook27.py --fit   refit ref/outlook27_model.json from ref/fcst/outlook27.csv and ref/kp.txt,
                                with a held-out-by-year check of the flag rule (needs scikit-learn)
    python outlook27.py         print this week's calendar; writes nothing"""
import json
import math
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODEL = ROOT / "ref" / "outlook27_model.json"
NAME = "cal27.json"
URL = "https://services.swpc.noaa.gov/text/27-day-outlook.txt"
GFZ = "https://kp.gfz-potsdam.de/app/json/"
FLAG = 0.15            # "storm more likely": about twice the usual 8% chance of a storm day
BANDS = [("1-7", 0, 7), ("8-14", 8, 14), ("15-26", 15, 30)]   # lead 0 (issue day) uses the 1-7 fit


def on():
    return os.environ.get("HELIO_CAL27") == "1" or (ROOT / "ref" / "cal27.flag").exists()


def band(lead):
    return next(b for b, lo, hi in BANDS if lo <= lead <= hi)


def feats(ap, kp, rec27=None, rec54=None, recent=None):
    """Inputs, same order as the fit. noaa: the outlook's own numbers; noaa+ adds recurrence and the recent rate."""
    noaa = [math.log1p(ap), float(kp >= 5), float(kp)]
    if rec27 is None or rec54 is None or recent is None:
        return noaa, None
    return noaa, noaa + [float(rec27 >= 5), float(rec27), float(rec54 >= 5), math.log(recent + 0.01)]


def chance(m, x):
    z = m["b0"] + sum(w * v for w, v in zip(m["w"], x))
    return 1 / (1 + math.exp(-z))


# --- live --------------------------------------------------------------------------------------------------
def fetch_outlook(text=None):
    """(issue date, [(day, ap, kp)]) from NOAA's 27DO text."""
    if text is None:
        import requests
        text = requests.get(URL, timeout=30).text
    rows = []
    for line in text.splitlines():
        m = re.match(r"\s*(\d{4}) ([A-Z][a-z]{2}) (\d{2})\s+(\d+)\s+(\d+)\s+(\d+)\s*$", line)
        if m:
            d = datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%Y %b %d").date()
            rows.append((d, int(m.group(5)), int(m.group(6))))
    if len(rows) < 20:
        raise ValueError(f"27-day outlook: only {len(rows)} rows")
    return rows[0][0], rows


def daily_kp(start, end):
    """{date: max Kp} from GFZ for start..end (UTC days); days with any missing block left out."""
    import requests
    j = requests.get(GFZ, params={"start": f"{start}T00:00:00Z", "end": f"{end}T23:59:59Z", "index": "Kp"},
                     timeout=60).json()
    by = {}
    for t, k in zip(j["datetime"], j["Kp"]):
        if k is None or k < 0:
            continue
        d = date.fromisoformat(t[:10])
        by.setdefault(d, []).append(k)
    return {d: max(v) for d, v in by.items() if len(v) == 8}


def build(issued, rows, kp=None):
    M = json.loads(MODEL.read_text())
    recent = None
    if kp:
        yr = [kp[issued - timedelta(days=i)] for i in range(1, 366) if issued - timedelta(days=i) in kp]
        recent = sum(k >= 5 for k in yr) / len(yr) if len(yr) >= 300 else None
    days, used = [], set()
    for d, ap, k in rows:
        lead = (d - issued).days
        r27 = kp.get(d - timedelta(days=27)) if kp else None
        r54 = kp.get(d - timedelta(days=54)) if kp else None
        xn, xp = feats(ap, k, r27, r54, recent)
        fit = M["bands"][band(lead)]
        if xp is not None:
            p, how = chance(fit["noaa+"], xp), "noaa+"
        else:
            p, how = chance(fit["noaa"], xn), "noaa"
        used.add(how)
        days.append([d.isoformat(), round(p, 3)])
    return {"issued": issued.isoformat(), "days": days, "flag": FLAG, "base": M["base"],
            "how": "+".join(sorted(used)), "made": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
            "model": M["made"]}


def page_data():
    """This week's calendar for the page. Reuses the kept copy (site data/ or out/) while NOAA's issue is the same."""
    issued, rows = fetch_outlook()
    M = json.loads(MODEL.read_text())
    try:
        from publish import SITE
        kept = [SITE / "data" / NAME, ROOT / "out" / NAME]
    except Exception:  # noqa: BLE001
        kept = [ROOT / "out" / NAME]
    for f in kept:
        try:
            old = json.loads(f.read_text())
            if old.get("issued") == issued.isoformat() and old.get("model") == M["made"] and "noaa+" in old.get("how", ""):
                res = old
                break
        except (OSError, ValueError):
            continue
    else:
        try:
            kp = daily_kp(issued - timedelta(days=400), issued - timedelta(days=1))
        except Exception as e:  # noqa: BLE001  outlook-only chances are still tested and honest
            print("cal27: GFZ Kp failed, outlook-only fit:", type(e).__name__, e)
            kp = None
        res = build(issued, rows, kp)
    (ROOT / "out").mkdir(exist_ok=True)
    (ROOT / "out" / NAME).write_text(json.dumps(res, separators=(",", ":")), encoding="utf-8")
    return res


# --- fit ---------------------------------------------------------------------------------------------------
def fit():
    import numpy as np
    import pandas as pd
    from sklearn.linear_model import LogisticRegression
    kpd = {}
    for line in open(ROOT / "ref" / "kp.txt"):
        if line.startswith("#"):
            continue
        p = line.split()
        v = [float(x) for x in p[7:15]]
        if int(p[0]) >= 2008 and min(v) >= 0:
            kpd[date(int(p[0]), int(p[1]), int(p[2]))] = max(v)
    fc = pd.read_csv(ROOT / "ref" / "fcst" / "outlook27.csv")
    fc["issued"] = pd.to_datetime(fc.issued).dt.date
    fc["target"] = pd.to_datetime(fc.target).dt.date
    fc["lead"] = [(t - i).days for t, i in zip(fc.target, fc.issued)]
    fc = fc[(fc.lead >= 1) & (fc.lead <= 26)].copy()
    storm = {d: float(k >= 5) for d, k in kpd.items()}
    rec_rate = {}
    for i in sorted(set(fc.issued)):
        yr = [storm[i - timedelta(days=j)] for j in range(1, 366) if i - timedelta(days=j) in storm]
        rec_rate[i] = sum(yr) / len(yr) if len(yr) >= 300 else None
    rows = []
    for r in fc.itertuples():
        y = kpd.get(r.target)
        r27, r54 = kpd.get(r.target - timedelta(days=27)), kpd.get(r.target - timedelta(days=54))
        if y is None or r27 is None or r54 is None or rec_rate[r.issued] is None:
            continue
        xn, xp = feats(r.ap, r.kp, r27, r54, rec_rate[r.issued])
        rows.append({"band": band(r.lead), "year": r.issued.year, "y": float(y >= 5), "kpmax": y, "xn": xn, "xp": xp})
    D = pd.DataFrame(rows)
    M = {"made": date.today().isoformat(), "rows": len(D), "base": round(float(D.y.mean()), 4),
         "years": f"{D.year.min()}-{D.year.max()}", "bands": {}}
    held = np.full(len(D), np.nan)
    for b, _, _ in BANDS:
        m = (D.band == b).values
        M["bands"][b] = {}
        for k, col in (("noaa", "xn"), ("noaa+", "xp")):
            X, y = np.array(D[col][m].tolist()), D.y.values[m]
            lr = LogisticRegression(C=1.0, max_iter=2000).fit(X, y)
            M["bands"][b][k] = {"b0": float(lr.intercept_[0]), "w": [float(w) for w in lr.coef_[0]]}
        for yr in D.year.unique():      # held out by year, for the flag check below (same as outlook27_test.py)
            tr, te = m & (D.year != yr).values, m & (D.year == yr).values
            lr = LogisticRegression(C=1.0, max_iter=2000).fit(np.array(D.xp[tr].tolist()), D.y.values[tr])
            held[te] = lr.predict_proba(np.array(D.xp[te].tolist()))[:, 1]
    # what a flagged day means, held out: storm share, and RTK trouble at a site from the pair record's rates
    # by the day's max Kp (rtk_v2par_all5_hours.csv: 3+ bad working hours, local 7-19, 41 pairs, 299 days)
    cuts = [-1, 3.9, 4.9, 5.9, 6.9, 9]
    pr = pd.read_csv(ROOT / "rtk_v2par_all5_hours.csv")
    pr["day"] = pd.to_datetime(pr.day).dt.date
    pr["c"] = pd.cut(pr.day.map(kpd), cuts, labels=False)
    lst = (pr.hour + pr.lon / 15) % 24
    w = pr[(lst >= 7) & (lst < 19)]
    rough = w.groupby(["c", "pair", "day"]).bad.sum().ge(3).groupby(level=0).mean()
    D["c"] = pd.cut(D.kpmax, cuts, labels=False)
    flag = held >= FLAG
    site = lambda s: float((D.c[s].value_counts(normalize=True) * rough).sum())
    M["check"] = {"flag": FLAG, "flagged_share": round(float(flag.mean()), 4),
                  "storm_if_flagged": round(float(D.y[flag].mean()), 4), "storm_if_not": round(float(D.y[~flag].mean()), 4),
                  "storm_days_caught": round(float(D.y[flag].sum() / D.y.sum()), 4),
                  "strong_if_flagged": round(float((D.kpmax[flag] >= 7).mean()), 4),
                  "strong_all": round(float((D.kpmax >= 7).mean()), 4),
                  "site_rough_if_flagged": round(site(flag), 4), "site_rough_all": round(site(np.ones(len(D), bool)), 4),
                  "site_rough_if_not": round(site(~flag), 4)}
    MODEL.write_text(json.dumps(M, indent=1), encoding="utf-8")
    print(json.dumps(M["check"], indent=1))
    print("wrote", MODEL.name, "from", M["rows"], "rows,", M["years"])


if __name__ == "__main__":
    if "--fit" in sys.argv:
        fit()
    else:
        iss, rs = fetch_outlook()
        try:
            k = daily_kp(iss - timedelta(days=400), iss - timedelta(days=1))
        except Exception as e:  # noqa: BLE001
            print("GFZ failed:", e)
            k = None
        res = build(iss, rs, k)
        print("issued", res["issued"], "using", res["how"])
        for d, p in res["days"]:
            print(f"  {d}  {p:5.1%}  {'STORM MORE LIKELY' if p >= FLAG else ''}")
