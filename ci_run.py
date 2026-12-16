"""Entry point for the live map on GitHub Actions (2026-12-01; .github/workflows/live.yml in the public
heliograph-live repo). A fresh machine each run, so first bring back what earlier runs left:
- the published pages (storm reports, replays, guides) from the site clone, so publishing keeps them;
- the hourly record (data/rtk_now_history.csv, data/turb_history.csv) that storm reports are built from.
Then the normal hourly job (rtk_now.py) and publish.py, which pushes to acpatrick/heliograph.
Environment: HELIO_SITE (site clone), RNX2RTKP (solver), NASA_API_KEY (secret)."""
import os
import runpy
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITE = Path(os.environ["HELIO_SITE"]).resolve()
os.environ["HELIO_SITE"] = str(SITE)

if __name__ == "__main__":
    out = ROOT / "out"
    out.mkdir(exist_ok=True)
    for f in SITE.glob("*.html"):
        shutil.copyfile(f, out / f.name)
    for name in ("rtk_now_history.csv", "turb_history.csv", "pred_history.csv",   # pred: scorecard.py, if on
                 "grid_history.csv"):                                             # grid: skymap.py, if on
        if (SITE / "data" / name).exists():
            shutil.copyfile(SITE / "data" / name, ROOT / name)
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    sys.argv = [str(ROOT / "rtk_now.py")]
    runpy.run_path(str(ROOT / "rtk_now.py"), run_name="__main__")
    if os.environ.get("HELIO_LOCATECTA") == "1":     # 2026-12-16: guide pages rebuilt from guides.py, not carried over
        try:
            import guides
            print("guides:", guides.write())
        except Exception as e:
            print("guides failed (site copies kept):", type(e).__name__, e)
    import publish
    res = publish.publish()
    print("publish:", res)
    if not res.startswith("pushed"):
        sys.exit(1)
