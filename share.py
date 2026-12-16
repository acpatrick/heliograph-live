"""Things that let other people spread Heliograph (2026-11-30), rebuilt every hour with the page:
- out/og.png: the link preview card (texts, Facebook, LinkedIn, Slack) with the national status right now
- out/badge.svg: a small "RTK status" badge co-ops, dealers and ag sites can put on their own pages
- out/status.json: the same status for anyone who wants to build on it
Called from my_spot.write; never breaks the page if it fails."""
import json
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
SITE = "https://acpatrick.github.io/heliograph/"
LIVE = {"ok", "recovering", "degraded", "failing"}
COL = {"Working normally": "#0aac23", "Some trouble": "#fbb315", "Widespread trouble": "#dc3c3d"}


def national(R, kp):
    """Same rule as the page's 'Across the country right now' card."""
    st = [s for s in R.status if s in LIVE]
    bad = sum(s in ("failing", "degraded") for s in st)
    share = bad / max(1, len(st))
    quiet = kp is None or kp < 4          # on a quiet day a few failing sites are almost always station faults
    word = ("Widespread trouble" if share >= .3 or (kp is not None and kp >= 7) else
            "Some trouble" if share >= (.2 if quiet else .1) or (kp is not None and kp >= 5) else "Working normally")
    return word, bad, len(st)


def badge(word):
    left, right = "RTK status", word.lower()
    lw, rw = 74, 9 + 6.6 * len(right)
    w = lw + rw
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="22" role="img" aria-label="{left}: {right}">'
            f'<title>{left}: {right} (Heliograph, from NOAA stations)</title>'
            f'<rect width="{lw}" height="22" rx="4" fill="#11131a"/><rect x="{lw - 4}" width="{rw + 4:.0f}" height="22" rx="4" fill="{COL[word]}"/>'
            f'<rect x="{lw - 4}" width="4" height="22" fill="{COL[word]}"/>'
            f'<g font-family="Segoe UI,Verdana,sans-serif" font-size="12" fill="#fff">'
            f'<text x="8" y="15">{left}</text><text x="{lw + 6}" y="15" fill="{"#0b0b0b" if word != "Widespread trouble" else "#fff"}" font-weight="600">{right}</text></g></svg>')


def card(word, bad, n, kp, when):
    from PIL import Image, ImageDraw, ImageFont
    win = Path(r"C:\Windows\Fonts")
    # Segoe UI on the PC; elsewhere (GitHub Actions, Linux) the site's own Atkinson Hyperlegible, as TTF in fonts/
    alt = {"segoeuib.ttf": "atkinson-700-latin.ttf", "segoeui.ttf": "atkinson-400-latin.ttf"}
    f = lambda name, s: ImageFont.truetype(str(win / name) if (win / name).exists()
                                           else str(Path(__file__).resolve().parent / "fonts" / alt[name]), s)
    W, H = 1200, 630
    im = Image.new("RGB", (W, H), (9, 10, 15))
    d = ImageDraw.Draw(im)
    sun = (255, 194, 61)
    d.rectangle([0, 0, W, 6], fill=sun)
    cx, cy = 82, 86                                   # the sun mark
    d.ellipse([cx - 12, cy - 12, cx + 12, cy + 12], outline=sun, width=4)
    for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0), (.7, .7), (-.7, .7), (.7, -.7), (-.7, -.7)):
        d.line([cx + dx * 20, cy + dy * 20, cx + dx * 28, cy + dy * 28], fill=sun, width=4)
    d.text((124, 66), "Heliograph", font=f("segoeuib.ttf", 34), fill=(238, 240, 246))
    d.text((64, 170), "Is RTK GPS working right now?", font=f("segoeui.ttf", 44), fill=(157, 163, 180))
    d.rectangle([64, 262, 124, 270], fill=COL[word])
    d.text((60, 280), word, font=f("segoeuib.ttf", 104), fill=(238, 240, 246))
    if share_words_on():   # the page's wording since 12-08: "reporting" test sites; shrink to fit the card if needed
        sub = f"{bad} of {n} reporting test sites having trouble" + (f"  ·  storm level {round(kp)} of 9" if kp is not None else "")
        size = 34
        while size > 24 and d.textlength(sub, font=f("segoeui.ttf", size)) > W - 66 - 64:
            size -= 1
        d.text((66, 420), sub, font=f("segoeui.ttf", size), fill=(157, 163, 180))
    else:
        sub = f"{bad} of {n} test sites having trouble" + (f"  ·  storm level {round(kp)} of 9" if kp is not None else "")
        d.text((66, 420), sub, font=f("segoeui.ttf", 34), fill=(157, 163, 180))
    d.line([(64, 548), (1136, 548)], fill=(38, 43, 56), width=2)
    d.text((64, 566), "acpatrick.github.io/heliograph", font=f("segoeui.ttf", 26), fill=(100, 106, 124))
    d.text((1136, 566), f"Live from NOAA stations · {when}", font=f("segoeui.ttf", 26), fill=(100, 106, 124), anchor="ra")
    im.save(OUT / "og.png", "PNG", optimize=True)


