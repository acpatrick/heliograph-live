"""Storm alerts as one Atom feed per state (2026-12-17). No mail server, no sign-up list, no personal data: anyone
who wants alerts adds feeds/XX.xml to a feed reader (or an app that turns feeds into phone notices).

Rules, per state (lower 48 plus DC), from each run's chance grid (rtk_live.chances, the same one the map shows):
  - "Trouble likely" when at least SHARE (10%) of the state's land is at a chance of WAIT (40%) or more, the map's
    "Wait" level. A share, not one cell, so a lone hot cell at a state's edge doesn't send an alert.
  - "Back to normal" once the state has been calm (under SHARE of it at GOOD, 15%, or more) for CLEAR_H hours.
  - At most one trouble entry per GAP_H hours, so a state bouncing around the line doesn't flood the feed.
Runs every 15 min on the cloud; the calm clock counts real time, so the cadence doesn't matter.

State between runs: alert_feeds.json, carried in the site's data/ like the hourly record (read from the site
clone at publish.SITE, which the cloud and the PC backup both bring up to date before the job runs).
Each feed starts with a "following" entry, so a reader shows the feed working on a quiet week.

OFF-SWITCH, default off: HELIO_ALERTFEEDS=1 (cloud workflow) or ref/alertfeeds.flag (PC).
    alert_feeds.run(chance)                      from rtk_now.py, after the site page (my_spot.LAST)
    python alert_feeds.py --replay FILE [FILE]   replay pages (out/replay-*.html) or grid_history.csv, prints
                                                 what each state's feed would have said; writes nothing"""
import base64
import json
import os
import re
import sys
import zlib
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
NAME = "alert_feeds.json"
URL = "https://acpatrick.github.io/heliograph/"
WAIT, GOOD, SHARE, GAP_H, CLEAR_H, KEEP = 40, 15, 0.10, 3, 2, 30


def on():
    return os.environ.get("HELIO_ALERTFEEDS") == "1" or (ROOT / "ref" / "alertfeeds.flag").exists()


@lru_cache(None)
def _states():
    """[(abbr, name, (lat, lon) inside the state)] for the lower 48 and DC."""
    import shapefile
    from shapely.geometry import shape
    out = []
    for s in shapefile.Reader(str(ROOT / "ref" / "states" / "cb_2023_us_state_20m.shp")).iterShapeRecords():
        if s.record["STUSPS"] in ("AK", "HI", "PR"):
            continue
        g = shape(s.shape.__geo_interface__)
        p = g.representative_point()
        name = "Washington, DC" if s.record["STUSPS"] == "DC" else s.record["NAME"]
        out.append((s.record["STUSPS"], name, g, (p.y, p.x)))
    return sorted(out, key=lambda x: x[0])


@lru_cache(None)
def _cells(lat0, lon0, step, rows, cols):
    """{abbr: flat indexes of the grid cells inside that state}. A state too small for any cell centre (DC) gets
    the cell nearest its inside point."""
    from shapely import contains_xy
    LA, LO = np.meshgrid(lat0 + step * np.arange(rows), lon0 + step * np.arange(cols), indexing="ij")
    cells = {}
    for ab, _, g, (y, x) in _states():
        idx = np.flatnonzero(contains_xy(g, LO.ravel(), LA.ravel()))
        if not len(idx):
            r, c = int(round((y - lat0) / step)), int(round((x - lon0) / step))
            idx = np.array([r * cols + c]) if 0 <= r < rows and 0 <= c < cols else idx
        cells[ab] = idx
    return cells


