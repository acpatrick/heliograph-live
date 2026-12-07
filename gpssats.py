"""GPS satellite outage notices (2026-12-07): is a GPS satellite out of service right now, or about to be?
Part of "is it me or the sky?" on quiet days: the page shows one line next to the verdict.

Source: the U.S. Coast Guard Navigation Center (NAVCEN), public:
- the daily GPS Operational Advisory (current_opsadvisory.oa1, ~2 KB): every current forecast (planned outage)
  and advisory (unplanned outage) with its NANU number, PRN, type and JDAY/ZULU window;
- the newest NANU (current_nanu.nnu, ~1 KB), which can be newer than the day's advisory.
If NAVCEN can't be reached, CelesTrak's daily copy of the advisory (celestrak.org/GPS/status/) stands in.

Reading the notices (NANU types, NAVCEN's descriptions):
  planned:   FCSTDV (orbit adjustment), FCSTMX (maintenance), FCSTEXTD (extended), FCSTRESCD (rescheduled),
             FCSTUUFN (out until further notice), FCSTSUMM (summary once done), FCSTCANC (cancelled)
  unplanned: UNUSUFN (out until further notice), UNUSABLE (summary once over), UNUNOREF (out, see later notice)
  back:      USABINIT (in service for the first time); LAUNCH, DECOM, GENERAL, LEAPSEC carry no outage window.
A satellite is out of service now if one of its windows holds the current time and no later notice for the same
PRN closes or replaces it (see closes()). Only the newest NANU is fetched beside the daily advisory: two new
notices on the same day before the next advisory would show only the newer one until then.

One satellite out of ~31 rarely matters for RTK: receivers drop a satellite flagged unhealthy on their own and
most also track GLONASS, Galileo and BeiDou. The page says so rather than raising an alarm.
OFF-SWITCH, default off: HELIO_NANU=1 (cloud workflow) or ref/nanu.flag (PC).
    python gpssats.py            (fetches and prints what the page would show)
    python gpssats.py FILE.oa1   (reads a saved advisory instead, at the time it was issued + 12 h)"""
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAVCEN = "https://www.navcen.uscg.gov/sites/default/files/gps/"
OA_URL = NAVCEN + "opsadvisory/current_opsadvisory.oa1"
NANU_URL = NAVCEN + "nanu/current_nanu.nnu"
CELESTRAK = "https://celestrak.org/GPS/status/{y}/status.{d}.txt"
UA = {"User-Agent": "Mozilla/5.0 (compatible; Heliograph GPS status page)"}

PLANNED = {"FCSTDV", "FCSTMX", "FCSTEXTD", "FCSTRESCD", "FCSTUUFN", "FCSTSUMM"}
UNPLANNED = {"UNUSUFN", "UNUSABLE", "UNUNOREF"}
CLOSES = {"FCSTSUMM", "FCSTCANC", "FCSTRESCD", "FCSTEXTD", "UNUSABLE", "USABINIT"}   # replaces the PRN's earlier windows
MON = {m: i + 1 for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}
LINE = re.compile(r"^(\d{7})\s+(\d{2})(\d{2})(\d{2})Z\s+([A-Z]{3})\s+(\d{4})\s+(\d{1,2})?\s*([A-Z]+)\s*(.*)$")


def on():
    return os.environ.get("HELIO_NANU") == "1" or (ROOT / "ref" / "nanu.flag").exists()


def _jday(j, hhmm, near):
    """JDAY + ZULU time to a datetime, in the year that puts it closest to `near` (the notice's own date), so
    windows that cross New Year and notices sent in late December about January come out right."""
    best = None
    for y in (near.year - 1, near.year, near.year + 1):
        t = datetime(y, 1, 1, int(hhmm[:2]), int(hhmm[2:]), tzinfo=timezone.utc) + timedelta(days=int(j) - 1)
        if best is None or abs(t - near) < abs(best - near):
            best = t
    return best


def parse_oa(text):
    """The advisory's notices: dicts nanu (int), sent, prn (int or None), type, start, stop (None = open)."""
    out = []
    for raw in text.splitlines():
        m = LINE.match(raw.strip())
        if not m:
            continue
        num, dd, hh, mi, mon, yr, prn, typ, summ = m.groups()
        if mon not in MON:
            continue
        sent = datetime(int(yr), MON[mon], int(dd), int(hh), int(mi), tzinfo=timezone.utc)
        s = summ.replace(" ", "")
        w = re.match(r"^(\d{3})/(\d{4})?-(?:(\d{3})/(\d{4}))?/?$", s)
        start = _jday(w.group(1), w.group(2) or "0000", sent) if w else None
        stop = _jday(w.group(3), w.group(4), sent) if w and w.group(3) else None
        out.append({"nanu": int(num), "sent": sent, "prn": int(prn) if prn else None, "type": typ,
                    "start": start, "stop": stop})
    return out


def oa_date(text):
    """The advisory's own date ('SUBJ: GPS STATUS      07 DEC 2026'), or None."""
    m = re.search(r"GPS STATUS\s+(\d{1,2}) ([A-Z]{3}) (\d{4})", text)
    return datetime(int(m.group(3)), MON[m.group(2)], int(m.group(1)), tzinfo=timezone.utc) if m and m.group(2) in MON else None


