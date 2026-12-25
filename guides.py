"""Guide pages (2026-11-30): plain answers to the questions people actually search, each ending in the live check.
Written to out/guide-*.html (published with the rest; listed in the sitemap). Numbers come from our own test data
(rtk_par_relabel.py --all5days: 41 test sites, 299 days, partial fixing as the live map; rtk_v2par_all5_hours.csv).
    python guides.py"""
import html
import os
from pathlib import Path

import usmap

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"

EXTRA_CSS = """
.guide{max-width:720px} .guide p,.guide li{color:#c9ccd6;font-size:16px;line-height:1.6} .guide li{margin:6px 0}
.guide h2{margin:30px 0 8px} .guide strong{color:var(--ink)}
.cta{display:inline-block;margin:22px 0 4px;padding:10px 16px;border-radius:9px;background:var(--sun);color:#111;text-decoration:none;font-weight:700}
.cta:hover{filter:brightness(1.08)} .more{margin-top:34px;padding-top:14px;border-top:1px solid var(--line)} .more a{display:block;margin:6px 0}
table.t{width:auto;margin:8px 0 4px} table.t td,table.t th{padding:6px 18px 6px 0}
"""

PAGES = {
    "guide-is-it-the-sky.html": (
        "RTK not working? Is it the sky or your setup?",
        "A quick checklist to tell a solar storm from a problem with your base, radio, cell signal or receiver.",
        """
<p>When RTK won't fix or keeps dropping, the cause is usually close to home. Solar storms do break RTK, but on most days the problem is
the base, the link to it, or the view of the sky. Work down this list.</p>
<h2>1. Check the sky first (30 seconds)</h2>
<p>Open <a href="index.html">Heliograph</a> and put in where you are. If it says <strong>Good to go</strong> and the storm level is low,
space weather is very unlikely to be your problem: keep going down this list. If it says <strong>Expect slow fixes</strong> or
<strong>Wait if you can</strong>, the storm is a likely cause, and most rough stretches at our test sites were over within a few hours.</p>
<h2>2. The correction link</h2>
<ul>
<li><strong>Network RTK (NTRIP):</strong> is the cell signal good where you are? Is your login or subscription current? Try reconnecting.</li>
<li><strong>Radio base:</strong> is the base powered and transmitting? Is anything new (a building, equipment, a hill) between you and it?
Are you still within range?</li>
<li>If other people on the same network or base are fine, the problem is on your end.</li>
</ul>
<h2>3. The base station</h2>
<ul>
<li>Was it moved, bumped or set up over the wrong point? A base that moved shifts everything.</li>
<li>Does it have a clear view of the sky? New tree growth and nearby metal roofs cause trouble.</li>
</ul>
<h2>4. Your receiver and its view of the sky</h2>
<ul>
<li>Trees, buildings, hillsides and even a cab roof bracket can block satellites. Open ground fixes faster.</li>
<li>Restart it once, then give it a few minutes. Repeated restarts make things slower.</li>
<li>Check that firmware and correction formats match what your base or network sends.</li>
</ul>
<h2>How to tell a storm apart</h2>
<p>Storm trouble tends to hit <strong>many people at once</strong>, across a wide area, often worse in the northern states, and it
comes and goes over hours. Setup trouble stays in one place, follows one machine, and doesn't care about the time of day.</p>
"""),
    "guide-solar-storms-rtk.html": (
        "Do solar storms affect RTK GPS?",
        "Yes. What happens, how much worse it gets in a storm, and what to do about it, from about 300 days of tests.",
        """
<p>Yes. A big solar storm stirs up the upper atmosphere, and the ripples scramble the GPS signals on their way down. Ordinary GPS
(a few feet of accuracy) mostly copes. RTK, which needs centimeter accuracy, struggles: fixes take longer, drop more often, or
won't hold at all.</p>
<h2>How much worse it gets</h2>
<p>We run real RTK every hour between pairs of NOAA reference stations across the lower 48. Share of hours when RTK failed, by
NOAA's storm level (the Kp scale):</p>
<table class=t><tr><th>Storm level</th><th>RTK failing</th></tr>
<tr><td>Quiet (0 to 2)</td><td>about 4% of hours</td></tr>
<tr><td>Unsettled (3 to 4)</td><td>about 8%</td></tr>
<tr><td>Minor to moderate storm (5 to 6)</td><td>about 16%</td></tr>
<tr><td>Strong storm (7)</td><td>about 29%</td></tr>
<tr><td>Severe storm (8 to 9)</td><td>about 50%</td></tr></table>
<p>These come from about 300 days of our own tests (free RTK software on NOAA reference stations), so a real receiver may do a bit better or worse. The pattern is the point:
the stronger the storm, the more often RTK fails.</p>
<h2>Who gets hit, and when</h2>
<ul>
<li><strong>Northern states</strong> usually get it worse, closer to where the northern lights show up.</li>
<li><strong>Timing matters:</strong> storms often arrive hours earlier or later than forecast, and come in waves.</li>
<li><strong>Most rough stretches are short:</strong> at our test sites, about 2 hours typically, and 3 in 4 were over within 5.</li>
</ul>
<h2>What to do</h2>
<ul>
<li>Check the live map and your spot before jobs that need centimeter accuracy (planting, staking out, finish grade).</li>
<li>In a storm, do work that doesn't need RTK, or wait a few hours.</li>
<li>Backup modes that bridge radio or cell dropouts use the same satellites, so a strong storm can hit them too.</li>
</ul>
<p>The big one in recent memory was <a href="storm-2024-05-10.html">May 10 to 11, 2024</a>, when every one of our test sites lost RTK at some point.</p>
"""),
    "guide-kp-index.html": (
        "What is the Kp index? A plain guide for RTK users",
        "What NOAA's 0 to 9 storm level means, and what each level means for RTK GPS.",
        """
<p>The Kp index is NOAA's storm level for the Earth's magnetic field, on a scale from 0 to 9, updated every 3 hours. It's the
number most space weather forecasts quote. Higher means a stronger geomagnetic storm.</p>
<h2>What the levels mean for RTK</h2>
<table class=t><tr><th>Kp</th><th>Name</th><th>RTK</th></tr>
<tr><td>0 to 2</td><td>Quiet</td><td>Normal. If RTK misbehaves, look at your setup.</td></tr>
<tr><td>3 to 4</td><td>Unsettled</td><td>Mostly normal; some slow fixes, mostly in the north.</td></tr>
<tr><td>5 to 6</td><td>Minor to moderate storm (G1 to G2)</td><td>Some slow fixes and dropouts.</td></tr>
<tr><td>7</td><td>Strong storm (G3)</td><td>Expect trouble in many places.</td></tr>
<tr><td>8 to 9</td><td>Severe to extreme (G4 to G5)</td><td>Widespread trouble; plan around it.</td></tr></table>
<h2>Why Kp alone isn't enough</h2>
<p>Kp is one number for the whole planet. The same storm can leave one state fine and break RTK in the next one over, and the
upper atmosphere can be rough on a modest Kp day. That's why <a href="index.html">Heliograph</a> also measures turbulence over
the US every hour and tests real RTK at stations near you, then gives an answer for your spot.</p>
"""),
    "guide-robot-mower-rtk.html": (
        "Robot mower lost RTK? Check whether it's a solar storm",
        "Wire-free robot mowers steer by RTK GPS. Here's how to tell a solar storm from a setup problem, and what to do.",
        """
<p>Wire-free robot mowers (Segway Navimow, Mammotion Luba, Husqvarna EPOS models and others) steer by RTK GPS, the same
centimeter-accurate positioning tractors and surveyors use. That makes them sensitive to the same thing: big solar storms
that scramble GPS signals.</p>
<h2>Is it the sky or your setup?</h2>
<p>Open <a href="index.html">Heliograph</a>, put in your address and pick <strong>Robot mower</strong> under What to do.</p>
<ul>
<li><strong>Good to go:</strong> space weather isn't the likely cause. Check the base station's view of the sky (new tree growth,
a moved or tilted base, metal roofs nearby), its Wi-Fi or cell connection, and the mower's app for network status.</li>
<li><strong>Expect slow fixes or Wait if you can:</strong> a storm is likely. The mower may pause waiting for a good signal.</li>
</ul>
<h2>During a storm</h2>
<ul>
<li>Leave it docked and try again in a few hours. Most rough stretches at our test sites lasted about 2 hours.</li>
<li>Don't re-map your boundaries or move the base station: nothing is wrong with them, and they'll work again once the storm passes.</li>
<li>Many mowers pause and resume on their own when the signal comes back.</li>
</ul>
<h2>Why it happens</h2>
<p>RTK compares signals at your base and your mower to get centimeter accuracy. A geomagnetic storm makes the upper atmosphere
ripple, and those ripples hit the signals differently from moment to moment, so the comparison stops working.
<a href="guide-solar-storms-rtk.html">More on solar storms and RTK</a>.</p>
"""),
}