def _look(grid, p0, p2):
    """{abbr: numbers for one state} from one run's grids (uint8, 255 = no value)."""
    g = grid
    cells = _cells(g["lat0"], g["lon0"], g["step"], g["rows"], g["cols"])
    a0, a2 = p0.ravel(), (p2.ravel() if p2 is not None else None)
    res = {}
    for ab, idx in cells.items():
        v = a0[idx]
        v = v[v != 255].astype(int)
        if not len(v):
            continue
        k = idx[a0[idx] != 255][int(np.argmax(v))]
        w = None
        if a2 is not None:
            v2 = a2[idx]
            v2 = v2[v2 != 255].astype(int)
            w = round(float((v2 >= WAIT).mean()), 2) if len(v2) else None
        res[ab] = {"wait": round(float((v >= WAIT).mean()), 2), "slow": round(float((v >= GOOD).mean()), 2),
                   "max": int(v.max()), "at": (round(g["lat0"] + g["step"] * (k // g["cols"]), 2),
                                                round(g["lon0"] + g["step"] * (k % g["cols"]), 2)), "wait2": w}
    return res


def _pct(x, of):
    """'About 35% of Virginia', or 'Nearly all of Virginia' from 95% up."""
    return f"nearly all of {of}" if x >= 0.95 else f"about {round(100 * x)}% of {of}"


def step(st, ab, name, x, t):
    """One run for one state. st: that state's saved dict (changed in place). Returns a new entry or None."""
    last = datetime.fromisoformat(st["last_trouble"]) if st.get("last_trouble") else None
    calm = x["slow"] < SHARE
    if calm:
        st.setdefault("calm_since", t.isoformat())
    else:
        st.pop("calm_since", None)
    e = None
    if not st.get("alerted") and x["wait"] >= SHARE and (last is None or t - last >= timedelta(hours=GAP_H)):
        lat, lon = x["at"]
        later = ""
        if x["wait2"] is not None:
            later = (f" In about 2 hours the model expects {_pct(x['wait2'], 'the state')} at that level."
                     if x["wait2"] >= 0.01 else " The model expects it to ease within about 2 hours.")
        e = {"kind": "trouble", "title": f"RTK trouble likely in parts of {name}",
             "text": (f"{_pct(x['wait'], name)[0].upper()}{_pct(x['wait'], name)[1:]} is at a 40% or higher chance of RTK trouble right now "
                      f"(highest {x['max']}%).{later} If a job needs centimeter accuracy, wait if you can. "
                      "Open the map to check your own spot. This feed will say when it is back to normal."),
             "link": f"{URL}#{lat},{lon}"}
        st.update(alerted=True, last_trouble=t.isoformat())
    elif st.get("alerted") and calm and t - datetime.fromisoformat(st["calm_since"]) >= timedelta(hours=CLEAR_H):
        e = {"kind": "clear", "title": f"RTK back to normal in {name}",
             "text": (f"Conditions across {name} have been back to normal for {CLEAR_H} hours "
                      f"(highest chance now {x['max']}%)."), "link": URL}
        st["alerted"] = False
    if e:
        e.update(id=f"{ab.lower()}-{t:%Y%m%dT%H%MZ}-{e['kind']}", time=t.strftime("%Y-%m-%dT%H:%M:%SZ"))
    return e


def _atom(ab, name, entries):
    self_url = f"{URL}feeds/{ab.lower()}.xml"
    upd = entries[0]["time"] if entries else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    items = "".join(f'<entry><title>{escape(e["title"])}</title><id>tag:acpatrick.github.io,2026:heliograph/{e["id"]}</id>'
                    f'<link href="{escape(e["link"])}"/><updated>{e["time"]}</updated>'
                    f'<summary>{escape(e["text"])}</summary></entry>\n' for e in entries)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<feed xmlns="http://www.w3.org/2005/Atom">'
            f"<title>Heliograph: RTK trouble alerts for {escape(name)}</title>"
            f'<subtitle>An entry when RTK GPS trouble becomes likely in parts of {escape(name)}, and another when it is '
            "back to normal. From the live map at acpatrick.github.io/heliograph.</subtitle>"
            f'<link rel="self" href="{self_url}"/><link href="{URL}"/><id>{self_url}</id><updated>{upd}</updated>'
            f"<author><name>Heliograph</name></author>\n{items}</feed>\n")


def _load():
    try:
        import publish
        f = Path(publish.SITE) / "data" / NAME
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
    except Exception as e:
        print("alert feeds: site copy not read:", type(e).__name__, e)
    f = OUT / NAME
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def run(chance, t=None):
    """Check every state against this run's chance grid; write out/feeds/XX.xml and out/alert_feeds.json.
    Returns the new entries."""
    t = (t or chance["D"]).replace(tzinfo=None, second=0, microsecond=0)
    saved = _load()
    looks = _look(chance["grid"], chance["p0"], chance.get("p2"))
    new = []
    for ab, name, _, _ in _states():
        s = saved.setdefault(ab, {"state": {}, "entries": []})
        if not s["entries"]:
            s["entries"].append({"kind": "start", "id": f"{ab.lower()}-start", "time": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                 "title": f"Following RTK trouble in {name}", "link": URL,
                                 "text": (f"This feed gets an entry when RTK GPS trouble becomes likely in parts of {name}, "
                                          "and another when it is back to normal. Most weeks it stays quiet.")})
        if ab in looks:
            e = step(s["state"], ab, name, looks[ab], t)
            if e:
                s["entries"].insert(0, e)
                del s["entries"][KEEP:]
                new.append(e)
    (OUT / "feeds").mkdir(parents=True, exist_ok=True)
    for ab, name, _, _ in _states():
        (OUT / "feeds" / f"{ab.lower()}.xml").write_text(_atom(ab, name, saved[ab]["entries"]), encoding="utf-8")
    (OUT / NAME).write_text(json.dumps(saved, separators=(",", ":")), encoding="utf-8")
    write_page(saved)
    return new


def write_page(saved=None):
    """out/alerts.html: pick a state, copy its feed address, how to follow it, what sets off an entry. Written each
    run (shows each state's newest entry), so it only exists on the site while the feeds are on."""
    import html as H
    import guides
    import usmap
    saved = saved or {}
    title = "RTK trouble alerts for your state"
    desc = ("A free alert feed for each state. It gets an entry when RTK GPS trouble becomes likely there, and another "
            "when it is back to normal. No sign-up, no email address.")
    opts, rows = [], []
    for ab, name, _, _ in sorted(_states(), key=lambda x: x[1].replace("Washington, DC", "District of Columbia")):
        f = f"feeds/{ab.lower()}.xml"
        opts.append(f'<option value="{ab.lower()}">{H.escape(name)}</option>')
        last = next((e for e in saved.get(ab, {}).get("entries", []) if e["kind"] != "start"), None)
        note = (f'{"Trouble likely" if last["kind"] == "trouble" else "Back to normal"}, {last["time"][:10]}'
                if last else "No alerts yet")
        rows.append(f'<tr><td>{H.escape(name)}</td><td><a href="{f}">{URL}{f}</a></td><td class=n>{note}</td></tr>')
    body = f"""
<div class=pick><label for=st>Your state</label> <select id=st><option value="">Choose a state</option>{''.join(opts)}</select>
<div id=got hidden><code id=addr></code> <button id=cp type=button>Copy address</button> <a id=open href="#">Open the feed</a></div></div>
<h2>How to follow it</h2>
<ul>
<li>Copy your state's feed address and add it to a feed reader (an RSS reader). Feedly, Inoreader and NetNewsWire are common ones,
and most have free phone apps. In the app, look for "Add feed" or "Follow" and paste the address.</li>
<li>Turn on notifications for that feed in the app if you want a heads-up on your phone. Readers check feeds on their own schedule,
often every 15 minutes to an hour, so an alert can reach you a little after the map shows it.</li>
<li>The first entry, "Following RTK trouble in ...", is there so you can see the feed works. Most weeks nothing else shows up.</li>
</ul>
<h2>What sets off an alert</h2>
<ul>
<li><strong>Trouble likely:</strong> at least a tenth of the state is at a 40% or higher chance of RTK trouble, the map's
<strong>Wait if you can</strong> level. One hot spot at the edge of a state doesn't count. The entry links to the map at the worst spot.</li>
<li><strong>Back to normal:</strong> the state has been calm for 2 hours (less than a tenth of it at a 15% chance or more).</li>
<li>At most one trouble entry every 3 hours, so a storm that comes and goes doesn't flood the feed.</li>
<li>The check runs with the map, every 15 minutes. It sees what the map sees: the sky over the state, not your base, radio
or cell link (<a href="guide-is-it-the-sky.html">is it the sky or your setup?</a>).</li>
</ul>
<h2>All states</h2>
<table class="t feeds"><tr><th>State</th><th>Feed address</th><th>Newest alert</th></tr>{''.join(rows)}</table>
<script>
const s=document.getElementById('st'),got=document.getElementById('got'),addr=document.getElementById('addr'),
 op=document.getElementById('open'),cp=document.getElementById('cp');
s.onchange=()=>{{const v=s.value;got.hidden=!v;if(!v)return;const u='{URL}feeds/'+v+'.xml';addr.textContent=u;op.href='feeds/'+v+'.xml';
 cp.textContent='Copy address';try{{localStorage.setItem('heliograph.state',v)}}catch(e){{}}}};
cp.onclick=()=>navigator.clipboard.writeText(addr.textContent).then(()=>cp.textContent='Copied',()=>{{getSelection().selectAllChildren(addr)}});
try{{const v=localStorage.getItem('heliograph.state');if(v&&s.querySelector('option[value="'+v+'"]')){{s.value=v;s.onchange()}}}}catch(e){{}}
</script>"""
    css = (".pick{margin:18px 0 6px;padding:16px;border:1px solid var(--line);border-radius:10px;background:var(--pane)}"
           ".pick label{font-weight:700;margin-right:6px} .pick select{font:inherit;padding:6px 8px;border-radius:7px;background:var(--raise);"
           "color:var(--ink);border:1px solid var(--line)} #got{margin-top:12px;display:flex;flex-wrap:wrap;gap:10px;align-items:center}"
           "#got[hidden]{display:none} #got code{font-size:14px;word-break:break-all;color:var(--ink)}"
           "#got button{font:inherit;font-size:14px;padding:5px 12px;border-radius:7px;border:0;background:var(--sun);color:#111;font-weight:700;cursor:pointer}"
           "table.feeds td{font-size:14px;color:#c9ccd6;word-break:break-all} table.feeds td.n{color:var(--mute);word-break:normal}"
           "@media(max-width:600px){table.feeds td:nth-child(3),table.feeds th:nth-child(3){display:none}}")
    page = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta name="color-scheme" content="dark"><title>{title} | Heliograph</title>'
            f'<meta name="description" content="{H.escape(desc)}"><link rel="canonical" href="{URL}alerts.html">'
            f'<meta property="og:title" content="{title}"><meta property="og:description" content="{H.escape(desc)}">'
            f'<meta property="og:image" content="{URL}og.png"><meta name="twitter:card" content="summary_large_image">'
            f'<style>{usmap.CSS}{guides.EXTRA_CSS}{css}</style></head><body>{usmap.BRAND}<div class="guide"><h1>{title}</h1>'
            f'<p class="sub">{H.escape(desc)}</p>{guides.words(body)}<a class="cta" href="index.html">Check RTK at your spot now</a></div></body></html>')
    if "—" in page:
        raise SystemExit("alerts.html: no em dashes in public writing")
    (OUT / "alerts.html").write_text(page, encoding="utf-8")


