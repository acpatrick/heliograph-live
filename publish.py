"""Push the public pages to GitHub Pages (github.com/acpatrick/heliograph). Only the finished pages go:
out/*.html plus a start page, never code, data or the alerts outbox. Each push replaces the last one (one
commit, amended and force-pushed), so the repo stays the size of one set of pages instead of growing by
~7 MB an hour. Called at the end of the hourly job; by hand: python publish.py"""
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITE = Path(os.environ.get("HELIO_SITE") or ROOT.parent / "sites" / "heliograph")   # HELIO_SITE: the clone on GitHub Actions
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def git(*a):
    return subprocess.run(["git", "-C", str(SITE), *a], capture_output=True, text=True, timeout=600, creationflags=NOWIN)


def write_feed():
    """RSS feed of storm reports (2026-11-30): one entry per report, newest first, so people can follow along
    without signing up for anything."""
    import html
    import re
    from email.utils import format_datetime
    from xml.sax.saxutils import escape
    # HELIO_FEEDDESC=1 or ref/feeddesc.flag (2026-12-16, default off): each entry's text is the storm page's own
    # summary (sites lost, worst share) instead of "How RTK GPS held up across the US: rTK during ...", whose
    # lowercased first letter read as a typo. The home page's Recent list and feed readers show it.
    page_desc = os.environ.get("HELIO_FEEDDESC") == "1" or (ROOT / "ref" / "feeddesc.flag").exists()
    items = []
    for f in sorted(SITE.glob("storm-*.html"), reverse=True):
        t = f.read_text(encoding="utf-8")
        m = re.search(r"<title>(?:Heliograph: )?([^<]+)</title>", t)
        day = datetime.strptime(f.stem[6:16], "%Y-%m-%d").replace(tzinfo=timezone.utc, hour=12)
        title = (m.group(1) if m else f.stem).replace("&", "&amp;")
        desc = f"How RTK GPS held up across the US: {title[0].lower() + title[1:]}."
        d = re.search(r'<meta name="description" content="([^"]+)"', t) if page_desc else None
        if d:
            desc = escape(html.unescape(d.group(1)))
        items.append(f"<item><title>{title}</title><link>https://acpatrick.github.io/heliograph/{f.name}</link>"
                     f"<guid>https://acpatrick.github.io/heliograph/{f.name}</guid><pubDate>{format_datetime(day)}</pubDate>"
                     f"<description>{desc}</description></item>\n")
    (SITE / "feed.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel><title>Heliograph storm reports</title>'
                                   "<link>https://acpatrick.github.io/heliograph/</link><description>How RTK GPS held up across the US "
                                   "during each big solar storm.</description><language>en-us</language>\n" + "".join(items)
                                   + "</channel></rss>\n", encoding="utf-8")


def _basedist_on():
    try:                         # a code export without basedist.py: no
        import basedist
        return basedist.on()
    except ImportError:
        return False


