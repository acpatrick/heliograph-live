# Heliograph

**Is RTK GPS working right now? A free, live map of RTK reliability during solar storms.**

Live map: https://acpatrick.github.io/heliograph/

Solar storms stir up the upper atmosphere and can knock out the centimeter-level RTK GPS used for tractor autosteer, surveying, construction and robot mowers. Heliograph checks every hour:

- real RTK between pairs of NOAA reference stations across the US, to see where fixes are failing now
- sky turbulence measured at hundreds of NOAA stations
- live solar wind, the Kp storm level and NASA's warnings of solar eruptions headed for Earth

Then it gives a plain verdict for any ZIP code or spot: Good, Expect slow fixes, or Wait if you can, with a tested chance behind it and an outlook for the next few days.

## What's here

This repository holds the published site, refreshed every hour:

- `index.html`: the live map and "check your spot"
- `storms.html` and `storm-*.html`: what happened in past storms, site by site
- `replay-*.html`: hour-by-hour replays of the May and October 2024 storms
- `guide-*.html`: plain guides (is it the sky or my gear, the Kp index, robot mowers)
- `status.json` and `badge.svg`: the current status, for embedding
- `feed.xml`: an RSS feed of new storm reports

## Sources

NOAA CORS reference stations and Space Weather Prediction Center (live solar wind, Kp and forecasts), NASA (OMNI solar wind history and DONKI eruption alerts), GFZ Potsdam Kp index (CC BY 4.0), US Census ZIP codes. Station pairs and verdicts are checked against past storms; the error rates are on the page.

Questions, press or partnerships: perilune.gps@gmail.com

Heliograph is a Perilune project, alongside [Cutline](https://acpatrick.github.io/cutline/), a map of forest clearing in Virginia.