# HELIO_NEWWORDS=1 or ref/newwords.flag (2026-12-24, default off): the headlines the redesigned page really shows
# ("Probably not the sky." / "Could be the sky." / "It's probably the sky.") instead of the old page's. Same cutoffs, 15% and 40%.
NEWWORDS = [
    ("""If it says <strong>Good to go</strong> and the storm level is low,
space weather is very unlikely to be your problem: keep going down this list. If it says <strong>Expect slow fixes</strong> or
<strong>Wait if you can</strong>, the storm is a likely cause, and most rough stretches at our test sites were over within a few hours.""",
     """If it says <strong>Probably not the sky</strong>, keep going down
this list. If it says <strong>It's probably the sky</strong>, a storm is the likely cause, and most rough stretches at our test sites
were over within a few hours. If it says <strong>Could be the sky</strong>, it may be either one: go down the list, and check the page
again in an hour or two."""),
    ("<strong>Good to go:</strong> space weather isn't the likely cause.", "<strong>Probably not the sky:</strong> space weather isn't the likely cause."),
    ("<strong>Expect slow fixes or Wait if you can:</strong> a storm is likely. The mower may pause waiting for a good signal.</li>",
     """<strong>Could be the sky:</strong> it may be either one. Check your setup, then look at the page again in an hour or two.</li>
<li><strong>It's probably the sky:</strong> a storm is the likely cause. The mower may pause waiting for a good signal.</li>"""),
    ("the map's\n<strong>Wait if you can</strong> level.", "where\nthe page says <strong>It's probably the sky</strong>."),
]


