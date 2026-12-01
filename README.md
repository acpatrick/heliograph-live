# Heliograph (live map code)

The code that runs **[Heliograph](https://acpatrick.github.io/heliograph/)**, a free live map of whether RTK GPS
is working during solar storms. Every 20 minutes a GitHub Actions job here:

1. downloads the latest hour of NOAA CORS reference-station data (public, from NOAA's AWS bucket);
2. runs real RTK between pairs of stations with RTKLIB to see where fixes are failing;
3. measures sky turbulence (ROTI) at a few hundred stations;
4. combines those with live solar wind, Kp and NASA's eruption alerts in a model trained on past storms;
5. rebuilds the pages and pushes them to the [site repo](https://github.com/acpatrick/heliograph).

How the model was tested, and its error rates, are on the site. The research behind it (storm-day tests, the
model training, the replays) isn't in this repository.

## Running it yourself

Python 3.14 and RTKLIB's `rnx2rtkp` (see `.github/workflows/live.yml` for the build). `python ci_run.py` with
`HELIO_SITE` pointing at a clone of the site repo; set `HELIO_NOPUSH=1` to build without pushing.

## License

Copyright Aaron Patrick. Free for noncommercial use under the [PolyForm Noncommercial License 1.0.0](LICENSE.md):
research, personal projects, teaching and public-interest work are all fine. Any commercial use needs a separate
license; ask at perilune.gps@gmail.com.

Data credits: NOAA (CORS, SWPC), EarthScope Consortium (NSF GAGE Facility; noncommercial use), NASA (OMNI, DONKI),
GFZ Potsdam (Kp, CC BY 4.0), US Census.
