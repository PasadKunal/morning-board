# Morning Board

A small personal page that refreshes on a schedule with GitHub Actions and is published with GitHub Pages.

Settings are in `config.json`. To run it locally: `python update.py`, then `python -m http.server -d site`.

On a Mac, `mac-timer.sh` can start the updates every 15 minutes if the GitHub schedule does not run.
