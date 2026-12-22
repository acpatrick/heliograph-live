"""Chances for a visitor who says how far their RTK base is (more-pairs step 4, 2026-12-22).

The map and a blank box keep the current model. When someone gives a distance, the page loads basedist.json: the
chance now and in 2 hours on the same 25 km grid for bases 5 to 40 km away, from ref/rtk_model_base.joblib
(basedist_model.py; tests: newpairs_retrain_test.txt, newpairs_blank_test.txt), plus how often our test pairs fail at
that distance in calm weather, so the page can say what is normal for a base that far.
OFF-SWITCH, default off: on with HELIO_BASEDIST=1 or ref/basedist.flag. Any failure leaves the page without the box."""
import base64
import json
import os
import zlib
from pathlib import Path

import joblib
import numpy as np

ROOT = Path(__file__).resolve().parent
MODEL = ROOT / "ref" / "rtk_model_base.joblib"
NAME = "basedist.json"


def on():
    return (os.environ.get("HELIO_BASEDIST") == "1" or (ROOT / "ref" / "basedist.flag").exists()) and MODEL.exists()


def grids(F, shape, inside):
    """{'kms', 'quiet', 'p': {0: [grid per distance], 2: [...]}}; F: rtk_live's feature table for the land cells."""
    M = joblib.load(MODEL)
    X = F.assign(base_km=0.0)[M["features"]].to_numpy(np.float64)
    out = {"kms": M["kms"], "quiet": M["quiet"], "p": {}}
    for lead in (0, 2):
        out["p"][lead] = []
        for d in M["kms"]:
            X[:, -1] = d
            g = np.full(shape, 255, "u1")
            g[inside] = np.clip(np.round(100 * M["calib"][lead].predict(M["models"][lead].predict_proba(X)[:, 1])), 0, 100).astype("u1")
            out["p"][lead].append(g)
        # a closer base never shows a higher chance than a farther one (few test pairs under 10 km, so the model wobbles
        # there; held-out scores unchanged within 0.0002, checked 2026-12-22). 255 = not land, the same cells in every grid.
        for i in range(len(M["kms"]) - 2, -1, -1):
            out["p"][lead][i] = np.minimum(out["p"][lead][i], out["p"][lead][i + 1])
    return out


def write(c, h, out):
    """Write out/basedist.json from rtk_live.chances()'s result; returns the small stamp the page gets."""
    b = c["base"]
    z = lambda g: base64.b64encode(zlib.compress(g.tobytes(), 9)).decode()
    d = {"made": c["D"].strftime("%Y-%m-%dT%H:%MZ"), "grid": c["grid"], "kms": b["kms"], "q0": b["quiet"][0], "q2": b["quiet"][2],
         "p0": [z(g) for g in b["p"][0]], "p2": [z(g) for g in b["p"][2]]}
    (Path(out) / NAME).write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
    return {"url": f"{NAME}?h={c['D']:%Y%m%d%H%M}"}