def _hours(path):
    """(time, grid dict, p0, p2) per hour from a replay page or grid_history.csv."""
    p = Path(path)
    if p.suffix == ".csv":
        import pandas as pd
        for r in pd.read_csv(p).itertuples():
            la, lo, stp, rows, cols = r.grid.split(",")
            g = {"lat0": float(la), "lon0": float(lo), "step": float(stp), "rows": int(rows), "cols": int(cols)}
            dec = lambda s: np.frombuffer(zlib.decompress(base64.b64decode(s)), "u1").reshape(g["rows"], g["cols"])
            yield datetime.strptime(r.hour, "%Y-%m-%d %H:%M"), g, dec(r.p0), (dec(r.p2) if isinstance(r.p2, str) else None)
    else:
        D = json.loads(re.search(r"<script type=application/json id=data>(.*?)</script>", p.read_text(encoding="utf-8"), re.S).group(1))
        g = D["grid"]
        for h in D["hours"]:
            yield (datetime.fromisoformat(h["t"].replace("Z", "")), g,
                   np.frombuffer(base64.b64decode(h["g"]), "u1").reshape(g["rows"], g["cols"]), None)


def replay(paths):
    names = {ab: n for ab, n, _, _ in _states()}
    for path in paths:
        state, msgs, n = {}, [], 0
        for t, g, p0, p2 in _hours(path):
            n += 1
            for ab, x in _look(g, p0, p2).items():
                e = step(state.setdefault(ab, {}), ab, names[ab], x, t)
                if e:
                    msgs.append((ab, e))
        tr = sum(e["kind"] == "trouble" for _, e in msgs)
        print(f"\n{Path(path).name}: {n} hours, {tr} trouble and {len(msgs) - tr} back-to-normal entries, "
              f"{len({a for a, e in msgs if e['kind'] == 'trouble'})} states")
        for ab in sorted({a for a, _ in msgs}):
            print(f"  {ab} " + "; ".join(f"{e['time'][5:16].replace('T', ' ')} {e['kind']}" for a, e in msgs if a == ab))
        if msgs:
            e = next(e for _, e in msgs if e["kind"] == "trouble")
            print("  example:", e["title"], "|", e["text"], "|", e["link"])


if __name__ == "__main__":
    if "--replay" in sys.argv:
        replay(sys.argv[sys.argv.index("--replay") + 1:])
    else:
        print(__doc__)
