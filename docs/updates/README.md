# Updating an existing installation

Each guide is self-contained: backup, new programs, test, undo. Do them in order if you skipped some.

| Guide | What it changes | Needed if |
|---|---|---|
| [Security hardening](update-security-hardening.md) | new monitor programs, go2rtc on localhost, secret webhook names, optional broker list | you installed before v1.1.0 |
| [Card lets go of the video](update-card-background-fix.md) | the dashboard card | the monitor stays busy after you close the app |
| [WebRTC / MSE video transport](update-card-mode-switch.md) | the integration options + the dashboard card | you want to watch the video on a mobile network where it only loads |
| [Chime and camera during a ring](update-ring-fix.md) | the monitor programs | the chime stops after a few seconds |
| [Logging changelog](logging-changelog.md) | notes on the central log | reference only |