def share_words_on():
    """Share image line says "N of M reporting test sites", like the page (2026-12-09). OFF-SWITCH, default off:
    HELIO_SHARE_WORDS=1 (cloud) or ref/share_words.flag (PC)."""
    import os
    return os.environ.get("HELIO_SHARE_WORDS") == "1" or (ROOT / "ref" / "share_words.flag").exists()


def heartbeat_on():
    import os
    return os.environ.get("HELIO_HEARTBEAT") == "1" or (ROOT / "ref" / "heartbeat.flag").exists()


def heartbeat(R, h, chance=None):
    """How the run that built the page went (2026-12-07), for smoke_test.py, /sites and anyone checking the map is
    alive: when it ran, how many test pairs it scored, which chance model it used (base = the turbulence step
    failed), and the share of blank pair-hours in the record over the 24 hours ending 4 hours before this data hour
    (late files are mended by then; backfill.py keeps trying until 30 h). Switch HELIO_HEARTBEAT=1 or
    ref/heartbeat.flag, default off: without it status.json is as before."""
    from datetime import datetime, timezone
    import pandas as pd
    st = R.status.value_counts().to_dict()
    out = {"run_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "data_hour_utc": h.strftime("%Y-%m-%dT%H:%MZ"),
           "pairs_total": int(len(R)), "pairs_scored": int(R.good.notna().sum()),
           "pairs_by_status": {str(k): int(v) for k, v in sorted(st.items())}}
    if chance is not None:
        try:
            from rtk_now import use_par
            par = "par " if use_par() else ""
        except Exception:
            par = ""
        out["chance_model"] = par + ("turbulence + GloTEC" if chance.get("glotec") else "turbulence" if chance.get("turb") else "base") \
            + (" + NPS" if chance.get("nps") else "")
        out["turbulence_stations"] = len(chance["turb"]) if chance.get("turb") else 0
    else:
        out["chance_model"] = "none (chance step failed)"
    f = ROOT / "rtk_now_history.csv"
    if f.exists():
        H = pd.read_csv(f, usecols=["day", "hour", "good"])
        t = pd.to_datetime(H.day) + pd.to_timedelta(H.hour.astype(float), unit="h")
        end = pd.Timestamp(h.replace(tzinfo=None)) - pd.Timedelta(hours=4)
        k = (t >= end - pd.Timedelta(hours=24)) & (t < end)
        out["record_24h"] = {"from_utc": (end - pd.Timedelta(hours=24)).strftime("%Y-%m-%dT%H:%MZ"),
                             "to_utc": end.strftime("%Y-%m-%dT%H:%MZ"), "hours_present": int(t[k].nunique()),
                             "pair_hours": int(k.sum()),
                             "blank_share": round(float(H.good[k].isna().mean()), 3) if k.any() else None}
    return out


def _safe_heartbeat(R, h, chance):
    try:
        return heartbeat(R, h, chance)
    except Exception as e:                      # never costs the page its status.json
        return {"error": str(e)[:200]}


def write(R, h, kp_now=None, chance=None, gps=None):
    kp = kp_now[0] if kp_now else None
    word, bad, n = national(R, kp)
    t0 = h + timedelta(minutes=45)
    OUT.mkdir(exist_ok=True)
    (OUT / "badge.svg").write_text(badge(word), encoding="utf-8")
    (OUT / "status.json").write_text(json.dumps({
        "status": word.lower(), "test_sites_with_trouble": bad, "test_sites_reporting": n,
        "storm_level_kp": kp, "as_of_utc": t0.strftime("%Y-%m-%dT%H:%MZ"), "url": SITE,
        "about": "Heliograph: RTK GPS reliability from NOAA reference stations. Free information, not a guarantee.",
        **({"health": _safe_heartbeat(R, h, chance)} if heartbeat_on() else {}),
        **({"gps_satellites": gps} if gps is not None else {})}, indent=1), encoding="utf-8")   # gpssats.py, if on
    card(word, bad, n, kp, t0.strftime("%b %d, %H:%M UTC"))
    return word
