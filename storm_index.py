"""Archive page for the storm reports: one card per out/storm-*.html, newest first, with a replay link when
there is one. Usage: python storm_index.py  ->  out/storms.html"""
import html
import os
import re
from pathlib import Path

import usmap

OUT = Path(__file__).resolve().parent / "out"
# HELIO_STORMS_TEXT / ref/storms_text.flag (2026-12-08, default off): the intro also covers smaller storms that are
# listed (Mar 20, 2026 peaked at 6 but broke RTK at most sites), so the page doesn't contradict its own rule
NEW_TEXT = (OUT.parent / "ref" / "storms_text.flag").exists() or os.environ.get("HELIO_STORMS_TEXT") == "1"
RULE = ("New reports are added after every storm that reaches 7 on the 9-point scale, and some smaller ones that still broke RTK widely."
        if NEW_TEXT else "New reports are added after every storm that reaches 7 on the 9-point scale.")
cards = []
for p in sorted(OUT.glob("storm-*.html"), reverse=True):
    t = p.read_text(encoding="utf-8")
    title = re.search(r"<title>(?:Heliograph: )?(.*?)</title>", t).group(1)
    nums = re.findall(r'<div class="num"><b>(.*?)</b><span>(.*?)</span>', t)
    get = lambda key: next((b for b, s in nums if key in s), "")
    rp = OUT / p.name.replace("storm-", "replay-")
    links = f'<a class="go" href="{p.name}">Read the report</a>' + (f'<a class="go" href="{rp.name}">Replay hour by hour</a>' if rp.exists() else "")
    cards.append(f'<div class="storm"><div class="when">{html.escape(title.replace("RTK during the storm of ", ""))}</div>'
                 f'<div class="facts"><div><b>{get("peak storm level")}</b>peak storm level</div>'
                 f'<div><b>{get("lost RTK")}</b>test sites lost RTK</div><div><b>{get("worst hour").split(" (")[0] or get("worst hour")}</b>failing at the worst hour</div>'
                 f'<div><b>{get("longest outage")}</b>typical longest outage</div></div><div class="links">{links}</div></div>')

doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="dark"><title>Heliograph: past storms</title><meta name="description" content="How RTK GPS held up across the US during each big solar storm: where it failed, for how long, and what our forecast said at the time."><link rel="canonical" href="https://acpatrick.github.io/heliograph/storms.html"><link rel="alternate" type="application/rss+xml" title="Heliograph storm reports" href="feed.xml"><style>{usmap.CSS}
.storm{{background:var(--pane);border:1px solid var(--line);border-radius:10px;padding:16px 18px;margin:0 0 12px;display:grid;
 grid-template-columns:200px 1fr auto;gap:18px;align-items:center}}
.storm .when{{font-size:19px;font-weight:650;letter-spacing:-.01em}}
.facts{{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}} .facts div{{color:var(--mute);font-size:12.5px;line-height:1.35}}
.facts b{{display:block;color:var(--ink);font-size:19px;font-weight:600;font-variant-numeric:tabular-nums}}
.links{{display:flex;flex-direction:column;gap:6px}}
.go{{display:block;text-align:center;text-decoration:none;color:var(--ink);background:var(--raise);border:1px solid var(--line);border-radius:8px;padding:6px 12px;font-size:13.5px;white-space:nowrap}}
.go:hover{{border-color:var(--sun);color:var(--sun)}}
@media (max-width:820px){{.storm{{grid-template-columns:1fr}} .facts{{grid-template-columns:repeat(2,1fr)}} .links{{flex-direction:row}}}}
</style></head><body>
{usmap.BRAND}
<h1>Past storms</h1>
<p class="sub">What happened to RTK GPS across the country during each big solar storm, measured at pairs of NOAA's own reference
stations that we run RTK between, one as the base and one as the tractor. Each report shows where RTK failed and for how long; the replays show what this site's
verdict would have said hour by hour, next to what really happened. {RULE} <a href="feed.xml">Follow new reports by RSS</a>.</p>
{''.join(cards)}
</body></html>"""
(OUT / "storms.html").write_text(doc, encoding="utf-8")
print(OUT / "storms.html", len(cards), "reports")