def publish():
    if not (SITE / ".git").exists():
        return "no site repo yet, skipped"
    # PC publish while the cloud runs the site (cloud_live.flag, PC only; 2026-12-03): start from what is live, keep
    # the cloud's pages, and merge the hourly record instead of replacing it. Before this, PC publishes (design
    # promotes) overwrote data/ with the PC's stale record and dropped the cloud's hours since 2026-12-01 22 UTC.
    cloud = (ROOT / "cloud_live.flag").exists() and not os.environ.get("HELIO_SITE")
    if cloud:
        f = git("fetch", "origin", "main")
        r = git("reset", "--hard", "origin/main")
        if f.returncode or r.returncode:
            return "sync with the live site failed, not published: " + (f.stderr + r.stderr)[-200:]
    else:
        for f in SITE.glob("*.html"):
            f.unlink()
    for f in (ROOT / "out").glob("*.html"):          # index.html is the site; rtk-now/my-spot forward to it
        shutil.copyfile(f, SITE / f.name)
    # preview card, embeddable badge, status for others (share.py); replay.json: the map's 48 h replay (replay.py,
    # only written while its switch is on); basedist.json: chances by base distance (basedist.py), same
    for name in ("og.png", "badge.svg", "status.json", "lookup.json", "replay.json") + (("basedist.json",) if _basedist_on() else ()):
        if (ROOT / "out" / name).exists():
            shutil.copyfile(ROOT / "out" / name, SITE / name)
    try:                                              # per-state alert feeds (alert_feeds.py), only while its switch is on
        import alert_feeds
        if alert_feeds.on() and (ROOT / "out" / alert_feeds.NAME).exists():
            (SITE / "feeds").mkdir(exist_ok=True)
            for f in (ROOT / "out" / "feeds").glob("*.xml"):
                shutil.copyfile(f, SITE / "feeds" / f.name)
            (SITE / "data").mkdir(exist_ok=True)
            shutil.copyfile(ROOT / "out" / alert_feeds.NAME, SITE / "data" / alert_feeds.NAME)
    except ImportError:          # a code export without alert_feeds.py
        pass
    try:                                              # 4-week storm calendar (outlook27.py), kept between runs, switch on only
        import outlook27
        if outlook27.on() and (ROOT / "out" / outlook27.NAME).exists():
            (SITE / "data").mkdir(exist_ok=True)
            shutil.copyfile(ROOT / "out" / outlook27.NAME, SITE / "data" / outlook27.NAME)
    except ImportError:          # a code export without outlook27.py
        pass
    for f in (ROOT / "site_extra").glob("*"):         # files the site needs on every publish (Google Search Console check)
        shutil.copyfile(f, SITE / f.name)
    # sitemap for Google Search Console: the real pages only (not the forwarders, the check file or the preview)
    pages = (["", "storms.html"] + (["sky.html"] if (SITE / "sky.html").exists() else []) + (["alerts.html"] if (SITE / "alerts.html").exists() else []) + sorted(f.name for f in SITE.glob("guide-*.html")) + sorted(f.name for f in SITE.glob("storm-*.html"))
             + sorted(f.name for f in SITE.glob("replay-*.html")))
    (SITE / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                                      + "".join(f"<url><loc>https://acpatrick.github.io/heliograph/{p}</loc></url>\n" for p in pages)
                                      + "</urlset>\n", encoding="utf-8")
    write_feed()
    # the hourly record (storm reports read it) travels with the site, so a fresh GitHub Actions machine or the
    # PC backup can pick up where the last run stopped (2026-12-01); derived numbers only, fine to be public
    (SITE / "data").mkdir(exist_ok=True)
    # pred_history.csv: the scorecard's record (scorecard.py, 2026-12-07); only while its switch is on
    # grid_history.csv: hourly chance grids for the map's replay (skymap.py, 2026-12-10); only while its switch is on
    import scorecard
    try:
        import skymap
        grids = skymap.gridlog_on()
    except ImportError:          # a code export without skymap.py: no grid archive, nothing else changes
        grids = False
    for name in (("rtk_now_history.csv", "turb_history.csv") + (("pred_history.csv",) if scorecard.on() else ())
                 + (("grid_history.csv",) if grids else ())):
        if (ROOT / name).exists():
            if cloud and (SITE / "data" / name).exists():
                import pandas as pd
                live, mine = pd.read_csv(SITE / "data" / name), pd.read_csv(ROOT / name)
                key = {"rtk": ["day", "hour", "pair"], "tur": ["station", "hour_utc"], "pre": ["made", "pair"],
                       "gri": ["hour"]}[name[:3]]
                pd.concat([live, mine]).drop_duplicates(key).to_csv(SITE / "data" / name, index=False)
                shutil.copyfile(SITE / "data" / name, ROOT / name)      # the PC copy catches up too
            else:
                shutil.copyfile(ROOT / name, SITE / "data" / name)
    split_turb(SITE / "data")
    # the design being worked on, if any (see my_spot.write). The cloud never has site_page_next.html, so before
    # 2026-12-04 every cloud run deleted the preview within 15 min. Switch HELIO_KEEP_PREVIEW=1 (default off): the
    # cloud leaves preview/ as the PC published it (preview_design.py), and only the PC adds or removes it.
    # ref/keep_preview.flag (PC, default off): the same for the PC's backup runs. On 2026-12-22 one of them put the
    # page made from site_page_next.html over the redesign that "preview_design.py ground" had just published.
    if not ((os.environ.get("HELIO_SITE") and os.environ.get("HELIO_KEEP_PREVIEW") == "1")
            or (ROOT / "ref" / "keep_preview.flag").exists()):
        _copy_preview()
    add_icon()
    (SITE / ".nojekyll").touch()
    git("add", "-A")
    when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    c = git("commit", "--amend", "--no-edit", "--reset-author", "-m", f"Pages as of {when}")
    if c.returncode:
        return "commit failed: " + (c.stderr or c.stdout)[-200:]
    if os.environ.get("HELIO_NOPUSH"):              # dry runs: commit in the clone, don't push
        return "pushed (dry run, not sent) " + when
    p = git("push", "--force", "origin", "main")
    return "pushed " + when if p.returncode == 0 else "push failed: " + p.stderr[-200:]


