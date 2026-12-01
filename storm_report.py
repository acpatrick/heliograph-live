"""Storm-day report: where and for how long RTK failed, from the hourly pair results.
Usage: python gps/storm_report.py 2024-05-10 2024-05-11  ->  gps/out/storm-2024-05-10.html
Status per pair-hour (same as rtk_now): ok = fixed within 10 cm >= 80% of the hour,
degraded 50-80%, failing < 50%."""
import html, sys
from pathlib import Path
import numpy as np, pandas as pd, shapefile
sys.path.insert(0, str(Path(__file__).resolve().parent))
import usmap

ROOT = Path(__file__).resolve().parent
days = sys.argv[1:] or ["2024-05-10", "2024-05-11"]
H = pd.read_csv(ROOT / "rtk_v2_hours.csv")
if (ROOT / "rtk_now_history.csv").exists():      # the hourly job's own record, for storms after the batch data
    L = pd.read_csv(ROOT / "rtk_now_history.csv")
    H = pd.concat([H, L[~L.day.isin(set(H.day))]], ignore_index=True)
H = H[H.day.isin(days)].copy()
H["t"] = H.day.map({d: i for i, d in enumerate(days)}) * 24 + H.hour.astype(int)
H["status"] = np.where(H.n < 20, "nodata", np.where(H.good >= 0.8, "ok", np.where(H.good >= 0.5, "degraded", "failing")))
T = 24 * len(days)
STORM_KP = 5   # storm hours: Kp 5+ (G1 and up). Failures in quieter hours are station problems, not the sky

# ---- per pair summary
rows = []
for p, g in H.groupby("pair"):
    s = dict(zip(g.t, g.status))
    kpd = dict(zip(g.t, g.kp))
    fail = [t for t in range(T) if s.get(t) == "failing" and kpd.get(t, 0) >= STORM_KP]
    quiet = [t for t in range(T) if kpd.get(t, 9) < STORM_KP and s.get(t) != "nodata"]
    qfail = sum(s.get(t) == "failing" for t in quiet) / len(quiet) if quiet else 0
    run = best = 0
    for t in range(T):
        run = run + 1 if t in fail else 0
        best = max(best, run)
    rows.append({"pair": p, "lat": g.lat.iloc[0], "lon": g.lon.iloc[0], "fail_h": len(fail),
                 "deg_h": sum(v == "degraded" for v in s.values()), "longest": best, "qfail": qfail,
                 "first": min(fail) if fail else None, "s": s})
P = pd.DataFrame(rows).sort_values("lat", ascending=False).reset_index(drop=True)
N = len(P)
hit = int((P.fail_h > 0).sum())
by_t = H[(H.status != "nodata") & (H.kp >= STORM_KP)].groupby("t").status.apply(lambda s: (s == "failing").mean())
if by_t.empty:
    raise SystemExit(f"no hours with Kp {STORM_KP}+ on {days}: nothing to report")
worst_t = int(by_t.idxmax())
worst_share = by_t.max()
kp = H.groupby("t").kp.max()


def when(t):
    t = int(t)
    return f"{days[t // 24][5:].replace('-', '/')} {t % 24:02d}:00"


# ---- colors (dataviz reference palette, dark mode)
STATUS = {"ok": ("#0aac23", "Working"), "degraded": ("#fbb315", "Spotty"), "failing": ("#dc3c3d", "Failing"),
          "nodata": ("#383838", "No data")}
SEQ = ["#0f4a96", "#1757ac", "#2370cd", "#338ced", "#6aabf1", "#9dc8f7", "#cce3fd"]  # 0 h .. most hours (dark -> light on dark)
mx = max(int(P.fail_h.max()), 1)
seq = lambda h: SEQ[min(int(round(h / mx * (len(SEQ) - 1))), len(SEQ) - 1)]

# ---- map
W, MH = 860, 470
cx = np.cos(np.radians(38))
X = lambda lon: (lon + 125) * cx * W / (59 * cx)
Y = lambda lat: (50 - lat) * MH / 26
paths = []
for sr in shapefile.Reader(str(ROOT / "ref" / "states" / "cb_2023_us_state_20m.shp")).iterShapeRecords():
    if sr.record["STUSPS"] in ("AK", "HI", "PR"):
        continue
    pts, parts = sr.shape.points, list(sr.shape.parts) + [len(sr.shape.points)]
    d = "".join("M" + "L".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in pts[a:b]) + "Z" for a, b in zip(parts[:-1], parts[1:]))
    paths.append(f'<path d="{d}"/>')
dots = []
for r in P.sort_values("fail_h").itertuples():
    tip = (f"{r.pair.upper()}<br>{r.fail_h} storm hours failing<br>longest outage {r.longest} h"
           + (f"<br>also fails {r.qfail:.0%} of quiet hours (station problem?)" if r.qfail > 0.1 else "")
           + (f"<br>first failed {when(r.first)} UTC" if pd.notna(r.first) else ""))
    dots.append(f'<circle cx="{X(r.lon):.1f}" cy="{Y(r.lat):.1f}" r="7" fill="{seq(r.fail_h)}" '
                f'stroke="#090a0f" stroke-width="2" data-tip="{html.escape(tip)}"/>')
legend_seq = "".join(f'<span class="sw" style="background:{c}"></span>' for c in SEQ)

# ---- timeline
CW, RH, LW = 13, 11, 92
TW = LW + T * CW
kp_bars = []
for t in range(0, T, 3):
    v = float(kp.get(t, np.nan))
    if np.isnan(v):
        continue
    h = v / 9 * 40
    kp_bars.append(f'<rect x="{LW + t * CW + 1}" y="{44 - h:.1f}" width="{3 * CW - 2}" height="{h:.1f}" rx="2" '
                   f'fill="{"#dc3c3d" if v >= 7 else "#fbb315" if v >= 5 else "#3a4050"}" data-tip="Storm level {round(v)} of 9<br>{when(t)}-{(t + 3) % 24:02d}:00 UTC"/>')
