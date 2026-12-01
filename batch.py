"""Overnight batch: ROTI for every grid station on every test day.

Days: every day from 2024-01 to 2026-10 with max Kp >= 5 plus the day after, and
quiet control days. Output: gps/out2/YYYY-DDD.csv with 15-minute bins per station.
Resumable: finished days are skipped. Usage: python gps/batch.py [WORKERS]
"""
import gzip, random, sys, time, urllib.request
from datetime import date, timedelta
from multiprocessing import Pool
from pathlib import Path
import numpy as np
import hatanaka

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"; OUT = ROOT / "out2"
RAW.mkdir(exist_ok=True); OUT.mkdir(exist_ok=True)
F1, F2 = 1575.42e6, 1227.60e6
C = 299792458.0
K = 40.3e16 * (1 / F2**2 - 1 / F1**2)          # metres of L1-L2 per TECU


def parse(text):
    """Fast RINEX 2 reader: (epoch seconds, {prn: (L1, L2)} arrays) for GPS only."""
    lines = text.splitlines()
    types, i = [], 0
    while True:
        ln = lines[i]; i += 1
        lab = ln[60:].strip()
        if lab == "# / TYPES OF OBSERV":
            types += ln[6:60].split()
        elif lab == "END OF HEADER":
            break
    nt = len(types)
    i1, i2 = types.index("L1"), types.index("L2")
    per = (nt + 4) // 5
    times, rows = [], []
    n = len(lines)
    while i < n:
        ln = lines[i]
        if len(ln) < 32:
            i += 1; continue
        flag = ln[28:29]
        try:
            ns = int(ln[29:32])
        except ValueError:
            i += 1; continue
        if flag not in ("0", "1", " "):
            i += 1 + ns; continue            # event record: ns header lines follow
        yy, mo, dd, hh, mi = (int(ln[k:k + 3]) for k in (0, 3, 6, 9, 12))
        ss = float(ln[15:26])
        sats = ln[32:68]
        i += 1
        while len(sats) < 3 * ns:
            sats += lines[i][32:68]; i += 1
        t = (np.datetime64(f"{2000 + yy:04d}-{mo:02d}-{dd:02d}") - np.datetime64("1970-01-01")).astype(int) * 86400 \
            + hh * 3600 + mi * 60 + int(round(ss))
        for s in range(ns):
            sv = sats[3 * s:3 * s + 3]
            rec = "".join(lines[i + j].ljust(80) for j in range(per))
            i += per
            if sv[0] not in ("G", " "):
                continue
            a, b = rec[16 * i1:16 * i1 + 14].strip(), rec[16 * i2:16 * i2 + 14].strip()
            if a and b:
                rows.append((t, int(sv[1:]), float(a), float(b)))
        times.append(t)
    if not rows:
        return None
    r = np.array(rows)
    ut = np.unique(r[:, 0]).astype("int64")
    T = np.full((len(ut), 33), np.nan)
    ti = np.searchsorted(ut, r[:, 0].astype("int64"))
    T[ti, r[:, 1].astype(int)] = (r[:, 2] * C / F1 - r[:, 3] * C / F2) / K
    return ut, T


def roti(ut, tec):
    dt = np.diff(ut)[:, None] / 60.0
    rot = np.diff(tec, axis=0) / dt
    rot[dt[:, 0] > 0.6] = np.nan
    rot[np.abs(rot) > 10] = np.nan
    w = np.lib.stride_tricks.sliding_window_view(rot, 10, axis=0)       # (t-9, sv, 10)
    with np.errstate(all="ignore"):
        s = np.nanstd(w, axis=2)
    s[(~np.isnan(w)).sum(2) < 8] = np.nan
    return ut[10:], s


def station_day(args):
    st, y, doy = args
    name = f"{st}{doy:03d}0.{y % 100:02d}d.gz"
    p = RAW / name
    try:
        if not p.exists():
            url = f"https://noaa-cors-pds.s3.amazonaws.com/rinex/{y}/{doy:03d}/{st}/{name}"
            data = urllib.request.urlopen(url, timeout=120).read()
            p.write_bytes(data)
        text = hatanaka.decompress(gzip.decompress(p.read_bytes())).decode("ascii", "ignore")
        res = parse(text)
        if res is None:
            return []
        t, r = roti(*res)
    except Exception as e:
        return [f"#{st},{e.__class__.__name__}"]
    out = []
    b = (t % 86400) // 900
    for k in np.unique(b):
        v = r[b == k]
        ok = np.isfinite(v).any(0)
        if ok.sum() < 3:
            continue
        ps = np.nanmax(v[:, ok], axis=0)
        out.append(f"{st},{k / 4:.2f},{ok.sum()},{np.median(ps):.3f},{np.percentile(ps, 90):.3f},"
                   f"{(ps > 1).mean():.2f},{(ps > 0.5).mean():.2f}")
    return out


def days():
    kp = {}
    for line in open(ROOT / "ref" / "kp.txt"):
        if not line.startswith("#"):
            p = line.split()
            kp[date(int(p[0]), int(p[1]), int(p[2]))] = max(map(float, p[7:15]))
    span = [d for d in kp if date(2024, 1, 1) <= d <= date(2026, 11, 24)]   # was 10-31; extended 2026-11-29 for the county history
    storm = sorted({x for d in span if kp[d] >= 5 for x in (d, d + timedelta(1))}, key=lambda d: -kp[d])
    random.seed(7)
    quiet = random.sample([d for d in span if kp[d] <= 2.67 and d not in storm and d <= date(2026, 10, 31)], 60)   # same quiet days as before
    first = [date(2024, 5, 10), date(2024, 5, 11), date(2024, 10, 10), date(2024, 10, 11)]
    out = first + [d for d in storm if d not in first] + quiet
    return out, kp


if __name__ == "__main__":
    workers = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    sts = [l.split(",")[0] for l in (ROOT / "ref" / "stations.csv").read_text().splitlines()[1:]]
    todo, kp = days()
    print(len(todo), "days x", len(sts), "stations", flush=True)
    with Pool(workers) as pool:
        for d in todo:
            y, doy = d.year, d.timetuple().tm_yday
            f = OUT / f"{y}-{doy:03d}.csv"
            if f.exists():
                continue
            t0 = time.time()
            res = pool.map(station_day, [(s, y, doy) for s in sts])
            lines = [l for r in res for l in r]
            errs = sum(1 for l in lines if l.startswith("#"))
            f.write_text("station,utc_hour,nsat,roti_median,roti_p90,frac_over_1,frac_over_05\n"
                         + "\n".join(l for l in lines if not l.startswith("#")))
            print(d, f"kp {kp[d]}", f"{time.time() - t0:.0f}s", f"{errs} station errors", flush=True)