def split_turb(data):
    """Keep data/turb_history.csv small (2026-12-04): it grows ~14 MB a month and GitHub warns at 50 MB and refuses
    100 MB. Months before last month move to data/turb/YYYY-MM.csv (closed months; merged and de-duplicated if a late
    backfill adds an hour), and the live file keeps last month and this one, which is all the live job and backfill
    touch. Replays of older storms read the month files. The PC copy follows. OFF-SWITCH, default off: on with
    HELIO_TURB_MONTHS=1 (cloud workflow) or ref/turb_months.flag (PC)."""
    if not (os.environ.get("HELIO_TURB_MONTHS") == "1" or (ROOT / "ref" / "turb_months.flag").exists()):
        return
    f = data / "turb_history.csv"
    if not f.exists():
        return
    import pandas as pd
    T = pd.read_csv(f)
    month = T.hour_utc.astype(str).str[:7]
    now = datetime.now(timezone.utc)
    keep_from = f"{now.year - (now.month == 1)}-{(now.month - 2) % 12 + 1:02d}"     # last month
    old = month < keep_from
    if not old.any():
        return
    (data / "turb").mkdir(exist_ok=True)
    for m, g in T[old].groupby(month[old]):
        out = data / "turb" / f"{m}.csv"
        if out.exists():
            g = pd.concat([pd.read_csv(out), g]).drop_duplicates(["station", "hour_utc"], keep="last")
        g.sort_values(["hour_utc", "station"]).to_csv(out, index=False)
    T[~old].to_csv(f, index=False)
    if (ROOT / "turb_history.csv").exists():
        shutil.copyfile(f, ROOT / "turb_history.csv")


ICON = '<link rel="icon" href="/heliograph/favicon.svg" type="image/svg+xml">'


def add_icon():
    """Tab icon (site_extra/favicon.svg) on every page, old storm pages and the preview included (2026-12-07; before
    it browsers asked for /favicon.ico at the domain root and got a 404). Absolute path, so 404.html works at any
    address. Switch HELIO_ICON=1 or ref/icon.flag, default off. Pages without <head> (forwarders, the Google check
    file) are left alone."""
    if not (os.environ.get("HELIO_ICON") == "1" or (ROOT / "ref" / "icon.flag").exists()):
        return
    for f in list(SITE.glob("*.html")) + list(SITE.glob("preview/*.html")):
        t = f.read_text(encoding="utf-8")
        if "<head>" in t and 'rel="icon"' not in t:
            f.write_text(t.replace("<head>", "<head>" + ICON, 1), encoding="utf-8")


def _copy_preview():
    shutil.rmtree(SITE / "preview", ignore_errors=True)
    if (ROOT / "out" / "preview" / "index.html").exists():
        shutil.copytree(ROOT / "out" / "preview", SITE / "preview")


def publish_preview():
    """PC only (preview_design.py, promote_design.py; 2026-12-04): put out/preview/ on the live site as /preview/,
    or take it down if there's none, changing nothing else. Starts from what is live, so the cloud's pages and
    hourly record go back up exactly as they were."""
    if not (SITE / ".git").exists():
        return "no site repo, skipped"
    f = git("fetch", "origin", "main")
    r = git("reset", "--hard", "origin/main")
    if f.returncode or r.returncode:
        return "sync with the live site failed, not published: " + (f.stderr + r.stderr)[-200:]
    _copy_preview()
    git("add", "-A")
    if not git("status", "--porcelain").stdout.strip():
        return "preview already as it should be, nothing to push"
    c = git("commit", "--amend", "--no-edit")
    if c.returncode:
        return "commit failed: " + (c.stderr or c.stdout)[-200:]
    if os.environ.get("HELIO_NOPUSH"):
        return "preview committed (dry run, not sent)"
    p = git("push", "--force", "origin", "main")
    return "preview pushed" if p.returncode == 0 else "push failed: " + p.stderr[-200:]


if __name__ == "__main__":
    print(publish())