cells = []
for i, r in P.iterrows():
    y = i * RH
    cells.append(f'<text x="{LW - 6}" y="{y + RH - 2}" class="lab">{r.pair.upper()}</text>')
    for t in range(T):
        st = r.s.get(t, "nodata")
        g = H[(H.pair == r.pair) & (H.t == t)].good
        pct = f"{g.iloc[0]:.0%} of the hour good" if len(g) else "no data"
        cells.append(f'<rect x="{LW + t * CW}" y="{y}" width="{CW - 2}" height="{RH - 2}" rx="1.5" fill="{STATUS[st][0]}" '
                     f'data-tip="{r.pair.upper()} {when(t)} UTC<br>{STATUS[st][1]}: {pct}"/>')
ticks = "".join(f'<text x="{LW + t * CW}" y="12" class="tick">{when(t)[6:] if t % 24 else when(t)}</text>'
                for t in range(0, T, 6))
legend_st = "".join(f'<span class="key"><span class="sw" style="background:{c}"></span>{l}</span>' for c, l in STATUS.values())

table = "".join(
    f"<tr><td>{r.pair.upper()}</td><td>{r.lat:.1f}, {r.lon:.1f}</td><td>{r.fail_h}</td><td>{r.deg_h}</td>"
    f"<td>{r.longest}</td><td>{when(r.first) if pd.notna(r.first) else '-'}</td><td>{f"{r.qfail:.0%}" if r.qfail > 0.1 else ""}</td></tr>"
    for r in P.sort_values("fail_h", ascending=False).itertuples())

def _pretty(ds):   # 'May 10-11, 2024' (or 'Mar 20, 2026')
    from datetime import date
    a, b = date.fromisoformat(ds[0]), date.fromisoformat(ds[-1])
    if a == b:
        return f"{a:%b} {a.day}, {a.year}"
    return f"{a:%b} {a.day}" + (f"-{b.day}" if a.month == b.month else f" to {b:%b} {b.day}") + f", {b.year}"


title = f"RTK during the storm of {_pretty(days)}"
page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="dark"><title>Heliograph: {title}</title>
<meta name="description" content="How RTK GPS held up across the US during the solar storm of {_pretty(days)}: {hit} of {N} test sites lost RTK, up to {worst_share:.0%} failing at once, with a map of where and for how long."><link rel="canonical" href="https://acpatrick.github.io/heliograph/storm-{days[0]}.html"><meta property="og:title" content="{title}"><meta property="og:image" content="https://acpatrick.github.io/heliograph/og.png"><link rel="alternate" type="application/rss+xml" title="Heliograph storm reports" href="feed.xml">
<style>{usmap.CSS}</style></head><body>
{usmap.BRAND}
<h1>{title}</h1>
<p class="sub">Where and for how long RTK GPS failed during this storm. Each dot is a test site: two of NOAA's own reference stations 10-30 km apart that we run RTK between, one as the base and one as the tractor. An hour counts as failing when the tractor held an accurate fix (within 10 cm) less than half the time. Times are UTC.</p>
<div class="nums">
<div class="num"><b>{hit} of {N}</b><span>test sites lost RTK for at least an hour of storm</span></div>
<div class="num"><b>{worst_share:.0%}</b><span>of test sites failing at the worst hour ({when(worst_t)} UTC)</span></div>
<div class="num"><b>{int(P[P.fail_h > 0].longest.median()) if hit else 0} h</b><span>typical longest outage, at test sites that failed</span></div>
<div class="num"><b>{round(kp.max())} of 9</b><span>peak storm level, on NOAA's Kp scale (storms start at 5)</span></div>
</div>
<h2>Hours each setup was failing during the storm</h2>
<div class="card"><svg viewBox="0 0 {W} {MH}" width="100%" style="max-width:{W}px"><g class="states">{''.join(paths)}</g>{''.join(dots)}</svg>
<div class="legend">0 h {legend_seq} {mx} h failing</div></div>
<h2>Hour by hour</h2>
<div class="card"><svg width="{TW}" height="50"><text x="{LW - 6}" y="30" class="lab">Storm level</text>{''.join(kp_bars)}</svg>
<svg width="{TW}" height="16">{ticks}</svg>
<svg width="{TW}" height="{N * RH}">{''.join(cells)}</svg>
<div class="legend">{legend_st}<span>Test sites sorted north to south. Red before the storm is usually a station problem, not the sky.</span></div></div>
<h2>Table</h2>
<details><summary>All {N} sites</summary><div class="card" style="margin-top:8px"><table>
<tr><th>Setup</th><th>Lat, lon</th><th>Storm hours failing</th><th>Hours degraded</th><th>Longest outage (h)</th><th>First failed (UTC)</th><th>Fails when quiet</th></tr>
{table}</table></div></details>
<div id="tip"></div>
<script>
const tip=document.getElementById('tip');
document.addEventListener('mousemove',e=>{{const t=e.target.closest('[data-tip]');
 if(!t){{tip.style.display='none';return}} tip.innerHTML=t.dataset.tip;tip.style.display='block';
 const x=Math.min(e.clientX+14,innerWidth-tip.offsetWidth-8);tip.style.left=x+'px';tip.style.top=(e.clientY+14)+'px'}});
</script></body></html>"""
out = ROOT / "out" / f"storm-{days[0]}.html"
out.write_text(page, encoding="utf-8")
print(out, f"| {hit}/{N} sites failed | worst {worst_share:.0%} at {when(worst_t)}")