def parse_nanu(text):
    """One NANU message (current_nanu.nnu) in the same shape, or None."""
    f = dict(re.findall(r"^ *(?:[0-9]+[.] *)?([A-Z][A-Z ]+?): *(.*?) *$", text.replace(chr(13), ""), re.M))
    try:
        num, typ = int(f["NANU NUMBER"]), f["NANU TYPE"]
        d = re.match(r"(\d{2})(\d{2})(\d{2})Z ([A-Z]{3}) (\d{4})", f["NANU DTG"])
        sent = datetime(int(d.group(5)), MON[d.group(4)], int(d.group(1)), int(d.group(2)), int(d.group(3)), tzinfo=timezone.utc)
    except (KeyError, AttributeError, ValueError):
        return None

    def when(k):
        day, hhmm = f.get(f"{k} CALENDAR DATE", ""), f.get(f"{k} TIME ZULU", "")
        m = re.match(r"(\d{1,2}) ([A-Z]{3}) (\d{4})", day)
        if not m or not re.fullmatch(r"\d{4}", hhmm) or m.group(2) not in MON:
            return None
        return datetime(int(m.group(3)), MON[m.group(2)], int(m.group(1)), int(hhmm[:2]), int(hhmm[2:]), tzinfo=timezone.utc)
    prn = f.get("PRN", "")
    return {"nanu": num, "sent": sent, "prn": int(prn) if prn.isdigit() else None, "type": typ,
            "start": when("START"), "stop": when("STOP")}


def closes(m, n):
    """Does the later notice m end or replace n's window? Cancel/reschedule/extend replace a forecast; a summary or
    'usable' notice ends any window of that satellite that began before it (a later planned one stays)."""
    if m["prn"] != n["prn"] or m["nanu"] <= n["nanu"] or m["type"] not in CLOSES:
        return False
    if m["type"] in ("FCSTCANC", "FCSTRESCD", "FCSTEXTD"):
        return n["type"] in PLANNED
    end = m["stop"] or m["start"]
    return end is None or n["start"] <= end


def state(notes, now):
    """Out of service now, planned in the next 48 h, and back within the last 24 h, from a list of notices."""
    notes = sorted({n["nanu"]: n for n in notes}.values(), key=lambda n: n["nanu"])
    live = []
    for n in notes:
        if n["prn"] is None or n["start"] is None or n["type"] not in PLANNED | UNPLANNED:
            continue
        if n["type"] not in ("FCSTSUMM", "UNUSABLE") and any(closes(m, n) for m in notes):
            continue                                   # replaced: the later notice has the real window
        live.append(n)
    row = lambda n: {"prn": n["prn"], "kind": "planned" if n["type"] in PLANNED else "unplanned", "type": n["type"],
                     "nanu": f'{n["nanu"]:07d}', "start_utc": n["start"].strftime("%Y-%m-%dT%H:%MZ"),
                     "stop_utc": n["stop"].strftime("%Y-%m-%dT%H:%MZ") if n["stop"] else None}
    out_now = [n for n in live if n["start"] <= now and (n["stop"] is None or now < n["stop"])]
    soon = [n for n in live if now < n["start"] <= now + timedelta(hours=48)]
    back = [n for n in live if n["stop"] is not None and now - timedelta(hours=24) <= n["stop"] <= now]
    pick = lambda xs: sorted((row(n) for n in xs), key=lambda r: (r["start_utc"], r["prn"]))
    return {"out_now": pick(out_now), "planned_48h": pick(soon), "back_24h": pick(back)}


def _get(url):
    import requests
    r = requests.get(url, headers=UA, timeout=20)
    r.raise_for_status()
    return r.text


def fetch(now=None):
    """The advisory text, its source and the newest NANU text (None if that one failed). Raises if no advisory."""
    now = now or datetime.now(timezone.utc)
    errs = []
    try:
        oa, src = _get(OA_URL), "NAVCEN"
        if "CURRENT ADVISORIES" not in oa:
            raise ValueError("not an advisory")
    except Exception as e:
        errs.append(f"NAVCEN: {str(e)[:80]}")
        oa = None
        for d in (now, now - timedelta(days=1)):
            try:
                oa, src = _get(CELESTRAK.format(y=d.year, d=d.strftime("%Y%m%d"))), "CelesTrak copy of NAVCEN"
                if "CURRENT ADVISORIES" in oa:
                    break
                oa = None
            except Exception as e2:
                errs.append(f"CelesTrak {d:%m-%d}: {str(e2)[:80]}")
        if oa is None:
            raise RuntimeError("; ".join(errs))
    try:
        nanu = _get(NANU_URL)
    except Exception:
        nanu = None
    return oa, src, nanu


def status(now=None, oa=None, src="NAVCEN", nanu=None):
    """What the page and status.json carry. None if the notices can't be had (the page then leaves the line out)."""
    now = now or datetime.now(timezone.utc)
    try:
        if oa is None:
            oa, src, nanu = fetch(now)
        notes = parse_oa(oa)
        newest = parse_nanu(nanu) if nanu else None
        if newest:
            notes.append(newest)
        d = oa_date(oa)
        s = state(notes, now)
        s.update({"advisory_date": d.strftime("%Y-%m-%d") if d else None, "source": src,
                  "newest_nanu": f'{newest["nanu"]:07d}' if newest else None,
                  "checked_utc": now.strftime("%Y-%m-%dT%H:%MZ")})
        return s
    except Exception as e:
        print("GPS satellite notices failed:", e)
        return None


if __name__ == "__main__":
    import json
    if len(sys.argv) > 1:
        txt = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
        d = oa_date(txt) or datetime.now(timezone.utc)
        print(json.dumps(status(now=d + timedelta(hours=12), oa=txt, src=sys.argv[1]), indent=1))
    else:
        print(json.dumps(status(), indent=1))