def words(t):
    if os.environ.get("HELIO_NEWWORDS") == "1" or (ROOT / "ref" / "newwords.flag").exists():
        for a, b in NEWWORDS:
            t = t.replace(a, b)
    return t


def write():
    # HELIO_LOCATECTA=1 or ref/locatecta.flag (2026-12-16, default off): the button opens the map and runs Locate me
    # (index.html#locate). Turn on only once the live page (site_page.html) handles #locate.
    cta = "index.html#locate" if os.environ.get("HELIO_LOCATECTA") == "1" or (ROOT / "ref" / "locatecta.flag").exists() else "index.html"
    links = "".join(f'<a href="{name}">{html.escape(t)}</a>' for name, (t, _, _) in PAGES.items())
    for name, (title, desc, body) in PAGES.items():
        page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                f'<meta name="color-scheme" content="dark"><title>{html.escape(title)} | Heliograph</title>'
                f'<meta name="description" content="{html.escape(desc)}"><link rel="canonical" href="https://acpatrick.github.io/heliograph/{name}">'
                f'<meta property="og:title" content="{html.escape(title)}"><meta property="og:description" content="{html.escape(desc)}">'
                f'<meta property="og:image" content="https://acpatrick.github.io/heliograph/og.png"><meta name="twitter:card" content="summary_large_image">'
                f'<style>{usmap.CSS}{EXTRA_CSS}</style></head><body>{usmap.BRAND}<div class="guide"><h1>{html.escape(title)}</h1>'
                f'<p class="sub">{html.escape(desc)}</p>{words(body)}<a class="cta" href="{cta}">Check RTK at your spot now</a>'
                f'<div class="more"><b>More guides</b>{links}</div></div></body></html>')
        if "—" in page:
            raise SystemExit(f"{name}: no em dashes in public writing")
        (OUT / name).write_text(page, encoding="utf-8")
    write_404(links, cta != "index.html")
    return list(PAGES)


def write_404(links, locate=False):
    """'Page not found' (2026-12-01). GitHub Pages serves it for any missing address under /heliograph/, at any depth,
    so every link is absolute."""
    base = "/heliograph/"
    go = base + "#locate" if locate else base
    brand = (usmap.BRAND.replace('href="index.html"', f'href="{base}"')
             .replace('href="guide-', f'href="{base}guide-').replace('href="storms.html"', f'href="{base}storms.html"'))
    more = links.replace('href="guide-', f'href="{base}guide-')
    page = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta name="color-scheme" content="dark"><meta name="robots" content="noindex"><title>Page not found | Heliograph</title>'
            f'<style>{usmap.CSS}{EXTRA_CSS}</style></head><body>{brand}<div class="guide"><h1>That page isn\'t here</h1>'
            '<p class="sub">The link may be old or mistyped. Here\'s where to go instead.</p>'
            f'<a class="cta" href="{go}">Check RTK at your spot now</a>'
            f'<p><a href="{base}storms.html">Past storms, site by site</a></p>'
            f'<div class="more"><b>Guides</b>{more}</div></div></body></html>')
    if "—" in page:
        raise SystemExit("404: no em dashes in public writing")
    (OUT / "404.html").write_text(page, encoding="utf-8")


if __name__ == "__main__":
    print("wrote", write())
