# Heliograph (live map code)

The code that runs **[Heliograph](https://acpatrick.github.io/heliograph/)**, a free live map of whether RTK GPS
is working during solar storms. Every 15 minutes a GitHub Actions job here:

1. downloads the latest hour of NOAA CORS reference-station data (public, from NOAA's AWS bucket);
2. runs real RTK between pairs of stations with RTKLIB to see where fixes are failing;
3. measures sky turbulence (ROTI) at a few hundred stations;
4. combines those with live solar wind, Kp and NASA's eruption alerts in a model trained on past storms;
5. rebuilds the pages and pushes them to the [site repo](https://github.com/acpatrick/heliograph).

How the model was tested, and its error rates, are on the site. The research behind it (storm-day tests, the
model training, the replays) isn't in this repository.

## What each file does

In the order a run uses them:

| File | What it does |
|---|---|
| `ci_run.py` | Starts each run on GitHub Actions. Brings back what earlier runs left (published pages, the hourly record), then runs the steps below. |
| `rtk_now.py` | The core test. Downloads the newest hour of data for nearby pairs of NOAA stations (8 to 25 km apart), runs RTK between each pair with RTKLIB, and scores each pair by how much of the hour the fix held within 10 cm of the known answer. |
| `earthscope.py` | Fetches hourly files from EarthScope's stations in the West, where NOAA's network is thin. Used for extra test pairs and turbulence. |
| `turb_live.py` | Measures sky turbulence (ROTI, how fast the signal delay changes) at about 340 stations, computed the same way as in training. |
| `rtk_feats.py` | Shared inputs for the model (solar wind summaries, magnetic latitude, turbulence and GloTEC features), so training and the live run compute them the same way. |
| `rtk_live.py` | Gathers the live inputs (solar wind, Kp, test pairs, turbulence, NOAA's GloTEC map) and runs the trained model on a 25 km grid over the lower 48: the chance RTK is failing now and 2 hours from now. |
| `my_spot.py` | Builds the main page: the map plus the "will RTK work at my spot?" answer and the outlook for today and the next two days. |
| `usmap.py` | Shared map pieces: the lower-48 outline, the projection and the page style. |
| `storm_auto.py` | Hourly bookkeeping. Adds this hour's results to the record, and after a day that reached Kp 7 (a strong storm) writes that day's report. |
| `storm_report.py` | A storm's report page: where and for how long RTK failed, from the hourly record. |
| `storm_index.py` | The "Past storms" page listing every report. |
| `share.py` | The link preview image, the status badge and `status.json`. |
| `scorecard.py` | The public scorecard: logs the chance the page showed at each test site, then scores it against what happened there 2 and 4 hours later. |
| `skymap.py` | Data for the map: NOAA's map of the upper atmosphere, NOAA's aurora edge, the last 48 hours of the test sites, and an hourly archive of the chance grids for replays. |
| `replay.py` | The map's "last 48 hours" replay: one frame per hour with that hour's chance map, upper-atmosphere map and test-site states, loaded only when someone opens it. |
| `basedist.py` | The "how far is your base?" box (off until switched on): the chances for bases 3 to 25 miles away, from a second model that also learned from 625 more station pairs. |
| `skylive.py` | The full-screen sky page (`site_sky.html`): the last 48 hours of the upper atmosphere, the aurora edge and station readings. |
| `guides.py` | The guide pages (plain answers to common questions, each ending in the live check). |
| `backfill.py` | Mends the record: fills hours a skipped run missed, and pairs left blank because a station posted its file late, scoring them later exactly as they would have been live. |
| `batch.py` | The turbulence math (reading station files, ROTI per satellite), used by `turb_live.py`. It began as the overnight batch that made the training data. |
| `publish.py` | Pushes the finished pages to the site repo. Only pages go out, never code or data. |

Data files: `ref/rtk_model*.joblib` are the trained models, `ref/rtk_now_pairs.csv` and `ref/es_pairs.csv` the
test pairs, the other `ref/*.csv` station lists and place lookups, and `rtk_v2_hours.csv` the test history the
storm pages compare against.

## Running it yourself

Python 3.14 and RTKLIB's `rnx2rtkp` (see `.github/workflows/live.yml` for the build). `python ci_run.py` with
`HELIO_SITE` pointing at a clone of the site repo; set `HELIO_NOPUSH=1` to build without pushing.

## License

Copyright Aaron Patrick. Free for noncommercial use under the [PolyForm Noncommercial License 1.0.0](LICENSE.md):
research, personal projects, teaching and public-interest work are all fine. Any commercial use needs a separate
license; ask at perilune.gps@gmail.com.

Data credits: NOAA (CORS, SWPC), EarthScope Consortium (NSF GAGE Facility; noncommercial use), NASA (OMNI, DONKI),
GFZ Potsdam (Kp, CC BY 4.0), US Census.
